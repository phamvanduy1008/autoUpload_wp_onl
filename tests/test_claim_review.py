import unittest
import auto_upload
from auto_upload.content import claim_review as c
from auto_upload.content.optimized_writer import Article,Section

class Claims(unittest.TestCase):
    def setUp(self):
        self.source={"Tên sản phẩm":"Mẫu thử", "Mô tả gốc":"- Thời gian hoạt động 4 giờ.\n- Không dùng khi ướt."}
        self.body=Article(focus_keyword="Mẫu thử",introduction="Mẫu thử",review_reason="",
            sections=[Section(heading="Mục",paragraphs=["Không dùng khi ướt. Thời gian hoạt động 8 giờ."])]+
                [Section(heading="Mục",paragraphs=["Không dùng khi ướt."]) for _ in range(2)])

    def test_wrong_number_and_unchanged_neighbors(self):
        self.assertTrue(c.needs_review(self.body,self.source))
        before=self.body.model_dump()
        draft,changes,pending=c.review(self.body,self.source,lambda *a:c.Links(pairs=["1:3","2:2"]))
        self.assertEqual(self.body.model_dump(),before)
        self.assertEqual(len(changes),1)
        self.assertFalse(pending)
        self.assertEqual(draft.sections[0].paragraphs,["Không dùng khi ướt. Thời gian hoạt động 4 giờ."])

    def test_invalid(self):
        for pairs in [[],["1:0"],["1:99"],["1:1","1:2"],["s1"]]:
            with self.assertRaises(ValueError):
                c.review(self.body,self.source,lambda *a:c.Links(pairs=pairs))

    def test_bad_citation(self):
        for text,fact in [("Dùng khi ướt.","Không dùng khi ướt."),
              ("Sạc 5 giờ.","Sạc 5 phút."),("Chế độ thấp 4 giờ.","Chế độ thấp 2 giờ, cao 4 giờ."),
              ("Nhựa giúp chống nóng.","Chất liệu nhựa.")]:
            self.assertFalse(c.supported(text,fact,"Mẫu thử"),text)

    def test_missing(self):
        with self.assertRaises(ValueError):
            c.review(self.body,dict(self.source,**{"Mô tả gốc":""}),None)
