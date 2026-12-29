"""Opt-in Supabase settings scoped to the current local catalogue and website."""
import os
import re
from datetime import datetime

import httpx
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QVBoxLayout, QWidget, QTextBrowser)

from auto_upload import HOME
from auto_upload.automation import pending_file, SERVICE, vault, digest, read, write_record
from auto_upload.cloud_sync import RPC, check_config, exchange, finish, snapshot, web_states
from auto_upload.ui.channel_panel import btn, heading


class Worker(QThread):
    action = ""
    progress = Signal(str)

    def report(self, text):
        if self.isInterruptionRequested():
            raise InterruptedError()
        self.progress.emit(text)

    def run(self):
        try:
            with httpx.Client(timeout=20, follow_redirects=False) as client:
                rpc = RPC(client, *self.credentials)
                if self.action:
                    from auto_upload.cloud_project import upload, download, cached_image, hydrate
                    cache = HOME/'cloud'/'cache'
                    if self.action=="projects":
                        self.result = rpc("projects")
                    elif self.action=="upload":
                        self.result = upload(rpc,self.index,self.name,self.site,self.base,self.report)
                    elif self.action=="photos":
                        self.result = hydrate(rpc,self.index,cache,self.report,self.only)
                    else:
                        fetch = None if self.lazy else lambda r,k:cached_image(r,k,cache)
                        self.result = download(rpc,self.target,self.name,self.site,self.report,fetch=fetch)
                elif self.testing:
                    if rpc("ping").get("ok") is not True:
                        raise ValueError("Không xác nhận được kết nối.")
                else:
                    self.catalogues = rpc("projects")
                    if self.version and self.catalogues.get(rpc.project,{}).get("version") != self.version:
                        from auto_upload.cloud_project import extend_catalogue
                        self.next_version=extend_catalogue(rpc,self.index,self.name,self.site,self.version)
                        return
                    self.articles, self.skipped = snapshot(self.rows, self.approved, self.web)
                    self.held = [sku for sku in self.skipped if pending_file(self.rows[sku][0]).exists()]
                    self.result = exchange(rpc, self.articles, self.baseline, self.choices, self.version, self.skipped)
        except InterruptedError:
            self.error = "Đã dừng. Khi tiếp tục, ảnh có sẵn sẽ được dùng lại."
        except httpx.HTTPStatusError as e:
            self.error = f"HTTP {e.response.status_code} · Kiểm tra setup.sql và hàm catalogue-assets trên Supabase."
        except httpx.RequestError:
            self.offline = True
            self.error = "Không kết nối được. Sẽ thử lại khi đồng bộ."
        except ValueError as e:
            self.error = str(e)[:120]
        except Exception as e:
            self.error = "Không thể đồng bộ · " + type(e).__name__
        finally:
            if not self.action or self.error:
                self.credentials = None


class CloudPanel(QWidget):
    needs_attention = False
    worker = None
    scope = None

    def __init__(self, manager):
        super().__init__()
        self.manager = manager
        self.setObjectName("panel")
        box = QVBoxLayout(self)
        box.addWidget(heading("Cloud Project · Supabase"))
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        box.addWidget(self.title)
        note = QLabel("Máy đầu tiên gửi danh mục. Máy khác chọn Tìm dự án → Mở từ cloud. "
                      "Studio gửi bài sau khi viết xong và nhận thay đổi khi rảnh. Nếu hai bản cùng sửa, bạn chọn bản giữ lại.")
        note.setWordWrap(True)
        box.addWidget(note)
        form = QFormLayout()
        box.addLayout(form)
        self.fields = []
        for label, hint in [("Project URL","https://xxxxx.supabase.co"),
                            ("Publishable key","sb_publishable_…"), ("Mã đồng bộ","sync_code từ setup.sql"),
                            ("Mã dự án","Ví dụ konbini-2026")]:
            field = QLineEdit()
            field.setPlaceholderText(hint)
            if label == "Mã đồng bộ":
                field.setEchoMode(QLineEdit.Password)
            self.fields.append(field)
            form.addRow(label, field)
        bar = QHBoxLayout()
        box.addLayout(bar)
        self.remote = QComboBox()
        self.remote.setPlaceholderText("Dự án trên cloud")
        self.remote.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        bar.addWidget(btn("Tìm dự án",lambda:self.project_task("projects")))
        bar.addWidget(self.remote,1)
        bar.addWidget(btn("Mở từ cloud",lambda:self.project_task("download"),True))
        self.send_project = btn("Gửi dự án lên cloud",lambda:self.project_task("upload"))
        bar.addWidget(self.send_project)
        photos = QHBoxLayout()
        box.addLayout(photos)
        self.lazy = QCheckBox("Khi mở từ cloud, chỉ tải ảnh khi xem sản phẩm")
        self.lazy.setChecked(True)
        photos.addWidget(self.lazy)
        photos.addStretch()
        photos.addWidget(btn("Tải đủ ảnh để dùng ngoại tuyến",lambda:self.project_task("photos")))
        self.auto = QCheckBox("Nhận thay đổi trực tiếp · kiểm tra lại mỗi 30 giây khi rảnh")
        box.addWidget(self.auto)
        buttons = QHBoxLayout()
        box.addLayout(buttons)
        buttons.addWidget(btn("Kiểm tra kết nối", lambda: self.start(test=True)))
        buttons.addWidget(btn("Lưu cấu hình", self.persist))
        buttons.addStretch()
        self.resolve = btn("Xử lý khác biệt", self.choose)
        buttons.addWidget(self.resolve)
        buttons.addWidget(btn("Đồng bộ ngay", lambda: self.start(), True))
        self.stop_transfer = btn("Dừng truyền ảnh",self.stop)
        self.stop_transfer.hide()
        box.addWidget(self.stop_transfer)
        self.log = QTextBrowser()
        self.log.setMinimumHeight(100)
        box.addWidget(self.log)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(30000)
        self.events = QTimer(self)
        self.events.timeout.connect(self.consume_event)
        self.events.start(250)
        self.listener = None
        self.cooldown = 0
        self.retry_ms = 3000

    def consume_event(self):
        import time
        listener=self.listener
        if not listener or not listener.changed.is_set() or time.monotonic()<self.cooldown:
            return
        if self.worker or self.manager.job or QApplication.activeModalWidget() or self.retry_ms>3000:
            return
        listener.changed.clear()
        self.tick()
        self.cooldown=time.monotonic()+1
        if not self.worker and listener is self.listener:
            listener.changed.set()

    def refresh(self):
        m = self.manager
        scope = digest([str(m.index), m.site])
        if scope == self.scope:
            return
        from auto_upload.cloud_events import watch
        self.retry_ms=3000
        self.timer.setInterval(30000)
        self.listener=watch()
        self.scope = scope
        self.remote_writers={}
        self.needs_attention = False
        self.last_event = None
        self.choices, self.conflicts, self.badges = {}, {}, {}
        self.resolve.hide()
        self.path = HOME / "cloud" / (scope + ".json")
        self.config = {}
        self.title.setText(f"{m.index.parent.name}   ·   {m.site}" if m.index else "Hãy mở dự án ở Tổng quan.")
        self.remote.clear()
        self.send_project.setEnabled(bool(m.index))
        try:
            if self.path.exists():
                self.config = read(self.path)
        except (ValueError, OSError):
            self.log.setPlainText("Không đọc được cấu hình đồng bộ.")
            return
        for field, key in zip(self.fields, ("url", "key", "secret", "name")):
            default = os.getenv("SUPABASE_"+("PUBLISHABLE_KEY" if key=="key" else "URL"), "") if key in ("url","key") else ""
            field.setText(self.config.get(key, default))
        self.fields[2].setPlaceholderText("Đã lưu · để trống để giữ mã" if self.config else "sync_code từ setup.sql")
        self.auto.setChecked(self.config.get("auto", True))
        if self.config.get("auto") and m.index:
            url=self.config["url"]
            if re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co",url):
                self.listener=watch(url,self.config["key"],digest([self.config["name"],m.site.rstrip("/")]))
                QTimer.singleShot(500,lambda: self.tick() if scope==self.scope else None)
        self.badges = self.config.get("badges",{})
        last = self.config.get("last", "")
        self.log.setPlainText("Lần gần nhất · " + last if last else "Chưa đồng bộ dự án này.")
        m.cloud_button.setText(("Cloud · " + (last[-8:] or "Đã liên kết")) if self.config else "Kết nối Cloud")
        m.cloud_button.setToolTip(self.log.toPlainText())

    def stop(self):
        if self.worker and self.worker.action:
            self.worker.requestInterruption()
            self.log.setPlainText("Đang dừng sau lượt truyền hiện tại…")

    def lock_transfer(self, active):
        from PySide6.QtWidgets import QPushButton
        for cls in (QLineEdit,QPushButton,QComboBox,QCheckBox):
            for field in self.findChildren(cls):
                field.setEnabled(not active)
        self.stop_transfer.setEnabled(True)
        self.stop_transfer.setVisible(active)
        self.send_project.setEnabled(not active and bool(self.manager.index))

    def request_photo(self, path):
        if self.worker or not self.config.get("version") or path.exists():
            return
        self.pending_photo = path
        QTimer.singleShot(350,lambda:self.try_photo(path))

    def try_photo(self,path):
        m = self.manager
        if (not self.worker and self.pending_photo==path and not path.exists() and
                m.current() and m.current()["photo"]==path and not m.job and not self.isVisible()):
            self.pending_photo = None
            self.project_task("photos",path)

    def project_task(self, action, only=None):
        from PySide6.QtWidgets import QInputDialog
        self.refresh()
        m = self.manager
        if self.worker or not m.free():
            return
        try:
            url,key,secret,name = self.values(optional=action!="upload")
            site = m.site.rstrip("/")
            if action=="download":
                selected = self.remote.currentData()
                if not selected or selected[:2] != (url,site):
                    raise ValueError("Bấm Tìm dự án trước.")
                name = selected[2]
            project = digest([name,site])
            w = Worker(self)
            w.action, w.site, w.name = action,site,name
            w.error, w.scope, w.auto = "",self.scope,self.auto.isChecked()
            if action=="photos":
                if not m.index or not self.config.get("version") or (url,name)!=(self.config["url"],self.config["name"]):
                    raise ValueError("Mở dự án đã nhận từ cloud trước.")
                w.only,w.index = only,m.index
            elif action=="upload":
                if not m.index or not m.items:
                    raise ValueError("Mở dự án có sản phẩm trước khi gửi.")
                if QMessageBox.question(self,"Gửi lên Cloud Project",
                    f"{name} · {site}\nGửi sản phẩm đã nhập, giá lẻ, ảnh sản phẩm và đồng bộ bài viết hai chiều. "
                    "Không gửi PDF, ảnh toàn dòng hoặc ảnh chưa nhập. Người có mã đồng bộ có thể xem và sửa. "
                    "Tiếp tục?") != QMessageBox.Yes:
                    return
                w.index = m.index
                w.base = self.config.get("version","") if (url,name)==(self.config.get("url"),self.config.get("name")) else ""
            elif action=="download":
                folder, ok = QInputDialog.getText(self,"Mở từ cloud","Tên thư mục mới trên máy",text=name+" - Cloud")
                if not ok:
                    return
                w.target = m.projects.destination(folder)
                w.lazy = self.lazy.isChecked()
            w.credentials = (url,key,secret,project)
            w.progress.connect(self.log.setPlainText)
            w.finished.connect(self.project_done)
            self.worker = w
            self.lock_transfer(True)
            self.log.setPlainText("Đang kết nối Cloud Project…")
            w.start()
        except ValueError as e:
            self.log.setPlainText(str(e))
        except Exception:
            self.log.setPlainText("Không mở được cấu hình cloud. Kiểm tra lại mã đồng bộ.")

    def project_done(self):
        m,w = self.manager,self.worker
        self.worker = None
        self.lock_transfer(False)
        w.deleteLater()
        try:
            if w.error or w.scope != self.scope:
                self.log.setPlainText(w.error or "Đã chuyển dự án.")
                m.status.setText(self.log.toPlainText())
                return
            if w.action=="photos":
                if w.result:
                    if w.only: m.details()
                    else: m.reload()
                self.log.setPlainText(f"Đã tải thêm {w.result} ảnh.")
                return
            url,key,secret,_ = w.credentials
            if w.action=="projects":
                self.remote.clear()
                for ident,info in w.result.items():
                    name = info["name"]
                    if info["site"]==w.site and digest([name,w.site])==ident:
                        self.remote.addItem(f'{name}  ·  {info["count"]} sản phẩm', (url,w.site,name))
                self.log.setPlainText(f"{self.remote.count()} dự án trên cloud cho {w.site}")
                return
            version,count,images = w.result
            if w.action=="download":
                if not m.activate(m.projects.register(w.target/"metadata.json"),overview=False):
                    self.log.setPlainText("Đã tải. Mở thư mục mới từ Tổng quan để tiếp tục.")
                    return
                self.refresh()
            for field,value in zip(self.fields,(url,key,secret,w.name)):
                field.setText(value)
            self.auto.setChecked(w.auto)
            if self.persist(version):
                m.status.setText(f"Cloud · {count} sản phẩm · {images} ảnh · đang đồng bộ bài")
                self.start()
        except Exception as e:
            self.log.setPlainText("Chưa liên kết được dự án · "+type(e).__name__)
        finally:
            w.credentials = None

    def values(self, optional=False):
        url, key, secret, name = [f.text().strip() for f in self.fields]
        url = url.rstrip("/")
        if not secret and self.config and url == self.config["url"]:
            secret = vault.get_password(SERVICE, self.config["credential"]) or ""
        if optional and not name: name = 'lookup'
        check_config(url, key, secret, name)
        return url, key, secret, name

    def persist(self, version=None):
        try:
            if not self.manager.index:
                raise ValueError("Mở dự án trước khi lưu.")
            url, key, secret, name = self.values()
            credential = "cloud:" + digest([self.scope, url, secret])
            vault.set_password(SERVICE, credential, secret)
            config = dict(url=url, key=key, credential=credential, name=name, auto=self.auto.isChecked())
            if all(self.config.get(k)==config[k] for k in ("url","name")):
                config.update({k:self.config[k] for k in ("last","badges","version") if k in self.config})
            if version: config['version'] = version
            write_record(self.path, config)
            self.scope = None
            self.refresh()
            self.log.setPlainText("Đã lưu cho dự án này. Bấm Đồng bộ ngay để gửi và nhận bài.")
            return True
        except ValueError as exc:
            self.log.setPlainText(str(exc))
        except Exception:
            self.log.setPlainText("Không lưu được cấu hình hoặc mã trong Windows Credential Manager.")

    def writer_config(self):
        self.refresh()
        c = self.config
        if not c.get("auto"):
            return None
        url, key, name = c["url"], c["key"], c["name"]
        secret = vault.get_password(SERVICE, c["credential"]) or ""
        check_config(url, key, secret, name)
        project = digest([name, self.manager.site.rstrip("/")])
        state = self.path.parent / "state" / (digest([self.scope,url,project]) + ".json")
        return (url,key,secret,project), state, c.get('version')

    def tick(self):
        self.refresh()
        m = self.manager
        if (self.config.get("auto") and not self.worker and not QApplication.activeModalWidget()
                and not getattr(m,"daily_job",None)
                and not getattr(getattr(m.channel_panel,"cleanup",None),"job",None)
                and not m.job and not m.pdf.proc and not m.imports.board.job and not m.imports.photo.job
                and not m.imports.board.reference and not m.channel_panel.testing):
            self.start(auto=True)

    def start(self, *, test=False, auto=False):
        self.refresh()
        m = self.manager
        if self.worker or (not test and not m.index) or not m.free():
            return
        try:
            if test:
                url, key, secret, name = self.values(optional=True)
            else:
                c = self.config
                if not c:
                    m.page(4)
                    m.channel_panel.group.button(3).click()
                    self.log.setPlainText("Lưu cấu hình trước khi đồng bộ.")
                    return
                url, key, name = c["url"], c["key"], c["name"]
                secret = vault.get_password(SERVICE, c["credential"]) or ""
                check_config(url, key, secret, name)
                if not auto and ((url,key,secret,name) != self.values() or self.auto.isChecked() != c["auto"]):
                    raise ValueError("Lưu thay đổi trước khi đồng bộ.")
            project = digest([name, m.site.rstrip("/")])
            w = Worker(self)
            w.credentials = (url, key, secret, project)
            w.index, w.name, w.site = m.index, name, m.site.rstrip("/")
            w.version = self.config.get("version")
            w.testing, w.error, w.scope = test, "", self.scope
            w.state = self.path.parent / "state" / (digest([self.scope,url,project]) + ".json")
            w.baseline = read(w.state) if w.state.exists() else {}
            w.rows = {r["sku"]: (r["path"],r["name"]) for r in m.items
                      if r["sku"].strip() and not r["duplicate"]}
            w.excluded = len(m.items) - len(w.rows)
            w.approved, w.web, w.choices = m.store.approved(), web_states(m.store), self.choices.copy()
            self.worker = w
            self.setEnabled(False)
            m.cloud_button.setText("Đang kết nối…" if test else "Đang đồng bộ…")
            w.finished.connect(self.done)
            w.start()
        except ValueError as exc:
            self.log.setPlainText(str(exc))
            m.cloud_button.setText("Lỗi đồng bộ")
        except Exception:
            m.cloud_button.setText("Lỗi đồng bộ")
            self.log.setPlainText("Không đọc được cấu hình. Kiểm tra mã đồng bộ đã lưu.")

    def done(self):
        m, w = self.manager, self.worker
        self.worker = None
        w.deleteLater()
        self.setEnabled(True)
        self.refresh()
        if self.scope != w.scope:
            return
        text = "Đã kết nối · Không gửi bài khi kiểm tra."
        label = "Cloud · Đã kết nối"
        sent = received = 0
        try:
            if w.error:
                if self.remote_writers and not w.testing:
                    self.remote_writers={}
                    m.update_remote_writers()
                label, text = "Lỗi đồng bộ", w.error
                if getattr(w,"offline",False) and not w.testing and self.config.get("auto"):
                    label="Ngoại tuyến · Đã giữ bài"
                    text=f"Mất kết nối · thử lại sau {self.retry_ms//1000} giây. Bài trên máy được giữ nguyên."
                    self.timer.setInterval(self.retry_ms)
                    self.retry_ms=min(30000,self.retry_ms*2)
            elif getattr(w,"next_version",None):
                self.config["version"]=w.next_version
                write_record(self.path,self.config)
                m.reload()
                m.cloud_button.setText("Đã cập nhật danh mục")
                QTimer.singleShot(100,self.tick)
                return
            elif not w.testing:
                self.retry_ms=3000
                self.timer.setInterval(30000)
                received, failed = finish(m.store,w.rows,w.articles,w.result,w.state,w.baseline)
                _, pulls, conflicts, sent, missing = w.result
                self.choices.clear()
                self.conflicts = {k:v for k,v in conflicts.items() if isinstance(v,tuple)}
                self.resolve.setVisible(bool(self.conflicts))
                now = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
                self.badges = {k:f"Đã khớp · v{v[0]}" for k,v in w.baseline.items() if k in w.rows}
                self.badges.update(dict.fromkeys(conflicts,"Khác biệt"))
                self.badges.update(dict.fromkeys(failed,"Lỗi nhận"))
                self.badges.update(dict.fromkeys(w.skipped,"Bỏ qua"))
                self.badges.update(dict.fromkeys(w.held,"Giữ bản dở"))
                self.config["badges"] = self.badges
                self.config["last"] = now
                write_record(self.path, self.config)
                mode = "Trực tiếp" if self.listener and self.listener.online.is_set() else "Cloud"
                label = f"{mode} · {now[-8:]}"
                if received or sent:
                    label=f"Cloud · ↓ {received}   ↑ {sent} · {now[-8:]}"
                text = (f"{now}   ·   Gửi {sent}   ·   Nhận {received}   ·   Khác biệt {len(conflicts)}"
                        f"   ·   Bỏ qua {len(w.skipped)+w.excluded}   ·   Chưa ghép {missing}")
                if w.held:
                    label += f" · {len(w.held)} bản dở"
                    text += "\nĐang giữ bản sửa dở trên máy · " + ", ".join(w.held)
                if conflicts or failed or set(w.skipped)-set(w.held) or missing:
                    label = "Kiểm tra đồng bộ"
                for sku, detail in conflicts.items():
                    text += f"\n{sku} · " + ("Hai bản khác nhau" if isinstance(detail,tuple) else detail)
                for sku, detail in failed.items():
                    text += f"\n{sku} · {detail}"
                if set(w.skipped)-set(w.held):
                    text += "\nLỗi hoặc nguồn thay đổi · " + ", ".join(sorted(set(w.skipped)-set(w.held)))
                if missing:
                    text += "\nKiểm tra SKU trùng, nguồn sản phẩm hoặc bản chờ trên máy này."
                if w.excluded:
                    text += f"\n{w.excluded} dòng thiếu hoặc trùng SKU vẫn giữ trong danh mục."
                writing=w.catalogues.get(digest([w.name,w.site]),{}).get("writing",{})
                changed=self.remote_writers!=writing
                self.remote_writers=writing
                if pulls:
                    m.reload()
                elif changed:
                    m.update_remote_writers()
        except Exception as exc:
            label, text = "Kiểm tra đồng bộ", "Lưu chưa hoàn tất · " + type(exc).__name__
            m.reload()
        self.log.setPlainText(text)
        self.needs_attention = bool(getattr(w,"held",[])) or label in ("Kiểm tra đồng bộ","Lỗi đồng bộ")
        m.cloud_button.setText(label)
        m.cloud_button.setToolTip(text[:500])
        m.status.setText(text.splitlines()[0])
        if not w.testing:
            event = text.splitlines()[0]
            message = text.partition("   ·   ")[2] or text
            if sent or received or ((w.error or label=="Kiểm tra đồng bộ") and message!=getattr(self,"last_event",None)):
                m.store.log("","Supabase",event)
            self.last_event = message

    def choose(self):
        for sku, (rev, local, other) in self.conflicts.items():
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Chọn phiên bản · " + sku)
            dialog.setTextFormat(Qt.PlainText)
            def describe(item):
                return item["content"]["title"] + " · " + str(len(item["content"]["content_html"])) + " ký tự HTML"
            dialog.setText("Máy này · " + describe(local) + "\nCloud · " + describe(other)
                           + "\nBản cũ được lưu trên máy này. Xem chi tiết để so sánh.")
            dialog.setDetailedText("Máy này\n" + str(local) + "\n\nCloud\n" + str(other))
            left = dialog.addButton("Giữ máy này", QMessageBox.ActionRole)
            right = dialog.addButton("Nhận từ cloud", QMessageBox.ActionRole)
            dialog.addButton("Dừng", QMessageBox.RejectRole)
            dialog.exec()
            if dialog.clickedButton() not in (left,right):
                break
            archive = self.path.parent / "conflicts" / (digest([sku,local,other]) + ".json")
            try:
                write_record(archive, dict(sku=sku,local=local,cloud=other))
            except OSError:
                self.log.setPlainText("Không lưu được hai bản. Chưa áp dụng lựa chọn.")
                self.choices.clear()
                return
            self.choices[sku] = (rev, digest(local), "local" if dialog.clickedButton() == left else "remote")
        if self.choices:
            self.start()
