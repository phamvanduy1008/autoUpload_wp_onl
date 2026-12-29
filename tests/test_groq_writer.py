import unittest

from auto_upload.content import groq_writer as writer, editorial_standard as standard
from auto_upload.content.fact_guard import Evidence


class GroqTests(unittest.TestCase):
    def setUp(self):
        self.public={"Tên sản phẩm":"Hộp đựng thực phẩm màu đỏ","Danh mục":"Gia dụng",
                     "Mô tả gốc":"Nhựa PP, 440ml. Kích thước 90 x 160 x 65 Hmm."}
        self.source=" ".join(self.public.values())
        self.evidence=Evidence(self.source)

    def test_risky_claims(self):
        for claim in ("Hộp có nắp.", "Hộp cao 160mm.", "Hộp trong suốt.", "Dung tích 500ml."):
            self.assertFalse(standard.safe_text(claim,self.source,self.evidence),claim)
        self.assertTrue(standard.safe_text("Hộp màu đỏ.",self.source,self.evidence))

    def test_draft(self):
        def fake(parts,prompt,schema,stage):
            self.assertEqual(stage,"fast")
            self.assertIn("Cụm chính chỉ định (dữ liệu): "+self.public["Tên sản phẩm"],prompt)
            self.assertNotIn("14–17 từ",prompt)
            paragraph=dict(first="Hộp trong suốt.",second="Hộp màu đỏ.",third="Hộp màu đỏ.",fourth="Hộp có nắp.")
            sections={name:dict(heading="Khi chọn hộp",context=paragraph,example=paragraph,
                           comparison=paragraph,decision=paragraph) for name in writer.Chapters.model_fields}
            return schema(focus_keyword="Hộp",title="Hộp có nắp.",introduction="Hộp nhựa.",
                          meta_description="Hộp trong suốt.",keywords=["Thẻ "+str(i) for i in range(10)],
                          sections=sections)
        body=writer.generate(self.public,self.source,"","",self.evidence,fake)
        standard.polish(body,self.public,self.evidence)
        self.assertEqual(len(body.sections),6)
        self.assertEqual(len(body.keywords),10)
        self.assertEqual(body.sections[0].paragraphs,["Hộp màu đỏ."])
        self.assertNotIn("trong suốt",body.model_dump_json())
        self.assertNotIn("có nắp",body.model_dump_json())
        self.assertEqual(sum(body.focus_keyword in s.heading for s in body.sections),5)
        self.assertGreaterEqual(len(body.focus_keyword.split()),4)

    def test_focus_must_come_from_name(self):
        for name in ("Thiết bị đọc mã phòng kho", "Bộ bút vẽ nét mảnh", "Túi vải đi chợ"):
            self.assertEqual(writer.choose_focus(name,"Đặc tính không tồn tại"),name)
            self.assertEqual(writer.choose_focus(name,name),name)

    def test_new_category_without_code_branch(self):
        def fake(parts,prompt,schema,stage):
            para=dict(first="Bút có màu xanh.",second="Bạn có thể đối chiếu tên mẫu.",third="Màu xanh.",fourth="Bút vẽ.")
            section=dict(heading="Chọn màu",context=para,example=para,comparison=para,decision=para)
            return schema(focus_keyword="Bút vẽ màu xanh",introduction="Bút vẽ màu xanh.",
                          meta_description="Bút vẽ màu xanh.",keywords=["Thẻ "+str(i) for i in range(10)],
                          sections={k:section for k in writer.Chapters.model_fields})
        public={"Tên sản phẩm":"Bút vẽ màu xanh", "Mô tả gốc":"Bút có màu xanh.", "Danh mục":"Văn phòng"}
        source=standard.source_text(public)
        draft=writer.generate(public,source,"","",Evidence(source),fake)
        self.assertEqual(len(draft.sections),6)
        self.assertEqual(draft.title,public["Tên sản phẩm"])
        self.assertNotIn("hộp",draft.model_dump_json().lower())

    def test_claims_need_support(self):
        claim="Sản phẩm không gây tiếng ồn khi sử dụng."
        self.assertTrue(standard.unsupported_claim(claim,"Sản phẩm có ba chế độ."))
        self.assertFalse(standard.unsupported_claim(claim,claim))
        self.assertFalse(standard.unsupported_claim("Có đảm bảo hiệu quả không?",""))

    def test_no_category_specific_copy(self):
        self.assertNotIn("hộp hút ẩm",writer.PROMPT.casefold())
        self.assertNotIn("thực phẩm",writer.PROMPT.casefold())


class FirstPass(unittest.TestCase):
    def test_focus_complete(self):
        title="Set 2 hộp hút ẩm và làm thơm hương hoa"
        self.assertEqual(writer.choose_focus(title,"Set 2 hộp hút ẩm và làm"),"Set 2 hộp hút ẩm và làm thơm")
        self.assertEqual(writer.choose_focus("Bộ dụng cụ vệ sinh và làm sạch","Bộ dụng cụ vệ sinh và"),"Bộ dụng cụ vệ sinh và làm sạch")
