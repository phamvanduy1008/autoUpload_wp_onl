import unittest
from unittest.mock import Mock
from auto_upload.publishing.wordpress_client import Publisher


class V8(unittest.TestCase):
    def test_tags(self):
        pub=Publisher.__new__(Publisher)
        pub.woo=True
        pub.route="wc/v3/products"
        pub.request=Mock(return_value=[dict(id=i,slug=f"tag-{i}") for i in range(1,10)])
        pub.ensure=Mock(return_value=(dict(id=10,slug="tag-10"),True))
        ids=pub.product_tags([f"Tag {i}" for i in range(1,11)],{"tags":[{"id":91}]})
        self.assertEqual(ids,list(range(1,11))+[91])
        pub.ensure.assert_called_once()
        pub.request.return_value={"tags":[{"id":1}]}
        with self.assertRaises(ValueError):
            pub.verify_seo({"id":5},{"tags":[{"id":i} for i in ids]})

    def test_title(self):
        from auto_upload.content.seo_v8 import titled_body
        from auto_upload.content.seo_checks import main_words
        body="<h3>Thông tin sản phẩm</h3><h3>Nội dung</h3>Hai từ"
        text=titled_body("A & B",body)
        self.assertTrue(text.startswith("<p>A &amp; B</p>"))
        self.assertEqual(titled_body("A & B",text),text)
        self.assertEqual(main_words(text),2)

    def test_keyword(self):
        from auto_upload.content.seo_v8 import phrase_words,preferred_phrase
        key=preferred_phrase("Hộp đựng thực phẩm nắp dẻo chia 3 ngăn Sanada, 75ml x 3")
        self.assertEqual(key,"Hộp đựng thực phẩm Sanada")
        self.assertEqual(phrase_words(key),5)
        self.assertEqual(phrase_words("Hộp - nhựa PP"),3)

    def test_reject_three_words(self):
        from auto_upload.content.seo_checks import audit
        from tests.test_automation import full_example
        self.assertFalse(audit({},full_example())["checks"]["Độ dài cụm từ khóa"])

    def test_five_of_six(self):
        from auto_upload.content.seo_checks import audit
        from tests.test_automation import full_example
        data=full_example()
        key="Hộp đựng thực phẩm Sanada"
        data.update(focus_keyword=key,content_html="<h3>Thông tin sản phẩm</h3>"+f"<h3>{key}</h3>"*5+
                    "<h3>Vệ sinh</h3><h3>THÔNG TIN LIÊN HỆ - TƯ VẤN</h3>")
        report=audit({},data)
        self.assertEqual((report["headings_with_keyword"],report["heading_count"]),(5,6))
        self.assertTrue(report["checks"]["Từ khóa trong tiêu đề phụ"])

    def test_distinct_slugs(self):
        from auto_upload.content.seo_v8 import tags_for,normalize
        content=dict(keywords=["Hộp","hop"]+[f"Thẻ {i}" for i in range(8)],focus_keyword="Tên hộp",title="Tên")
        self.assertEqual(tags_for(content,{})[-1],"Tên hộp")
        with self.assertRaises(ValueError):
            normalize({},{"source":"old"})

    def test_normalization_cancel_keeps_data(self):
        from unittest.mock import patch
        from auto_upload.ui.catalogue_app import Manager
        ui=Mock(calendar=False)
        ui.picked.return_value=[dict(valid=True,path="article",sku="123")]
        info=dict(checks={},main_words=1050,headings_with_keyword=5,heading_count=6)
        with patch("auto_upload.ui.catalogue_app.read",return_value={}), \
             patch("auto_upload.ui.catalogue_app.article_for",return_value=dict(content={})), \
             patch("auto_upload.ui.catalogue_app.audit",return_value=info), \
             patch("auto_upload.content.seo_v8.normalize",return_value=dict(content=dict(title="A"),seo_preflight=info)), \
             patch("auto_upload.ui.tools_dialogs.confirm_rows",return_value=False) as confirm, \
             patch("auto_upload.ui.catalogue_app.save") as save:
            Manager.normalize_seo(ui)
            confirm.assert_called_once()
            ui.protect.assert_not_called()
            save.assert_not_called()

    def test_normalization_snapshot(self):
        from auto_upload.content.gemini_content import digest
        from auto_upload.content.seo_v8 import normalize
        from tests.test_automation import full_example
        product={"Tên sản phẩm":"Hộp đựng thực phẩm nắp dẻo chia 3 ngăn Sanada, 75ml x 3",
                 "Mô tả sản phẩm":"75ml x 3 ngăn. Nhựa PP, gia vị, đồ khô, tủ đông, lò vi sóng. Sản xuất tại Nhật."}
        source=dict(content=full_example(),source=digest(product),repair_body={})
        original=digest(source)
        proposal=normalize(product,source)
        self.assertEqual(digest(source),original)
        self.assertEqual(proposal,normalize(product,proposal))
        self.assertNotIn("repair_body",proposal)
        self.assertTrue(proposal["content"]["requires_review"])
        self.assertEqual(proposal["seo_preflight"]["headings_with_keyword"],5)
        self.assertEqual(len(set(proposal["content"]["keywords"])),10)
        self.assertIn("75 ml",proposal["content"]["meta_description"])
        self.assertEqual(proposal["content"]["content_html"].count("{{IMAGE_"),3)
