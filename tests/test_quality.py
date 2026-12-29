import unittest
from auto_upload.content.seo_checks import main_words
from auto_upload.ui.quality import metrics
from auto_upload.content.fact_guard import Evidence


class Quality(unittest.TestCase):
    def test_html(self):
        for h in ("h2","h3"):
            self.assertEqual(main_words(f"<{h}>Thông tin</{h}>lead<{h} class='a'>Dùng</{h}>một hai<h2>THÔNG TIN LIÊN HỆ</h2>ba"),2)
    def test_highlight(self):
        from PySide6.QtWidgets import QApplication,QTextBrowser
        from auto_upload.ui.quality import annotate
        app=QApplication.instance() or QApplication([])
        browser=QTextBrowser()
        body="<p>Hộp 500 ml.</p>"
        browser.setHtml(body)
        findings=annotate(browser,{"Tên sản phẩm":"Hộp 200 ml"},{"content_html":body})
        self.assertIn("500 ml",findings[0])
        self.assertTrue(browser.document().find("500 ml").charFormat().background().color().name()=="#ffe399")
        browser.close()

    def test_claim(self):
        self.assertTrue(Evidence("Hộp").issues("Sản xuất tại Nhật Bản"))
    def test_models(self):
        r=dict(valid=True,group="G",model="B",score="14/19",seconds=2,
               calls=[dict(model="A",error="503"),dict(model="B",usage=dict(input=4,thinking=7,output=9))])
        self.assertEqual(metrics([r])["G","B"],[1,14,2,1,1,4,16])
