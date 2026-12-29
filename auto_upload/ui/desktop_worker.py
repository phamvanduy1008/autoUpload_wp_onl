import os
import time
import asyncio
from threading import Event
from PySide6.QtCore import QThread, Signal
from auto_upload.content.batch_rate import BatchRate,SkipArticle
from auto_upload.content.product_assets import photo_path
from auto_upload.job_queue import WritingQueue, AUTO_WRITE
from auto_upload.content.model_pool import model_order
from auto_upload.catalogue_jobs import (Registry, Shop, verify_product, remote_signature, generate, repair_saved, publisher, friendly, now, MIN_LEAD,
                            article_for, digest, read, sidecar, httpx)


class StopWaiting(asyncio.CancelledError):
    """Leave the active queue entry recoverable on manual stop."""


class Jobs(QThread):
    draft=Signal(str,str)
    progress=Signal(int,str,str)
    writing=Signal(str,str,str)
    categories=Signal(list)
    def __init__(self,job,rows,site,user,model,parent=None,fallback=None):
        super().__init__(parent)
        from auto_upload.content.enrichment import TagLibrary
        self.tags=TagLibrary(getattr(parent,"items",[]) if job.startswith("Viết") else [])
        self.project_id=getattr(getattr(parent,"store",None),"project_id","")
        self.fallback=fallback
        from auto_upload import channels
        from auto_upload.ai_routes import free_provider,order
        self.groq_free=job.startswith("Viết") and free_provider(channels.active or {})=="groq"
        if self.groq_free:
            model,*alternatives=order(channels.active,{"groq"})
            self.fallback=",".join(alternatives)
            rows=[dict(row,use_fallback=True) for row in rows]
        self.complex_model=os.getenv("GEMINI_COMPLEX_MODEL","").strip() if not (channels.active or {}).get("ai") else ""
        self.job,self.rows,self.site,self.user,self.model=job,rows,site,user,model
        self.stop=Event()
        self.skipped=set()
        self.priority={}
        self.started_skus=set()
        self.budget=(0,0,{})
        self.paused=Event()
        self.completed_skus=[]
        self.failures=0
        self.done=0
        self.repairs_total=self.repairs_done=0

    def process(self,row):
        job=self.job
        sku=row["sku"]
        if job=="Kết nối":
            self.shop.pub.check()
            return "WordPress và WooCommerce đã kết nối" if self.shop.pub.woo else "WordPress đã kết nối"
        if job=="Tải danh mục":
            entries=[]
            for page in range(1,1001):
                batch,headers=self.shop.pub.request("GET","wc/v3/products/categories",with_headers=True,
                    params={"page":page,"per_page":100,"_fields":"id,name,parent"})
                entries.extend(batch)
                total=headers.get("X-WP-TotalPages","")
                if len(batch)<100 or (total.isdecimal() and page>=int(total)):
                    self.categories.emit(entries)
                    return f"Đã đọc {len(entries)} danh mục"
            raise ValueError("Danh mục vượt giới hạn một lượt tải.")
        if job=="Đối chiếu":
            if row.get("blocked"):raise ValueError(row["blocked"])
            if row["pid"]:
                obj=self.shop.sync(sku)
                row["web_price"]=str(obj.get("regular_price") or "—")
                row["actual"]=str(obj.get("price") or row["web_price"])
                row["web_name"]=obj.get("name") or row["name"]
                if obj["id"]!=row["pid"] or obj["status"]!=row["remote"]:
                    raise ValueError("Trạng thái web đã đổi")
                if obj["status"]=="future" and self.store.remote()[sku][2]!=row["due"]:
                    raise ValueError("Lịch trên web đã đổi")
                verify_product(obj,row.get("price"))
                row["signature"]=remote_signature(obj)
            else:
                product=read(row["path"])
                if digest(product)!=row["source"] or not photo_path(row["path"],product).is_file():
                    raise ValueError("Ảnh hoặc dữ liệu đã thay đổi")
                price=self.store.prices().get(sku,product.get("Giá quy đổi (VND)",{}).get("Giá bán lẻ đề xuất"))
                if not price or price!=row["price"]:raise ValueError("Giá đã đổi. Hãy tải lại.")
                from auto_upload.projects import fingerprint
                row["photo_hash"]=fingerprint(photo_path(row["path"],product))
                row["reviewed_hash"]=digest(article_for(row["path"],product)["content"])
                if self.store.approved().get(str(row["path"]))!=row["reviewed_hash"]:
                    raise ValueError("Cần duyệt lại")
                if self.shop.pub.request("GET",self.shop.pub.route,params={"sku":sku,"status":"any","_fields":"id"}):
                    raise ValueError("SKU đã có trên web. Hãy đồng bộ.")
            return "Đã kiểm tra"
        if job=="Đồng bộ":
            z=self.shop.sync(sku)
            return f'#{z["id"]} · {z["status"]}'
        if job=="Hủy lịch":
            return self.shop.schedule(sku,row["pid"],None,"future",row["due"])
        if job=="Đăng ngay" and row["pid"]:
            return self.shop.publish_now(sku,row["pid"],previous_due=row["due"] if row["remote"]=="future" else None,expected_price=row.get("price"),signature=row.get("signature"))
        if job=="Hẹn giờ" and row["pid"]:
            return self.shop.schedule(sku,row["pid"],row["when"],row["remote"],row["due"],expected_price=row.get("price"),signature=row.get("signature"))
        path=row["path"]
        product=read(path)
        if product.get("Mã sản phẩm")!=sku or digest(product)!=row["source"]:
            raise ValueError("Dữ liệu PDF đã thay đổi. Hãy tải lại.")
        if row.get("photo_hash"):
            from auto_upload.projects import fingerprint
            if fingerprint(photo_path(path,product))!=row["photo_hash"]:
                raise ValueError("Ảnh đã đổi sau khi đối chiếu.")
        if row.get("reviewed_hash") and row["reviewed_hash"]!=digest(article_for(path,product)["content"]):
            raise ValueError("Bài đã đổi sau khi đối chiếu.")
        if job in ("Viết AI","Viết lại",AUTO_WRITE):
            if not sku.strip() or not str(product.get("Tên sản phẩm") or "").strip() or row.get("duplicate"):
                raise ValueError("Kiểm tra tên và SKU trước khi gọi AI.")
            if row.get("edit_issue"):
                from auto_upload.product_review import patch_article
                return patch_article(path,product,row,self.client,self.rate,self.model,self.fallback,
                                     lambda stage,detail:self.writing.emit(sku,stage,detail))
            task=row.get("queue_id")
            if task:
                from auto_upload.automation import pending_preview
                pending=pending_preview(path,product)
                if pending and pending.get("writing_task")==task:
                    if pending.get("repair_body") and row.get("repairs",2):
                        return "Đã viết · chờ sửa"
                    return "Cần kiểm tra · đã khôi phục bản xem trước"
            article=sidecar(path)
            force=job=="Viết lại"
            if article.is_file():
                try:
                    existing=article_for(path,product)
                except (KeyError,ValueError,TypeError,AttributeError):
                    existing=None
                if existing:
                    newer=article.stat().st_mtime_ns!=row.get("before")
                    if newer and "before" in row:
                        return "Đã khôi phục bài lưu trước khi gián đoạn"
                    if job=="Viết AI":
                        if existing.get("editorial_blocks") and existing.get("repair_body") and row.get("repairs",2):
                            return "Đã viết · tiếp tục sửa bản đã lưu"
                        return "Cần kiểm tra · đã có bản xem trước" if existing.get("editorial_blocks") else "Đã có nội dung"
                    if job==AUTO_WRITE:
                        approved=self.store.approved().get(str(path))==digest(existing["content"])
                        if approved or not row.get("retry_article") or newer:
                            return "Đã có nội dung"
                        if existing.get("editorial_blocks") and existing.get("repair_body") and row.get("repairs",2):
                            return "Đã viết · tiếp tục sửa bản đã lưu"
                        force=True
            model=self.model
            fallback=self.fallback if row.get("use_fallback",True) else ""
            description=(product.get("Mô tả sản phẩm") or "").split()
            if row.get("use_fallback",True) and self.complex_model and (len(description)>=180 or
                                       len(product.get("Thông tin từ mô tả") or {})>=8):
                model=self.complex_model
                fallback=",".join(model_order(model,",".join(filter(None,(self.model,fallback))))[1:])
                self.writing.emit(sku,"Chọn model",f"{model} · sản phẩm nhiều thông tin")
            return generate(path,product,model,self.client,self.rate,force,
                            notify=lambda stage,detail:self.writing.emit(sku,stage,detail),fallback=fallback,
                            distinct=row.get("distinct",False),feedback=row.get("review_feedback",""),
                            repairs=row.get("repairs",0),task_id=row.get("queue_id"),library=self.tags,previous_error=row.get("error",""))
        if job=="Đăng ngay":
            content=article_for(path,product)["content"]
            if self.store.approved().get(str(path))!=digest(content):
                raise ValueError("Nội dung đã thay đổi. Hãy duyệt lại bài.")
            price=self.store.prices().get(sku,product.get("Giá quy đổi (VND)",{}).get("Giá bán lẻ đề xuất"))
            if not price or price!=row["price"] or not photo_path(path,product).is_file():
                raise ValueError("Thiếu ảnh hoặc giá đã thay đổi. Hãy kiểm tra lại.")
            self.shop.draft(path,product,expected_content=digest(content),expected_price=price)
            pid=self.store.remote()[sku][0]
            return self.shop.publish_now(sku,pid,expected_price=price)
        if job=="Hẹn giờ":
            if row["when"]<now()+MIN_LEAD:
                raise ValueError("Giờ đăng quá gần.")
            approved=self.store.approved().get(str(path))
            if approved!=digest(article_for(path,product)["content"]):
                raise ValueError("Bài chưa được duyệt hoặc vừa thay đổi")
            self.shop.draft(path,product,expected_content=approved,expected_price=row["price"])
            pid=self.store.remote()[sku][0]
            return self.shop.schedule(sku,pid,row["when"],"draft",expected_price=row["price"])
        return self.shop.draft(path,product,replace=job=="Cập nhật nháp")

    def ready(self):
        while self.paused.is_set() and not self.stop.wait(.25):pass
        return not self.stop.is_set()

    def watch(self,row):
        from auto_upload.writing_live import prose
        sku=row["sku"]
        self.rate.cancelled=lambda:sku in self.skipped
        if self.groq_free:self.rate.models.on_quota=lambda delay:self.wait_quota(sku,delay)
        from auto_upload.writing_live import partial
        def preview(raw):
            text=prose(raw)
            if text:
                partial(getattr(self.store,"db",None),self.site,row["path"],row.get("source"),text)
                self.draft.emit(sku,text)
        self.rate.preview=preview

    def wait_quota(self,sku,delay):
        from auto_upload.quota import clock
        started=time.monotonic()
        target=started+delay
        self.writing.emit(sku,"Chờ quota",f"Groq Free · tự thử lại lúc {clock(time.time()+delay)} (giờ VN)")
        try:
            while True:
                self.rate.checkpoint()
                if self.stop.is_set():raise StopWaiting()
                remaining=target-time.monotonic()
                if remaining<=0 and not self.paused.is_set():break
                self.stop.wait(min(.5,remaining) if remaining>0 else .5)
        finally:
            self.rate.started+=time.monotonic()-started
        self.writing.emit(sku,"Tiếp tục","Đang thử lại Groq Free")

    def guarded_write(self,row,call):
        config = getattr(self,"cloud_config",None)
        if not config:
            return call()
        if row.get("duplicate") or not row.get("sku"):
            raise ValueError("Không thể giữ chỗ cho SKU trùng hoặc trống")
        from auto_upload.cloud_sync import guarded_write
        return guarded_write(config,self.store,row,call,
                             lambda text:self.writing.emit(row["sku"],"Đồng bộ",text),quota_pool=self.rate.models if self.groq_free else None)

    def run_writing(self,queue):
        drafts=[r for r in self.rows if not r.get("repair_hash")]
        repairs=[r for r in self.rows if r.get("repair_hash")]
        self.done=len(repairs)
        self.repairs_total=len(repairs)
        while drafts:
            if not self.ready():return
            order=self.priority
            index=min(range(len(drafts)),key=lambda i:order.get(drafts[i]["sku"],len(order))) if order else 0
            row=drafts.pop(index)
            self.started_skus.add(row["sku"])
            self.watch(row)
            self.rate.begin()
            sku=row["sku"]
            task=row.get("queue_id")
            if task:queue.transition(task,"running")
            self.progress.emit(self.done,sku,"Đang xử lý…")
            halt=False
            state="done"
            try:
                self.rate.checkpoint()
                if not self.groq_free and self.fallback and row.get("use_fallback",True):
                    delay=self.rate.models.wait_seconds(self.model,self.fallback)
                    if delay:
                        self.writing.emit(sku,"Chờ model",f"Tất cả model đang tạm nghỉ · {delay:.0f}s")
                        self.rate.sleep(delay)
                message=self.guarded_write(row,lambda:self.process(row))
                if message.startswith("Cần kiểm tra"):state="needs_review"
                if task and message.startswith("Đã viết") and row.get("repairs",2):
                    from auto_upload.automation import pending_preview
                    article=read(sidecar(row["path"]))
                    if message.startswith("Đã viết · chờ sửa"):
                        article=pending_preview(row["path"],read(row["path"])) or article
                    if article.get("repair_body"):
                        row["used_tokens"],row["used_cost"]=self.rate.tokens,self.rate.cost
                        repairs.append(queue.defer(row,article,max(self.rate.spent(),article.get("write_seconds",0))))
                        self.repairs_total=len(repairs)
                        state="repair_pending"
                        message+=" · đã lưu, chờ sửa"
            except SkipArticle:
                message="Đã dừng riêng · giữ bản đã lưu"
                state="cancelled"
            except Exception as exc:
                self.failures+=1
                state="failed"
                message="Lỗi · "+friendly(exc)
                code=getattr(exc,"code",None) or getattr(getattr(exc,"response",None),"status_code",None)
                halt=code in (401,403,429) or str(exc).startswith("Các model AI đang")
            if state in ("done","repair_pending") and message.startswith("Đã viết"):
                from auto_upload.writing_live import partial
                partial(getattr(self.store,"db",None),self.site,row["path"],row.get("source"),"")
            if state=="failed":
                from auto_upload.product_review import record_error
                record_error(row,message,self.job)
            self.done+=1
            if task and state!="repair_pending":queue.transition(task,state,message)
            self.store.log(sku,self.job,message)
            self.progress.emit(self.done,sku,message)
            if halt:return
        for index,row in enumerate(repairs,1):
            if not self.ready():return
            self.watch(row)
            sku=row["sku"]
            task=row["queue_id"]
            self.rate.begin(row["spent"])
            self.rate.tokens=row.get("used_tokens",0)
            self.rate.cost=row.get("used_cost",0)
            queue.transition(task,"repair_running")
            self.writing.emit(sku,"Hàng sửa",f'{index}/{len(repairs)} · còn {max(0,120-row["spent"]):.0f}s')
            try:
                self.rate.remaining()
                message=self.guarded_write(row,lambda:repair_saved(row,self.store,self.client,self.rate,self.model,
                    self.fallback if row.get("use_fallback",True) else "",
                    lambda stage,detail:self.writing.emit(sku,stage,detail)))
            except SkipArticle:
                message="Đã dừng riêng · giữ bản đã lưu"
            except Exception as exc:
                message="Cần kiểm tra · giữ bản ban đầu · "+friendly(exc)
            state="needs_review" if message.startswith("Cần kiểm tra") else "superseded" if message.startswith("Bỏ qua") else "done"
            if message.startswith("Đã dừng riêng"):state="cancelled"
            if state=="needs_review":
                from auto_upload.product_review import record_error
                record_error(row,message,"Sửa chưa đạt")
            queue.transition(task,state,message)
            self.store.log(sku,"Viết · sửa",message)
            self.repairs_done=index
            self.writing.emit(sku,"Kết quả sửa",message)

    def run(self):
        self.store=Registry(self.site)
        self.store.project_id=self.project_id
        queue=WritingQueue(self.store.db) if self.job.startswith("Viết") else None
        self.shop=self.client=None
        try:
            if self.job.startswith("Viết"):
                self.rate=BatchRate()
                self.rate.token_cap,self.rate.cost_cap,self.rate.prices=self.budget
                if self.groq_free:
                    self.rate.cost_cap=0
                    self.rate.prices={}
                from auto_upload.ai_routes import Writer
                self.client=Writer(self.model,",".join(filter(None,[self.fallback,self.complex_model])))
                try:self.run_writing(queue)
                except StopWaiting:return
                return
            self.shop=Shop(publisher(self.site,self.user),self.store)
            for i,row in enumerate(self.rows):
                if not self.ready():break
                sku=row["sku"]
                self.progress.emit(i,sku,"Đang xử lý…")
                halt=False
                try:
                    message=self.process(row)
                    self.completed_skus.append(sku)
                except Exception as exc:
                    self.failures+=1
                    message="Lỗi · "+friendly(exc)
                    if self.job=="Đối chiếu":row["blocked"]=friendly(exc)
                    halt=(isinstance(exc,httpx.TransportError) or
                          getattr(getattr(exc,"response",None),"status_code",0) in (401,403,429,500,502,503,504)
                          or getattr(exc,"code",0)==429)
                self.done=i+1
                self.store.log(sku,self.job,message)
                self.progress.emit(self.done,sku,message)
                if halt:break
        except Exception as exc:
            self.failures+=1
            msg="Lỗi · "+friendly(exc)
            self.store.log("",self.job,msg)
            self.progress.emit(self.done,"",msg)
        finally:
            if self.shop:self.shop.pub.close()
            try:
                if isinstance(getattr(self,"rate",None),BatchRate):
                    self.rate.close(self.client)
            finally:
                if self.client:self.client.close()
                self.store.close()

