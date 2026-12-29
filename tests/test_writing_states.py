import unittest
from auto_upload.writing_state import writing_state, STATES


class WritingStates(unittest.TestCase):
    def test_saved_and_transient(self):
        r = dict(sku="X",valid=True,words=1050)
        self.assertEqual(writing_state(r),"Chờ duyệt")
        for field in ("needs_repair","requires_review","duplicate","has_candidate","seo_duplicates"):
            self.assertEqual(writing_state(dict(r,**{field:True})),"Cần xử lý")
        self.assertEqual(writing_state(dict(r,error="429",ok=True)),"Đã duyệt")
        self.assertEqual(writing_state(dict(r,error="429")),"Chờ duyệt")
        self.assertEqual(writing_state(dict(sku="X",error="429")),"Lỗi")
        self.assertEqual(writing_state(r,("Chờ sửa","")),"Chờ sửa")
        self.assertEqual(writing_state(r,("Đang sửa","")),"Đang sửa")
        self.assertEqual(len(set(STATES)),9)

    def test_dialog_defaults(self):
        from PySide6.QtWidgets import QApplication, QWidget, QLineEdit, QComboBox
        from auto_upload.ui.writing_dialog import WritingDialog
        app=QApplication.instance() or QApplication([])
        parent=QWidget()
        parent.items=[]
        parent.model=QComboBox()
        parent.fallbacks=QLineEdit()
        rows=[dict(sku=str(i),stt=i,valid=i>1,error="429" if i in (1,2) else "",words=800 if i==3 else 1100) for i in range(4)]
        d=WritingDialog(parent,"A",rows)
        self.assertEqual([r["sku"] for r in d.chosen],["0","1"])
        self.assertFalse(d.quality.isChecked() or d.length.isChecked())
        d.close()

    def test_issue_priority(self):
        from auto_upload.writing_state import ranked_issues,issue_caption
        from auto_upload.product_review import issue
        r=dict(sku="a",problems=[issue("MISSING_PRICE","Giá",""),issue("UNSUPPORTED_CLAIM","Nguồn","")])
        self.assertEqual(issue_caption(ranked_issues(r)),"Nguồn")
        self.assertEqual(issue_caption(ranked_issues(dict(r,error="Lỗi 429"))),"API 429")


class ResumeTests(unittest.TestCase):
    def test_only_selected_repairs(self):
        import sqlite3
        from pathlib import Path
        from auto_upload.job_queue import WritingQueue
        q=WritingQueue(sqlite3.connect(":memory:"))
        item=dict(path=Path("A.json"),source="S",sku="A",valid=True)
        other=dict(item,path=Path("B.json"),sku="B")
        tasks=q.enqueue("site","Viết AI",[item,other])
        for task in tasks:q.defer(task,{"repair_body":True},1)
        self.assertEqual([r["sku"] for r in q.selected_repairs("site",[other])],["B"])
        self.assertFalse(q.selected_repairs("site",[dict(item,source="changed")]))
        self.assertFalse(q.selected_repairs("site",[dict(item,ok=True)]))
        self.assertFalse(q.selected_repairs("other",[item]))

    def test_scope(self):
        from auto_upload.product_review import scoped_edits
        from types import SimpleNamespace as Fix
        fields={"part123":"old"}
        valid=Fix(id="123",text="new")
        self.assertEqual(scoped_edits(fields,[valid,Fix(id="title",text="other")]),{"part123":"new"})
        self.assertFalse(scoped_edits(fields,[valid,Fix(id="part123",text="conflict")]))
        self.assertFalse(scoped_edits(fields,[Fix(id="part123",text="<p>bad</p>")]))
