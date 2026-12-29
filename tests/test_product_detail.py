import unittest
from auto_upload import product_review as review
from tests.test_automation import full_example


class DetailTests(unittest.TestCase):
    def test_legacy(self):
        self.assertIn("381",review.failure("Lỗi · 619/1.000 từ")["text"])
        self.assertEqual(review.failure("ServerError 503")["code"],"API_503")

    def test_recompute(self):
        c=full_example()
        c.update(focus_keyword="Hộp đựng thực phẩm",review_reason="focus_keyword · 0.1")
        codes={i["code"] for i in review.diagnose({},dict(content=c))}
        self.assertNotIn("KEYWORD_LENGTH",codes)
        self.assertIn("KEYWORD_DISTRIBUTION",codes)
        self.assertIn("MISSING_PRICE",codes)

    def test_history(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as temp:
            p=Path(temp)/"0001.json"
            data=dict(content=full_example())
            review.record(p,{},data)
            review.record(p,{},data)
            data["content"]["meta_description"]="a"*144
            review.record(p,{},data)
            events=review.load(p)["events"]
            self.assertEqual(len(events),2)
            self.assertIn("META_LENGTH",events[-1]["resolved"])

    def test_dialog_navigation(self):
        from auto_upload.ui.product_detail import ProductDetail
        from PySide6.QtWidgets import QApplication,QWidget
        from unittest.mock import Mock
        from tempfile import TemporaryDirectory
        from pathlib import Path
        app=QApplication.instance() or QApplication([])
        host=QWidget()
        host.store=Mock()
        host.store.project_events.return_value=[]
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"1.json"
            path.write_text("{}")
            row=dict(path=path,name="Rocket",sku="A",price=1,state="Lỗi",remote="",valid=False,
                     photo=path.parent/"a.png",error="619/1.000 từ",seo_duplicates=[],flags=[],duplicate=False,ok=False)
            d=ProductDetail(host,[row,dict(row,name="B")],0)
            self.assertIn("381",d.hint.toPlainText())
            self.assertFalse(d.approve.isEnabled())
            d.next.click()
            self.assertEqual(d.title.text(),"B")
            d.close()
            from PySide6.QtCore import QObject,Signal
            class Job(QObject):
                job="Viết AI"
                writing=Signal(str,str,str)
                progress=Signal(int,str,str)
                finished=Signal()
            host.job=Job()
            host.site="local"
            host.items=[row]
            host.ai_activity={path:("Đang viết","Đang xử lý")}
            host.ai_trace={("local",path):[]}
            d=ProductDetail(host,[row],0)
            self.assertFalse(d.rewrite.isEnabled())
            self.assertTrue(d.fields[0].isReadOnly())
            host.ai_trace["local",path].append(("13:40","Lượt gọi","300 token"))
            host.job.writing.emit("B","Lượt gọi","khác")
            self.assertNotIn("300 token",d.timeline.toPlainText())
            host.job.writing.emit("A","Lượt gọi","300 token")
            self.assertIn("300 token",d.timeline.toPlainText())
            host.job.finished.emit()
            self.assertTrue(d.rewrite.isEnabled())
            d.close()

    def test_sentence_locator(self):
        c=full_example()
        sentence=" ".join(["dài"]*21)+"."
        c["content_html"]=c["content_html"].replace("Thông tin sản phẩm.",sentence,1)
        found=next(i for i in review.diagnose({},dict(content=c)) if i["code"]=="LONG_SENTENCE")
        self.assertEqual(found["fragment"],sentence)
        self.assertIn("Mục 1, đoạn 1",found["text"])

    def test_scopes(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as temp:
            root=Path(temp)
            path=root/"a.json"
            p={"Tiêu đề bảng":"A"}
            review.save_notes(path,p,["riêng","nhóm","chung","xác minh"])
            self.assertEqual(review.notes(root/"b.json",p),["","nhóm","chung",""])
            self.assertEqual(review.notes(root/"b.json",{}),["","","chung",""])
            enriched,notes=review.context(path,p)
            self.assertIn("xác minh",enriched["Mô tả sản phẩm"])
            self.assertNotIn("Mô tả sản phẩm",p)
            self.assertIn("riêng",notes)

    def test_scoped_edit(self):
        c=full_example()
        issue=review.issue("META_LENGTH","Meta","Sửa")
        fields,_=review.targets(c,issue)
        self.assertEqual(list(fields),["meta_description"])
        fields,_=review.targets(c,dict(issue,code="KEYWORD_DISTRIBUTION"))
        self.assertEqual(len(fields),3)
        self.assertNotIn("{{IMAGE_",str(fields))

    def test_patch_only_meta(self):
        from auto_upload.automation import read,save,sidecar,digest
        from auto_upload.content.optimized_writer import Patches
        from auto_upload.content.fast_editor import Review
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as temp:
            path=Path(temp)/"1.json"
            path.write_text("{}")
            save(path,{},dict(content=full_example(),model="test"))
            old=read(sidecar(path))
            problem=next(x for x in review.diagnose({},old) if x["code"]=="META_LENGTH")
            row=dict(edit_issue=problem,edit_hash=digest(old))
            value="Hộp thực phẩm "+("mẫu "*33)
            proposal=Patches(edits=[dict(id="meta_description",text=value)])
            with patch("auto_upload.content.optimized_writer.stream",side_effect=[proposal,Review(rejected=[])]):
                review.patch_article(path,{},row,None,None,"test","",None)
            edited=read(sidecar(path))["content"]
            self.assertEqual(edited["meta_description"],value.strip())
            self.assertEqual(edited["title"],old["content"]["title"])

    def test_compare_and_versions(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from auto_upload.automation import digest
        with TemporaryDirectory() as temp:
            p=Path(temp)/"1.json"
            c=full_example()
            review.archive(p,dict(content=c,source=digest({})))
            self.assertEqual(len(list(review.versions(p,{}))),1)
            self.assertFalse(list(review.versions(p,{"x":1})))
            self.assertIn("&lt;abc&gt;",review.compare(c,dict(c,title="<abc>")))
