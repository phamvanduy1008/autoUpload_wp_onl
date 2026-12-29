import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock,patch
from types import SimpleNamespace
import httpx
from pydantic import BaseModel
from auto_upload import ai_routes as ai,channels,automation
from auto_upload.content.batch_rate import BatchRate
from auto_upload.content.optimized_writer import CallLog,stream
from PySide6.QtWidgets import QApplication,QLabel
from auto_upload.ui.channel_panel import ChannelPanel,ChannelDialog


class Answer(BaseModel):
    ok:bool


class Routes(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(setattr,channels,"active",channels.active)
        self.enterContext(patch("auto_upload.quota.HOME",Path(tmp.name)))
        self.mem={}
        self.vault=v=Mock()
        v.get_password.side_effect=lambda s,k:self.mem.get(k)
        v.set_password.side_effect=lambda s,k,t:self.mem.update({k:t})
        v.delete_password.side_effect=lambda s,k:self.mem.pop(k)
        self.enterContext(patch.object(automation,"vault",v))
        self.enterContext(patch.dict("os.environ",{"GEMINI_MODEL":"gemini-test","GEMINI_FALLBACK_MODELS":"","GEMINI_API_KEY":"","GROQ_API_KEY":"","OPENROUTER_API_KEY":""}))
        self.config=c=channels.Channels(Path(tmp.name))
        self.opts=ai.settings(c.default)|dict(provider="groq",cross=True)
        self.keys={"GROQ_API_KEY":"private-groq","OPENROUTER_API_KEY":"private-router"}
        self.save()

    def save(self):
        self.config.save_ai(self.opts,"gemini-test","",self.keys,self.vault,automation.SERVICE)

    def test_restore_and_isolation(self):
        c=channels.Channels(self.config.path.parent)
        self.assertNotIn("private-",c.path.read_text("utf8"))
        self.assertEqual(ai.saved_key("groq"),"private-groq")
        c.save("",dict(c.default,url="https://example.org",user="tester",mode="wp"),{"CATALOGUE_WP_PASSWORD":"wp"},self.vault,automation.SERVICE)
        self.assertFalse(ai.saved_key("groq"))
        self.save_named(c)
        c.use("")
        self.assertEqual(ai.saved_key("groq"),"private-groq")

    def save_named(self,c):
        c.save_ai(self.opts,"gemini-test","",{"GROQ_API_KEY":"other"},self.vault,automation.SERVICE)
        p=channels.active
        c.save(p["id"],dict(p,name="test2"),{},self.vault,automation.SERVICE)
        self.assertEqual(ai.saved_key("groq"),"other")
        self.assertEqual(ai.settings(channels.active)["provider"],"groq")

    def test_only_free(self):
        self.opts["free"]=True
        self.save()
        self.assertTrue(all(x.startswith("openrouter:") for x in ai.order(channels.active,set(ai.KEY))))
        with self.assertRaises(ValueError):ai.Writer("groq:"+ai.MODELS[0],"")
        with self.assertRaises(ValueError):automation.secret("gemini","GEMINI_API_KEY")
        with self.assertRaises(ValueError):ai.probe_ai("openrouter:"+ai.MODELS[0],"x",True)

    def test_gemma_selection_and_writer(self):
        provider=dict(self.opts,provider="gemini")
        self.config.save_ai(provider,"gemini-test","",{"GEMINI_API_KEY":"private-google"},self.vault,automation.SERVICE)
        panel=self.panel()
        self.assertGreaterEqual(panel.models["gemini"].findText(ai.GEMMA_4_31B),0)
        panel.choose_ai("gemini",ai.GEMMA_4_31B)
        routes=ai.order(channels.active,{"gemini"})
        self.assertEqual(routes[:2],[ai.GEMMA_4_31B,"gemini-test"])

        client=Mock()
        client.models.generate_content_stream.return_value=[SimpleNamespace(
            text='```json\n{"ok":true}\n```',model_version=ai.GEMMA_4_31B,usage_metadata=None)]
        rate=Mock()
        result=stream(client,routes[0],["test"],"Test",Answer,"fast",CallLog("",None),rate)
        self.assertTrue(result.ok)
        args=client.models.generate_content_stream.call_args.kwargs
        self.assertEqual(args["model"],ai.GEMMA_4_31B)
        config=args["config"]
        self.assertEqual(config.thinking_config.thinking_level,"MINIMAL")
        self.assertIsNone(config.response_json_schema)
        self.assertIn('"ok"',config.system_instruction)

    def test_studio_groq_free(self):
        p=self.panel()
        p.only.setChecked(True)
        p.free_source.setCurrentIndex(1)
        self.assertTrue(p.costCap.isHidden())
        self.assertFalse(p.cross.isEnabled())
        self.assertFalse(p.backup.isEnabled())
        p.save_ai()
        self.assertEqual(ai.free_provider(channels.active),"groq")
        self.assertEqual(ai.order(channels.active,set(ai.KEY)),["groq:"+m for m in ai.MODELS])
        with self.assertRaises(ValueError):ai.Writer("gemini-test","")
        with self.assertRaises(ValueError):automation.secret("gemini","GEMINI_API_KEY")
        p.choose_ai("openrouter","openrouter/free")
        self.assertEqual(ai.free_provider(channels.active),"groq")
        p.only.setChecked(False)
        self.assertFalse(p.costCap.isHidden())
        p.save_ai()
        self.assertFalse(ai.free_provider(channels.active))

    def test_worker_wait_preserves_budget_and_queue(self):
        from auto_upload.ui.desktop_worker import Jobs,StopWaiting
        from auto_upload import quota
        self.opts.update(groq_free=True)
        self.save()
        job=Jobs("Viết AI",[dict(sku="A",queue_id=1,use_fallback=False)],"local","","gemini-test")
        self.assertTrue(job.rows[0]["use_fallback"])
        job.store=Mock()
        job.rate=BatchRate()
        self.addCleanup(job.rate.close,None)
        queue=Mock()
        attempts=[]
        def request(model):
            attempts.append(model)
            if len(attempts)<4:raise ai.AIError(429,"quota",.06 if len(attempts)==2 else 3600)
            return "OK"
        def process(row):
            return job.rate.models.run(job.model,job.fallback,request,str_notify)[0]
        str_notify=Mock()
        job.process=process
        job.run_writing(queue)
        self.assertEqual(job.failures,0)
        self.assertEqual(job.done,1)
        self.assertEqual(attempts,["groq:"+m for m in (*ai.MODELS,ai.MODELS[1])])
        queue.transition.assert_called_with(1,"done","OK")
        job.stop.set()
        with self.assertRaises(StopWaiting):job.wait_quota("A",86400)
        response=httpx.Response(429,headers={"x-ratelimit-remaining-requests":"0","x-ratelimit-reset-requests":"2h"})
        _,delay=quota.observe(job.model,"fake",response,429)
        self.assertTrue(7200<=delay<=7201)

    def test_wait_and_resume_only_groq(self):
        from auto_upload.content.model_pool import ModelPool
        self.opts.update(groq_free=True,cross=True,backup=False)
        self.save()
        waits=[]
        def resume(pool,delay):
            waits.append(delay)
            pool.until["groq:"+ai.MODELS[1]]=0
        original=ModelPool.__init__
        def initialize(pool):
            original(pool)
            pool.on_quota=lambda delay:resume(pool,delay)
        with patch.object(ModelPool,"__init__",initialize):
            calls=self.call([429,429,429,200])
        self.assertEqual(len(waits),1)
        self.assertEqual([json.loads(r.content)["model"] for r in calls],[*ai.MODELS,ai.MODELS[1]])
        self.assertTrue(all(r.url.host=="api.groq.com" for r in calls))

    def call(self,codes):
        requests=[]
        def mock(req):
            requests.append(req)
            status=codes.pop(0)
            return httpx.Response(status,json={"choices":[{"message":{"content":json.dumps({"ok":True})}}],
                "usage":{"prompt_tokens":10,"completion_tokens":8,"completion_tokens_details":{"reasoning_tokens":3},"total_tokens":18}})
        routes=ai.order(channels.active,{"groq","openrouter"})
        fallback=",".join(routes[1:])
        client=ai.Writer(routes[0],fallback)
        rate=BatchRate()
        rate.wait=lambda:None
        self.addCleanup(rate.close,client)
        log=CallLog(fallback,None)
        real=httpx.AsyncClient
        self.requests=requests
        with patch.object(httpx,"AsyncClient",side_effect=lambda **kw:real(**(kw|dict(transport=httpx.MockTransport(mock))))):
            result=stream(client,routes[0],["test",SimpleNamespace(text=None)],"Test",Answer,"fast",log,rate)
        self.assertTrue(result.ok)
        self.assertEqual(log[-1]["usage"],dict(input=10,output=5,thinking=3,total=18))
        return requests

    def test_groq_falls_back_to_qwen_before_leaving_provider(self):
        requests=self.call([429,429,200])
        self.assertEqual([json.loads(r.content)["model"] for r in requests],list(ai.MODELS))
        self.assertTrue(all(r.url.host=="api.groq.com" for r in requests))

    def test_quota(self):
        requests=self.call([429,429,429,200])
        self.assertEqual([r.url.host for r in requests],["api.groq.com"]*3+["openrouter.ai"])
        self.assertEqual(requests[-1].headers["Authorization"],"Bearer private-router")
        self.assertEqual(json.loads(requests[-1].content)["provider"]["max_price"]["prompt"],0)

    def test_free_exhausted(self):
        self.opts["free"]=True
        self.save()
        with self.assertRaises(ai.AIError):self.call([429,429,429])
        self.assertEqual(len(self.requests),3)
        self.assertTrue(all(r.url.host=="openrouter.ai" for r in self.requests))

    def test_bad_key(self):
        with self.assertRaises(ai.AIError):self.call([401])
        self.assertEqual(len(self.requests),1)

    def panel(self):
        app=QApplication.instance() or QApplication([])
        self.app=app
        m=Mock(channels=self.config,site_label=QLabel())
        panel=ChannelPanel(m)
        self.addCleanup(panel.close)
        return panel

    def test_switch_ui(self):
        p=self.panel()
        p.group.button(1).click()
        self.assertEqual(p.pages.currentIndex(),1)
        p.only.setChecked(True)
        self.assertFalse(p.tests["groq"].isEnabled())
        self.assertTrue(p.manager.model.currentText().startswith("groq:"))
        p.save_ai()
        self.assertTrue(p.manager.model.currentText().endswith(":free"))
        self.assertFalse(p.manager.fallbacks.text().startswith("groq:"))
        p.backup.setChecked(False)
        p.save_ai()
        self.assertFalse(p.manager.fallbacks.text())

    def test_quick_switch_persists_and_keeps_draft_keys(self):
        panel=self.panel()
        panel.keys["gemini"].setText("unsaved-key")
        self.vault.set_password.reset_mock()
        panel.choose_ai("openrouter","openrouter/free")
        self.assertEqual(panel.manager.model.currentText(),"openrouter:openrouter/free")
        self.assertEqual(panel.keys["gemini"].text(),"unsaved-key")
        self.vault.set_password.assert_not_called()
        panel.choose_ai("groq",ai.MODELS[1])
        self.assertEqual(panel.manager.model.currentText(),"groq:"+ai.MODELS[1])
        self.assertEqual(ai.settings(channels.Channels(self.config.path.parent).items[""])["groq"],ai.MODELS[1])
        self.assertNotIn("unsaved-key",self.config.path.read_text("utf8"))

    def test_use_row_saves_selected_model_and_marks_it_active(self):
        panel=self.panel()
        panel.models["gemini"].setCurrentText(ai.GEMMA_4_31B)
        panel.use_ai["gemini"].click()
        self.assertTrue(panel.manager.model.currentText().startswith("groq:"))
        panel.keys["gemini"].setText("new-google-key")
        panel.use_ai["gemini"].click()
        self.assertEqual(panel.manager.model.currentText(),ai.GEMMA_4_31B)
        self.assertEqual(ai.saved_key("gemini"),"new-google-key")
        self.assertEqual(self.config.items[self.config.current]["model"],ai.GEMMA_4_31B)
        self.assertEqual(panel.use_ai["gemini"].text(),"Đang dùng")
        self.assertFalse(panel.use_ai["gemini"].isEnabled())
        panel.only.setChecked(True)
        self.assertFalse(panel.use_ai["groq"].isEnabled())
        panel.use_ai["openrouter"].click()
        self.assertTrue(panel.manager.model.currentText().startswith("openrouter:"))
        self.assertTrue(ai.settings(channels.active)["free"])

    def test_qwen_groq_selection_and_request(self):
        import asyncio
        route="groq:"+ai.QWEN_GROQ
        settings=dict(channels.active,ai=dict(self.opts,cross=False))
        self.assertEqual(ai.order(settings,{"groq"}),["groq:"+model for model in ai.MODELS])
        panel=self.panel()
        panel.choose_ai("groq",ai.QWEN_GROQ)
        self.assertEqual(panel.manager.model.currentText(),route)
        self.assertIn("Qwen 3.8 27B",panel.active_ai.text())
        self.assertIn(ai.QWEN_GROQ,panel.quota_cards)
        def respond(request):
            payload=json.loads(request.content)
            self.assertEqual(request.url.host,"api.groq.com")
            self.assertEqual(payload["model"],ai.QWEN_GROQ)
            self.assertEqual(payload["reasoning_effort"],"none")
            self.assertEqual(payload["response_format"],{"type":"json_object"})
            self.assertNotIn("provider",payload)
            return httpx.Response(200,json={"choices":[{"message":{"content":'{"ok":true}'}}]})
        result=asyncio.run(ai.complete(route,"test",["Write JSON"],"Reply with ok.",{},512,False,
                                       httpx.MockTransport(respond)))
        self.assertTrue(json.loads(result.text)["ok"])

    def test_quick_switch_respects_free_mode_and_saved_credentials(self):
        panel=self.panel()
        panel.choose_ai("gemini","gemini-test")
        self.assertTrue(panel.manager.model.currentText().startswith("groq:"))
        panel.only.setChecked(True)
        panel.save_ai()
        route=panel.manager.model.currentText()
        panel.choose_ai("groq",ai.MODELS[1])
        self.assertEqual(panel.manager.model.currentText(),route)
        panel.choose_ai("openrouter","openrouter/free")
        self.assertEqual(panel.manager.model.currentText(),"openrouter:openrouter/free")
        self.assertTrue(all(item.startswith("openrouter:") for item in panel.manager.fallbacks.text().split(",")))

    def test_unsaved_groq_test_while_saved_channel_is_free(self):
        p=self.panel()
        p.group.button(1).click()
        p.only.setChecked(True)
        p.save_ai()
        saved=self.config.path.read_bytes()
        route=p.manager.model.currentText()
        p.probe=lambda owner,label,action:action()
        with patch.object(ai,"probe_ai") as probe:
            p.only.setChecked(False)
            next(b for b in p.primary.buttons() if b.property("provider")=="groq").click()
            p.keys["groq"].setText("draft-key")
            p.tests["groq"].click()
            probe.assert_called_once_with("groq:"+ai.MODELS[0],"draft-key",False)
            p.only.setChecked(True)
            p.check_ai("groq")
            p.check_ai("gemini")
            self.assertEqual(probe.call_count,1)
        self.assertEqual(ai.saved_key("groq"),"private-groq")
        self.assertEqual(self.config.path.read_bytes(),saved)
        self.assertEqual(p.manager.model.currentText(),route)
        self.assertTrue(ai.settings(channels.active)["free"])

    def test_probes_before_save(self):
        p=self.panel()
        p.probe=lambda owner,label,action:action()
        p.keys["groq"].setText("temporary")
        with patch.object(ai,"probe_ai") as test:
            p.check_ai("groq")
            test.assert_called_once_with("groq:"+ai.MODELS[0],"temporary",False)
        self.assertEqual(ai.saved_key("groq"),"private-groq")
        w=ChannelDialog(p,True)
        w.mode.setCurrentIndex(1)
        for k,v in dict(user="me",url="https://test.example",CATALOGUE_WP_PASSWORD="test").items():
            w.fields[k].setText(v)
        with patch("auto_upload.publishing.wordpress_client.Publisher.request") as call:
            w.check()
            self.assertEqual([x.args[0] for x in call.call_args_list],["GET","GET"])
        self.assertFalse(self.config.current)
        w.close()

    def test_probe_thread(self):
        from PySide6.QtCore import QEventLoop,QTimer
        p=self.panel()
        loop=QEventLoop()
        p.probe(p,p.result,lambda:"OK")
        p.probe_job.finished.connect(loop.quit)
        QTimer.singleShot(1800,loop.quit)
        loop.exec()
        self.assertTrue(p.isEnabled())
        self.assertTrue(p.result.text().startswith("OK"))

    def test_trial_five_articles_read_only(self):
        from auto_upload.ui.ai_compare import Trial
        from auto_upload.content.optimized_writer import Complete
        from auto_upload.ui.article_preview import render_preview
        self.panel()
        job=Trial()
        job.model="groq:"+ai.MODELS[0]
        job.rows=[]
        root=self.config.path.parent
        focus="Túi đựng thực phẩm"
        content=Complete(title=focus,focus_keyword=focus,image_alt=focus,seo_title=focus,
            introduction=focus,short_description=focus,meta_description=focus,
            image_caption=focus,suggested_category="Gia dụng",review_reason="",
            keywords=[f"test{i}" for i in range(10)],
            sections=[dict(heading=f"{focus} mục {i}",
                           paragraphs=[focus+" "+" ".join(f"Ví dụ {i} phần thứ {j} riêng biệt." for j in range(22))])
                      for i in range(6)])
        for i in range(5):
            path=root/f"{i}.json"
            path.write_text(json.dumps({"Tên sản phẩm":focus,"Mã sản phẩm":str(i),"Ảnh":"test.png"}))
            automation.sidecar(path).write_bytes(b"unchanged")
            job.rows.append({"path":path})
        snapshot=lambda:{f.name:f.read_bytes() for f in root.iterdir() if f.is_file()}
        before=snapshot()
        results=[]
        job.result.connect(lambda i,data,text:results.append((i,data,text)))
        def respond(req):
            system=json.loads(req.content)["messages"][0]["content"]
            schema=json.loads(system.split("matching this schema:")[-1])
            data={"Review":{"rejected":[]},"Patches":{"edits":[]}}.get(schema["title"],content.model_dump())
            return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(data)}}],
                                      "usage":{"prompt_tokens":123,"completion_tokens":2000,"total_tokens":2123}})
        real=httpx.AsyncClient
        with patch.object(BatchRate,"wait"),patch.object(httpx,"AsyncClient",side_effect=lambda **kw:real(transport=httpx.MockTransport(respond))):
            job.run()
        self.assertEqual([i for i,d,t in results if d],list(range(5)),[t for i,d,t in results])
        for i,d,t in results:
            if d:
                self.assertFalse([c["error"] for c in d["calls"] if "error" in c])
                render_preview(job.rows[i]["path"],d,qt=True)
        self.assertEqual(snapshot(),before)

    def test_remaining_and_reset(self):
        from auto_upload import quota
        h={"x-ratelimit-remaining-requests":"81","x-ratelimit-limit-requests":"100",
           "x-ratelimit-remaining-tokens":"121","x-ratelimit-limit-tokens":"8000",
           "x-ratelimit-reset-requests":"2m59.56s","x-ratelimit-reset-tokens":"7.66s"}
        info=quota.snapshot(h,1000)
        self.assertEqual(info["reset_requests"],1180)
        self.assertEqual(info["reset_tokens"],1008)
        self.assertIn("121 / 8,000",quota.summary(info,1000))
        self.assertIn("Đã qua",quota.summary(info,1009))
        self.assertEqual(quota.duration("1h2m3.2s"),3724)
        self.assertEqual(quota.duration("broken"),0)
        self.assertEqual(quota.seconds({"x-ratelimit-reset":"1700000040000"},1700000000),40)
        self.assertEqual(quota.seconds({"retry-after":"garbage"},1700000000),0)

    def test_quota_cache_isolated(self):
        from auto_upload import quota
        route="groq:"+ai.MODELS[0]
        response=httpx.Response(200,headers={"x-ratelimit-remaining-requests":"77",
             "x-ratelimit-limit-requests":"100","Authorization":"private-key"})
        quota.observe(route,"private-groq",response,200)
        self.assertEqual(quota.read(route,"private-groq")["remaining_requests"],77)
        self.assertEqual(quota.read(route,"other"),{})
        self.assertEqual(quota.read("groq:"+ai.MODELS[1],"private-groq"),{})
        self.assertNotIn("private",quota.location(route,"private-groq").read_text())
        p=self.panel()
        p.group.button(1).click()
        self.assertIn("77 / 100",p.quota_cards[ai.MODELS[0]].text())
        p.keys["groq"].setText("not-yet-saved")
        self.assertNotIn("77 / 100",p.quota_cards[ai.MODELS[0]].text())

    def test_router_429_does_not_expose_key(self):
        import asyncio
        def denied(req):
            return httpx.Response(429,json={"error":{"message":"temporarily rate-limited upstream secret-value",
                                  "metadata":{"headers":{"Retry-After":"26"}}}})
        with self.assertRaises(ai.AIError) as ctx:
            asyncio.run(ai.complete("openrouter:"+ai.FREE_MODELS[0],"secret-value",["hello"],"test",{},512,True,httpx.MockTransport(denied)))
        self.assertNotIn("secret-value",str(ctx.exception))
        self.assertIn("giới hạn model",str(ctx.exception))
        self.assertEqual(ctx.exception.retry_seconds,26)
        self.assertIn("giờ VN",str(ctx.exception))

    def test_router_daily_and_unknown(self):
        from auto_upload import quota
        r=httpx.Response(429)
        msg,wait=quota.observe("openrouter:openrouter/free","x",r,429,{"message":"free-models-per-day"})
        self.assertIn("giới hạn ngày",msg)
        self.assertEqual(wait,0)
        msg,wait=quota.observe("openrouter:openrouter/free","x",r,429)
        self.assertIn("Chưa rõ",msg)
        self.assertIn("Chưa có giờ",msg)
