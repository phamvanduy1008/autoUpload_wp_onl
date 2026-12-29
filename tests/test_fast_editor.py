import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from auto_upload import catalogue_jobs as jobs
from auto_upload.content import fast_editor as editor, optimized_writer as ow
from auto_upload.content.seo_checks import audit, require_length, editorial_issues
from auto_upload.content.batch_rate import BudgetExpired
from auto_upload.job_queue import auto_write_rows


class FastEditorTests(unittest.TestCase):
    def setUp(self):
        key="Túi đựng đồ khô"
        self.product={"Tên sản phẩm":key,"Ảnh":"a.png","Mã sản phẩm":"ABC"}
        meta=key+(" ví dụ"*7+".")*3
        self.body=ow.Complete(title=key,focus_keyword=key,seo_title=key+" cho căn bếp gia đình và nhà hàng Nhật Bản",
            introduction=key,short_description=meta,meta_description=meta,
            image_alt=key,image_caption=key,suggested_category="Gia dụng",review_reason="",
            keywords=[f"test{i}" for i in range(10)],
            sections=[dict(heading=f"{key} mục {i}" if i<5 else "Cách lựa chọn",
                           paragraphs=[key+f" phần ví dụ {i}. "+" ".join(f"Ví dụ {i} phần thứ {j} riêng biệt." for j in range(18))])
                      for i in range(6)])
        self.extra=editor.Supplement(paragraphs=[
            editor.Addition(section=i,text=f"Ví dụ {i}. "+" ".join(f"Hãy so sánh kích thước mẫu {i}T{j} trước." for j in range(7)))
            for i in range(3)])

    def run_editor(self,*responses,client=None,repairs=0):
        with patch.object(ow,"stream",side_effect=[self.body,*responses]) as api:
            article=ow.fast_article(client,None,"test","key",[SimpleNamespace(parts=[])],"v",
                                    self.product,[],ow.RULES,repairs)
        return article,[call.args[5] for call in api.call_args_list]

    def test_deficit_only_verified_additions(self):
        result,stages=self.run_editor(self.extra,editor.Review(rejected=["1"]),editor.Review(rejected=[]),client=object())
        self.assertEqual(stages,["fast","supplement","verify","verify"])
        self.assertNotIn("Ví dụ 1.",result["content"]["content_html"])
        self.assertEqual(require_length(result["content"]),1030)
        self.assertFalse(editorial_issues(self.product,result))
        self.assertEqual(sum(v is True for v in audit(self.product,result["content"])["checks"].values()),15)

    def test_budget_does_not_destroy_partial(self):
        result,stages=self.run_editor(BudgetExpired())
        self.assertEqual(stages,["fast","supplement"])
        self.assertEqual(result["rewrite_error"],"BudgetExpired")
        self.assertIn("Độ dài nội dung chính",editorial_issues(self.product,result))

    def test_unverified_or_duplicate_additions(self):
        self.extra.paragraphs[1].text=self.extra.paragraphs[0].text
        self.extra.paragraphs[2].text+=" Túi nặng 555 kg."
        result,_=self.run_editor(self.extra,editor.Review(rejected=[]),BudgetExpired())
        self.assertEqual(audit(self.product,result["content"])["main_words"],971)
        self.assertNotIn("555",result["content"]["content_html"])

    def test_unconfirmed_claim_blocks_saving(self):
        result,_=self.run_editor(self.extra,editor.Review(rejected=[]),editor.Review(rejected=["0.0"]),client=object())
        self.assertIn("verify",editorial_issues(self.product,result))

    def test_previous_article_untouched_if_still_short(self):
        result,_=self.run_editor(BudgetExpired())
        with TemporaryDirectory() as tmp, patch.object(jobs,"HOME",Path(tmp)), \
             patch.object(jobs,"optimized",return_value=result),patch.object(jobs,"prepare",return_value=("abc",[],None)):
            path=Path(tmp)/"1.json"
            target=jobs.sidecar(path)
            target.write_text("old","utf8")
            message=jobs.generate(path,self.product,"test",None,None,True)
            self.assertTrue(message.startswith("Cần kiểm tra"))
            self.assertEqual(target.read_text("utf8"),"old")
            file,=(Path(tmp)/"pending_editor").glob("*.json")
            self.assertEqual(json.loads(file.read_text("utf8"))["seo_preflight"]["main_words"],912)

    def test_protects_existing_and_retries_legacy(self):
        row=dict(valid=True,words=49,sku="S",ok=False,error="",duplicate=False)
        rows=auto_write_rows([row,dict(row,protected=True),dict(row,remote="draft"),dict(row,words=1001)])
        self.assertEqual(len(rows),1)
        self.assertTrue(rows[0]["retry_article"])

    def test_upper_limit(self):
        with self.assertRaises(ValueError):
            require_length({"content_html":"<h3>A</h3><h3>B</h3>"+"từ "*1201})

    def test_weight_disagreement(self):
        from auto_upload.content.fact_guard import Evidence
        evidence=Evidence("Yuzu 120g - Trọng lượng: 130g")
        self.assertTrue(evidence.issues("Yuzu 120g"))
        self.assertTrue(evidence.issues("Yuzu 130g"))
        self.assertFalse(evidence.issues("Yuzu"))

    def test_do_not_split_condition(self):
        phrase="Bạn có thể thử đặt chiếc túi trên bàn để xem chiều rộng, hãy so sánh với vật mẫu cần cất."
        self.assertIn(". Hãy",editor.shorten(phrase))
        self.assertEqual(editor.shorten("Nếu "+phrase),"Nếu "+phrase)

    def test_search_repair_only_changes_missing_fields_and_one_reference(self):
        from auto_upload.content.fact_guard import Evidence
        from auto_upload.content.editorial_standard import source_text
        body=self.body
        body.focus_keyword="Hộp đựng thực phẩm Sanada"
        body.meta_description="Thiếu meta."
        body.short_description="Thiếu mô tả."
        public={"Tên sản phẩm":body.focus_keyword,"Nguồn gốc":"Nhật Bản","Thương hiệu":None,
                "Mô tả gốc":"Dung tích 75ml x 3 ngăn. Kích thước 70x206x40mm. "
                             "Nhựa PP, khả năng chịu được nhiệt từ -20°C ~ 140°C. Sản xuất tại Nhật Bản.",
                "Thông số":{"Dung tích":["75ml x 3 ngăn"],"Kích thước":["70x206x40mm"],
                            "Chất liệu":["Nhựa PP, khả năng chịu được nhiệt từ -20°C ~ 140°C."]}}
        for index,section in enumerate(body.sections):
            prefix=body.focus_keyword if index<2 else "Sản phẩm này"
            section.paragraphs[0]=prefix+" có dung tích ghi rõ. "+section.paragraphs[0]+" Tham khảo thêm."*8
        old=body.model_dump()
        evidence=Evidence(source_text(public))
        editor.repair_search(body,public,evidence,(1000,1200))
        self.assertTrue(140<=len(body.meta_description)<=155)
        self.assertTrue(20<=len(body.short_description.split())<=49)
        revised=body.model_dump()
        self.assertEqual({k for k in old if old[k]!=revised[k]},
                         {"sections","meta_description","short_description"})
        self.assertEqual([i for i,s in enumerate(old["sections"]) if s!=revised["sections"][i]],[2])
        self.assertTrue(body.sections[2].paragraphs[0].endswith(old["sections"][2]["paragraphs"][0].split(". ",1)[1]))
        editor.repair_search(body,public,evidence,(1000,1200))
        self.assertEqual(body.model_dump(),revised)

    def test_queue_finishes_writing_before_supplementing_or_verifying(self):
        from types import SimpleNamespace
        from auto_upload.content.batch_rate import BatchRate
        log=ow.CallLog("",None)
        log.defer_edits=True
        rate=BatchRate()
        try:
            with patch.object(ow,"stream",return_value=self.body) as api:
                result=ow.fast_article(object(),rate,"test","key",[SimpleNamespace(parts=[])],
                                       "v",self.product,log,ow.RULES,0)
            self.assertEqual([call.args[5] for call in api.call_args_list],["fast"])
            self.assertIn("repair_body",result)
            self.assertIn("verify",editorial_issues(self.product,result))
        finally:
            rate.close(None)
