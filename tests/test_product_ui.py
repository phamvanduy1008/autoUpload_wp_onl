import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from auto_upload.ui import catalogue_app as ui


class ProductViewTest(unittest.TestCase):
    def test_search(self):
        self.assertEqual(ui.folded(" ĐỰNG HỘP "),"dung hop")
        self.assertEqual(ui.folded("hộp"),"hop")

    def test_groups_preview_and_publish_boundary(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        app=QApplication.instance() or QApplication([])
        with patch("auto_upload.channels.active",None), patch.object(ui,"APP",Path("nonexistent-test-root")), patch.object(ui,"HOME",Path("nonexistent-test-root")), patch.object(ui,"QMessageBox"), patch.object(ui,"Registry"), patch.object(ui,"QSettings") as settings, \
             patch.object(ui,"records") as records, patch.object(ui,"read",return_value={}), \
             patch.object(ui,"render_preview",return_value=("Generated article","SEO report")), \
             patch.object(ui,"article_for",return_value={"content":{"requires_review":False}}), \
             patch.object(ui,"audit",return_value={"checks":{"title":True},"main_words":1060}):
            settings.return_value.value.return_value=""
            ui.Registry.return_value.remote.return_value={}
            ui.Registry.return_value.prices.return_value={}
            ui.Registry.return_value.indexed_products.side_effect=lambda *_:iter(records.return_value)
            records.return_value=[(Path(f"test-{i}.json"),{"Mã sản phẩm":str(i),
                "Tiêu đề bảng":group,"Nhóm hàng":"Small","Tên sản phẩm":"Name"})
                for i,group in enumerate(["A","B","A"])]
            w=ui.Manager()
            try:
                w.index=Path("test.json")
                w.reload()
                w.page(1)
                self.assertTrue(all(b.isHidden() for b in w.web_buttons))
                self.assertEqual(len(w.cards),3)
                w.items[0].update(duplicate=True)
                w.items[1].update(flags=["Kiểm tra nguồn"])
                w.populate()
                w.filter.setCurrentText("Cần xử lý")
                self.assertEqual(w.visible,[0])
                w.filter.setCurrentText("Chưa viết")
                self.assertEqual(w.visible,[1,2])
                w.set_ai_state(1,"Đang viết","test")
                self.assertEqual(w.visible,[2])
                w.set_ai_state(1,"Đã dừng","test",active=False)
                w.items[0].update(duplicate=False)
                w.items[1].update(flags=[])
                w.populate()
                w.filter.setCurrentText("Lỗi · Thiếu giá")
                self.assertEqual(len(w.visible),3)
                self.assertEqual(w.table.item(0,9).text(),"Thiếu giá")
                w.quick_chips["Chưa viết"].click()
                self.assertEqual(w.filter.currentText(),"Chưa viết")
                w.quick_chips["Mọi trạng thái"].click()
                w.mark(True)
                w.select_group("A")
                w.keep_current()
                self.assertEqual(len(w.selected),2)
                w.mark(False)
                w.select_group("")
                w.cards[1][1].click()
                self.assertEqual(w.visible,[0,2])
                w.mark(True)
                w.cards[2][1].click()
                w.mark(True)
                self.assertEqual([r["sku"] for r in w.picked()],["1"])
                self.assertEqual(len(w.selected),3)
                w.job=SimpleNamespace(job="Viết AI")
                w.update_status(1,"1","Đã viết")
                self.assertFalse(w.picked())
                self.assertEqual(len(w.selected),2)
                self.assertEqual(w.table.item(1,0).checkState(),ui.Qt.Unchecked)
                w.mark(True)
                w.update_status(2,"1","Lỗi · 503")
                self.assertEqual(w.table.item(1,8).text(),"Chờ duyệt")
                self.assertEqual(w.table.item(1,9).text(),"API 503")
                self.assertEqual(len(w.picked()),1)
                w.job=None
                self.assertIn("Generated article",w.info.toPlainText())
                with patch.object(w,"launch") as launch:
                    w.action("Đồng bộ")
                    launch.assert_not_called()
                    w.page(2)
                    self.assertEqual(len(w.visible),1)
                    w.action("Đồng bộ")
                    self.assertEqual(len(launch.call_args.args[1]),1)
                    launch.reset_mock()
                    w.public_button.click()
                    launch.assert_not_called()
                    row=w.picked()[0]
                    self.assertFalse(w.public_button.isEnabled())
                    row.update(pid=12,remote="draft")
                    w.count()
                    self.assertTrue(w.public_button.isEnabled())
                    w.public_button.click()
                    launch.assert_called_once_with("Đối chiếu",[dict(row,operation="Đăng ngay",blocked="")])
                    launch.reset_mock()
                    row.update(pid=None,remote="",price=100,valid=True)
                    ui.QMessageBox.question.return_value=ui.QMessageBox.Yes
                    w.draft_button.click()
                    launch.assert_called_once_with("Lưu nháp",[row])
                w.page(1)
                self.assertEqual(w.visible,[1])
                w.mark(False)
                self.assertFalse(w.picked())
                w.store.remote.return_value={"0":(10,"publish",""),"1":(11,"draft","")}
                w.reload()
                w.page(5)
                self.assertEqual(w.overview_stats[-1].text(),"1")
                self.assertEqual(w.groups_table.item(0,5).text(),"1")
                w.open_group(0,5)
                self.assertEqual(w.visible,[0])
                self.assertEqual(w.table.item(0,6).text(),"Đã đăng")
                self.assertIn("Chưa viết",w.table.item(0,6).toolTip())
                self.assertIn("1 đã đăng",w.summary.text())
                w.select_group("")
                w.filter.setCurrentText("Bản nháp")
                self.assertEqual(w.visible,[1])
                w.page(2)
                w.filter.setCurrentText("Đã đăng")
                self.assertEqual(w.visible,[0])
                w.items[0].update(valid=True,score="15/19",ok=True,state="Đã duyệt")
                w.page(6)
                w.review.filter.setCurrentText("Đã đăng")
                self.assertEqual(w.review.current()["sku"],"0")
                self.assertIn("Đã đăng",w.review.title.text())
                w.page(1)
                w.populate()
                w.filter.setCurrentText("Đã duyệt")
                self.assertEqual(w.visible,[0])
                self.assertEqual(w.table.item(0,8).text(),"Đã duyệt")
                self.assertEqual(w.table.item(0,6).text(),"Đã đăng")
            finally:
                w.job=None
                w.close()
                app.processEvents()
