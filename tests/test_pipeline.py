import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock,patch

from auto_upload import automation as core, catalogue_jobs as jobs
from tests.test_automation import example,full_example


class Pipeline(unittest.TestCase):
    def test_unfinished_edit_kept_as_alternative(self):
        from auto_upload.product_review import versions
        with TemporaryDirectory() as tmp, patch.object(core,"HOME",Path(tmp)):
            path=Path(tmp)/"1.json"
            path.write_text("{}")
            draft=dict(content=example(),model="fake",calls=[],attempts=[],key="test",repair_body={})
            core.keep_preview(path,{},draft,core.pending_file(path))
            row=dict(path=path,source=core.digest({}),repair_hash=core.digest(draft),spent=2)
            candidate=dict(draft,content=dict(draft["content"],title="Bản sửa thử nghiệm"))
            with patch("auto_upload.content.optimized_writer.fast_article",return_value=candidate):
                rate=Mock()
                rate.spent.return_value=3
                jobs.repair_saved(row,Mock(),None,rate,"fake","",None)
            self.assertEqual(core.read(core.sidecar(path))["content"]["title"],draft["content"]["title"])
            self.assertTrue(any(v["content"]["title"]=="Bản sửa thử nghiệm" and v["content"]["requires_review"]
                                for _,v in versions(path,{})))

    def test_preview_kept_on_failure(self):
        with TemporaryDirectory() as tmp, patch.object(core,"HOME",Path(tmp)):
            path=Path(tmp)/"1.json"
            path.write_text("{}")
            draft=dict(content=example(),model="fake",calls=[],attempts=[],key="test",repair_body={})
            core.keep_preview(path,{},draft,core.pending_file(path))
            row=dict(path=path,source=core.digest({}),repair_hash=core.digest(draft),spent=2)
            with patch("auto_upload.content.optimized_writer.fast_article",side_effect=TimeoutError):
                rate=Mock()
                rate.spent.return_value=3
                msg=jobs.repair_saved(row,Mock(),None,rate,"fake","",None)
            self.assertTrue(msg.startswith("Cần kiểm tra"))
            self.assertTrue(core.sidecar(path).exists())
            self.assertFalse((path.parent/"1_preview.html").exists())
            from auto_upload.ui.article_preview import export
            self.assertTrue(export(path).exists())
            with self.assertRaises(ValueError):
                jobs.Registry.approve(Mock(),path,core.read(core.sidecar(path)))

    def test_quality_retry_protects_published(self):
        from auto_upload.job_queue import auto_write_rows
        row=dict(sku="1",duplicate=False,ok=False,valid=True,words=1020,error="",needs_repair=True)
        selected=auto_write_rows([row,dict(row,remote="publish"),dict(row,ok=True)])
        self.assertEqual(len(selected),1)
        self.assertTrue(selected[0]["retry_article"])

    def test_block_before_web(self):
        shop=Mock()
        with patch.object(jobs,"article_for",return_value={"editorial_blocks":["SEO"]}):
            with self.assertRaises(ValueError):
                jobs.Shop.draft(shop,Path("item.json"),{"Mã sản phẩm":"abc"})
        shop.pub.request.assert_not_called()

    def test_shared_tags(self):
        from auto_upload.content.enrichment import TagLibrary
        lib=TagLibrary([dict(tags=["hop nhua","ly nhua"]),dict(tags=["Hộp nhựa","ly nhua"])])
        self.assertEqual(lib.suggest({"Tên sản phẩm":"Hộp nhựa có nắp"}),["Hộp nhựa"])

    def test_only_confirmed_links(self):
        from auto_upload.content.enrichment import related,verified_links,related_html
        product={"Tên sản phẩm":"Hộp đựng thực phẩm A","Mã sản phẩm":"A"}
        site="https://shop.test"
        row=("B",2,"publish","Hộp đựng thực phẩm B",site+"/b")
        rows=[row,("A",*row[1:]),("C",3,"draft",*row[3:]),(*row[:-1],"https://spam.test/b")]
        self.assertEqual(related_html(related(product,site,rows)).count("href="),1)
        store=Mock(site=site)
        store.product_links.return_value=rows
        pub=Mock()
        pub.request.return_value=[]
        self.assertEqual(verified_links(product,store,pub),[])
        self.assertEqual(pub.request.call_args.args[0],"GET")

    def test_terms(self):
        from auto_upload.content.enrichment import vocabulary
        p={"Tên sản phẩm":"Hộp đựng thực phẩm Sanada","Nguồn gốc SP":"Nhật Bản"}
        c=dict(focus_keyword=p["Tên sản phẩm"],keywords=["Hộp đựng thực phẩm","Hộp thủy tinh"])
        terms=vocabulary(p,c)
        self.assertEqual(terms["brand"],"")
        self.assertEqual(terms["related"],["Hộp đựng thực phẩm"])
        self.assertTrue(terms["synonyms"])
        p["Thông tin từ mô tả"]={"Thương hiệu":["Sanada"]}
        self.assertEqual(vocabulary(p,c)["brand"],"Sanada")

    def test_schema_uses_retail_and_explicit_gtin_only(self):
        from auto_upload.content.enrichment import schema_inputs
        p={"Mã sản phẩm":"4006381333931","Đơn giá sỉ":20}
        schema,size,code=schema_inputs(p,example(),Path("missing.png"))
        self.assertFalse(size or code)
        self.assertNotIn("offers",schema)
        schema,_,code=schema_inputs(dict(p,EAN=p["Mã sản phẩm"]),example(),Path("missing.png"),42000)
        self.assertEqual(schema["gtin13"],code)
        self.assertEqual(schema["offers"]["price"],42000)

    def test_dashboard_separates_calls_from_products(self):
        from auto_upload.ui.quality import snapshot
        result=dict(snapshot([dict(valid=True,score="15/19",calls=[dict(error="503")],
                                   usage=dict(total=1212)),dict(valid=False,error="Timeout")]))
        self.assertEqual(list(result.values()),[1,1,0,1,1,1212])

    def test_full_length_failed_seo_repaired_without_rewriting(self):
        import sqlite3
        from auto_upload.content.batch_rate import BatchRate
        from auto_upload.content import fast_editor
        from auto_upload.job_queue import WritingQueue
        from auto_upload.ui.desktop_worker import Jobs
        from tests import test_fast_editor
        from copy import deepcopy
        source=test_fast_editor.FastEditorTests()
        source.setUp()
        good,_=source.run_editor(source.extra,fast_editor.Review(rejected=["1"]),
                                 fast_editor.Review(rejected=[]),client=object())
        draft=deepcopy(good)
        focus=draft["content"]["focus_keyword"]
        draft["content"]["content_html"]=draft["content"]["content_html"].replace(
                "<p>"+focus+" phần","<p>Đây là một ví dụ.")
        draft["repair_body"]=source.body.model_dump()
        self.assertIn("Phân bố từ khóa trong phần chính",core.editorial_issues(source.product,draft))
        with TemporaryDirectory() as tmp, patch.object(core,"HOME",Path(tmp)), patch.object(jobs,"HOME",Path(tmp)):
            path=Path(tmp)/"1.json"
            path.write_text(json.dumps(source.product),"utf8")
            db=sqlite3.connect(":memory:")
            queue=WritingQueue(db)
            rows=queue.enqueue("site","Viết AI",[dict(path=path,sku="ABC",valid=False,source=core.digest(source.product))])
            worker=Jobs("Viết AI",rows,"site","user","fake")
            worker.store=Mock()
            worker.client=Mock()
            worker.rate=BatchRate()
            try:
                with patch.object(jobs,"optimized",return_value=draft) as generate, \
                     patch.object(jobs,"prepare",return_value=("key",[],None)), \
                     patch("auto_upload.content.optimized_writer.fast_article",return_value=good) as repair:
                    worker.run_writing(queue)
                # New jobs do not enqueue a second model pass on a failed check.
                self.assertEqual(db.execute("select state from writing_queue").fetchone()[0],"needs_review")
                generate.assert_called_once()
                self.assertTrue(generate.call_args.args[8]["first_pass"])
                self.assertEqual(generate.call_args.args[8]["repairs"],0)
                repair.assert_not_called()
                saved=core.read(core.sidecar(path))
                self.assertNotIn("repair_body",saved)
                # Older queued drafts must remain resumable without a new article call.
                saved["repair_body"]=source.body.model_dump()
                core.write_record(core.sidecar(path),saved)
                worker.rows=[queue.defer(rows[0],saved,0)]
                with patch("auto_upload.content.optimized_writer.fast_article",return_value=good) as repair:
                    worker.run_writing(queue)
                self.assertEqual(db.execute("select state from writing_queue").fetchone()[0],"done")
                repair.assert_called_once()
                self.assertTrue(repair.call_args.kwargs["saved"])
                self.assertFalse(core.read(core.sidecar(path)).get("editorial_blocks"))
                self.assertTrue(list((path.parent/"1_versions").glob("*.json")))
            finally:
                worker.rate.close(None)
                db.close()
