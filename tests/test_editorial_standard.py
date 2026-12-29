import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from auto_upload.content import editorial_standard as standard, optimized_writer as writer
from auto_upload.content.gemini_content import public_data
from auto_upload.content.seo_checks import editorial_issues, audit
from auto_upload.content.fact_guard import Evidence
from tests.test_automation import full_example


class EditorialStandardTests(unittest.TestCase):
    def setUp(self):
        self.product={"Tên sản phẩm":"Hộp đựng thực phẩm", "Mã sản phẩm":"ABC",
                      "Ảnh":"abc.png","Mô tả sản phẩm":"Nhựa PP. Dùng đựng đồ khô."}
        self.focus=self.product["Tên sản phẩm"]

    def test_same_output_on_repair_across_providers(self):
        focus=self.focus
        meta=focus+(" ví dụ"*7+".")*3
        draft=dict(focus_keyword=focus, title=focus, image_alt=focus, introduction=focus,
                   seo_title=focus+" và những điều cần cân nhắc khi chọn mua",
                   short_description=meta,meta_description=meta,image_caption=focus,
                   suggested_category="Hộp",review_reason="",keywords=[f"Thẻ {i}" for i in range(10)],
                   sections=[dict(heading=f"Thông tin mục {i}",paragraphs=[
                       focus+f" mục {i}. Hộp có nắp kín. "+" ".join(
                           f"Ví dụ {i} phần thứ {j} riêng biệt." for j in range(22))]) for i in range(6)])
        results=[]
        for model in ("gemini-3.5-flash-lite","groq:openai/gpt-oss-120b","openrouter:openrouter/free"):
            with self.subTest(model=model),patch.object(writer,"stream") as request:
                data=writer.fast_article(None,None,model,"key",None,"version",self.product,[],
                                         writer.RULES,0,saved=draft)
                request.assert_not_called()
                self.assertEqual(data["editorial_standard"],standard.VERSION)
                self.assertNotIn("nắp kín",data["content"]["content_html"])
                self.assertFalse(editorial_issues(self.product,data))
                report=audit(self.product,data["content"])
                self.assertEqual(report["headings_with_keyword"],5)
                self.assertEqual(sum(x is True for x in report["checks"].values()),15)
                results.append(data["content"])
        self.assertEqual(results[0],results[1])
        self.assertEqual(results[1],results[2])

    def test_direct_and_batch_check_source_and_layout(self):
        from auto_upload.content.gemini_content import result
        row=full_example()
        row["content_html"]=row["content_html"].replace("<h3>Mục 4</h3>","").replace("Tổng kết.","Hộp có nắp kín.")
        response=SimpleNamespace(text=json.dumps(row),usage_metadata=None)
        for mode in ("batch","direct","compact","staged","fast"):
            data=result(response,"any","k","v",mode,self.product)
            issues=" ".join(editorial_issues(self.product,data))
            self.assertIn("6 mục",issues)
            self.assertIn("nắp kín",issues)

    def test_numbered_columns(self):
        from auto_upload.content import column_writer as cw
        cols={"Màu":"Đỏ","Công suất":"6 W","Vật liệu":"Nhựa"}
        public=public_data(self.product)
        base=cw.compose(public,cols,cw.Plan(lead="Màu",topics=[
            cw.Topic(label=k,style="statement") for k in cols],review_reason=""))
        focus=base["focus_keyword"]
        draft=cw.SixSections(introduction=focus,short_description=focus,meta_description=focus,
            review_reason="",sections=[cw.Passage(heading=focus,text=focus+" màu đỏ.") for _ in range(6)])
        cw.integrate(base,draft,focus+" màu đỏ",[])
        self.assertEqual(len(base["sections"]),6)

    def test_no_false_positive_for_food_or_tidiness(self):
        source=standard.source_text(public_data(self.product))
        evidence=Evidence(source)
        for sentence in ("Hãy sắp xếp ngăn nắp.","Bạn muốn giữ nguyên hình dáng miếng bánh."):
            self.assertTrue(standard.safe_text(sentence,source,evidence))
        self.assertFalse(standard.safe_text("Hộp giữ nguyên hình dáng khi đông lạnh.",source,evidence))

    def test_image_positions_and_sentence_limit(self):
        c=full_example()
        self.assertFalse(standard.layout_issues(c))
        c["content_html"]=c["content_html"].replace("{{IMAGE_2}}","").replace("Tổng kết.","từ "*21)
        issues=" ".join(standard.layout_issues(c))
        self.assertIn("ba ảnh",issues)
        self.assertIn("20 từ",issues)
