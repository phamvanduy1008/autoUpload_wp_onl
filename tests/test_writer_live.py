import asyncio,json,sqlite3,unittest
from unittest.mock import Mock
from pathlib import Path
from auto_upload.content.batch_rate import BatchRate,SkipArticle
from auto_upload.writing_live import prose,record,history
from auto_upload.ai_routes import read_events
from auto_upload.ui.desktop_worker import Jobs
from auto_upload.job_queue import WritingQueue

class LiveTests(unittest.TestCase):
    def test_duplicate_and_summary(self):
        from auto_upload.catalogue_review import ArticleReview
        from auto_upload.ui.quality import model_summary
        index=ArticleReview()
        body="<p>"+"same "*35+"</p>"
        index.add("a",dict(content_html=body))
        index.add("b",dict(content_html=body))
        index.add("c",dict(content_html="<table>"+body+"</table>"))
        self.assertEqual(set(index.matches),{"a","b"})
        r=dict(valid=True,score="15/19",seconds=12,model="A",usage={"total":500})
        self.assertEqual(list(model_summary([r,dict(r,score="12/19")]))[0][2:4],("13.5","1/2"))
    def test_caps(self):
        from types import SimpleNamespace as Obj
        rate=BatchRate()
        self.addCleanup(rate.close,None)
        config=Obj(system_instruction="",response_json_schema={},max_output_tokens=5000)
        rate.token_cap=1000
        rate.cost_cap=.004
        with self.assertRaises(ValueError):rate.allowance("m",[],config)
        rate.prices={"m":(1,2)}
        rate.allowance("m",[],config)
        self.assertLess(config.max_output_tokens,1000)
        rate.account("m",[Obj(usage_metadata=Obj(total_token_count=950,prompt_token_count=500))])
        self.assertAlmostEqual(rate.cost,.0014)
        with self.assertRaises(ValueError):rate.allowance("m",[],config)

    def test_priority(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        q=WritingQueue(db)
        rows=q.enqueue("local","Viết AI",[dict(path=Path(i),sku=i,source="s",valid=False) for i in "abc"])
        worker=Jobs("Viết AI",rows,"local","","test")
        worker.rate=BatchRate()
        self.addCleanup(worker.rate.close,None)
        worker.store=Mock()
        order=[]
        def process(row):
            order.append(row["sku"])
            worker.priority={"c":0,"b":1}
            return "OK"
        worker.process=process
        worker.run_writing(q)
        self.assertEqual(order,["a","c","b"])
    def test_live(self):
        parts=[]
        class Stream:
            async def aiter_lines(self):
                for text in ['{"title":"Sanada",','"sections":[{"heading":"Size"}]}']:
                    yield 'data: '+json.dumps(dict(choices=[dict(delta=dict(content=text))]))
                yield 'data: {"choices":[{"finish_reason":"stop"}],"x_groq":{"usage":{"total_tokens":40}}}'
                yield 'data: [DONE]'
        output=asyncio.run(read_events(Stream(),parts.append))
        self.assertEqual(output["usage"]["total_tokens"],40)
        self.assertEqual(prose(parts[0]),"Sanada")
        self.assertIn("Size",prose("".join(parts)))

    def test_cancel(self):
        rate=BatchRate()
        self.addCleanup(rate.close,None)
        client=Mock()
        async def wait(**kw):await asyncio.sleep(10)
        client.aio.models.generate_content=wait
        rate.loop.call_later(.02,lambda:setattr(rate,"cancelled",lambda:True))
        with self.assertRaises(SkipArticle):rate.request(client,"m",[],None,"fast",False)

    def test_continue(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        q=WritingQueue(db)
        rows=q.enqueue("local","Viết AI",[dict(path=Path(i),sku=i,source="s",valid=False) for i in "ab"])
        worker=Jobs("Viết AI",rows,"local","","test")
        worker.rate=BatchRate()
        self.addCleanup(worker.rate.close,None)
        worker.store=Mock()
        worker.process=Mock(return_value="OK")
        worker.skipped.add("a")
        worker.run_writing(q)
        worker.process.assert_called_once_with(rows[1])
        self.assertEqual(db.execute("select state from writing_queue order by id").fetchall(),[("cancelled",),("done",)])
        record(db,"site","path","AI","log")
        self.assertFalse(history(db,"other","path"))
        self.assertEqual(history(db,"site","path")[0][2],"log")
