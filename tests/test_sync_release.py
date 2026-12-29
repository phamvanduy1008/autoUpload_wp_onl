import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from auto_upload import cloud_sync as sync
from auto_upload.catalogue_jobs import Registry


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Registry("https://example.com", self.root/"db")
        self.addCleanup(self.store.close)
        self.p = self.root/"item.json"
        sync.write_record(self.p, {"Mã sản phẩm":"A","Tên sản phẩm":"Demo"})
        self.article = dict(name="Demo", approved=True, standard=False,
                            model="test", web=None, content={"title":"New"})
        self.file = sync.sidecar(self.p)
        sync.write_record(self.file,{"content":{"title":"Old"}})

    def test_draft_mismatch(self):
        from auto_upload.catalogue_jobs import verify_draft
        row=dict(id=1,sku="A",status="draft",name="Title",images=[{"id":1}],description="original")
        for field,value in dict(id=2,sku="B",status="publish",name="Changed",images=[],description="x").items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_draft(row,dict(row,**{field:value}),{"title":"Title"},100)

    def test_daily_retention(self):
        from auto_upload.safety import daily_target,prune_daily
        from zipfile import ZipFile
        from datetime import date
        for day in range(1,10):
            file=daily_target(self.root,self.p,"site",date(2026,1,day))
            with ZipFile(file,"w") as z:z.writestr("data","ok")
        manual=file.parent/"manual.zip"
        manual.touch()
        prune_daily(file)
        self.assertTrue(manual.exists())
        self.assertEqual(len(list(file.parent.glob("project-*.zip"))),7)

    def test_partial_scoped(self):
        from auto_upload.writing_live import partial
        db=self.store.db
        partial(db,"site",self.p,"source","draft")
        self.assertEqual(partial(db,"site",self.p,"source"),"draft")
        self.assertFalse(partial(db,"site",self.p,"changed"))
        self.assertFalse(partial(db,"other",self.p,"source"))
        partial(db,"site",self.p,"source","")
        self.assertFalse(partial(db,"site",self.p,"source"))

    def test_busy_machine_spends_no_ai_tokens(self):
        from unittest.mock import Mock
        run=Mock()
        with patch.object(sync,"RPC") as rpc:
            rpc.return_value.return_value={"ok":False}
            with self.assertRaisesRegex(ValueError,"Máy khác"):
                sync.guarded_write(((),self.root/"state"),self.store,dict(sku="A",path=self.p),run,Mock())
        run.assert_not_called()

    def test_release_on_interruption(self):
        from unittest.mock import Mock
        with patch.object(sync,"RPC") as rpc:
            rpc.return_value.return_value={"ok":True}
            with self.assertRaises(TimeoutError):
                sync.guarded_write(((),self.root/"state"),self.store,dict(sku="A",path=self.p),
                                   Mock(side_effect=TimeoutError),Mock())
            self.assertEqual([call.args[0] for call in rpc.return_value.call_args_list],["claim","release"])

    def test_renamed_sku(self):
        rpc = lambda op: {"A":1}
        res=sync.exchange(rpc,{"A":self.article},{"A":[1,"old","Other"]},{})
        self.assertIn("A",res[2])

    @patch.object(sync,"validate",side_effect=sync.json.loads)
    def test_no_partial_save(self,_):
        before=self.file.read_bytes()
        with patch.object(self.store,"check_approval",side_effect=ValueError), patch.object(sync,"save") as save:
            with self.assertRaises(ValueError):
                sync.receive(self.store,self.p,"A","Demo",self.article)
            save.assert_not_called()
        def broken(*args):
            self.file.write_text("partial")
            raise OSError
        with patch.object(sync,"save",side_effect=broken):
            with self.assertRaises(OSError):
                sync.receive(self.store,self.p,"A","Demo",dict(self.article,approved=False))
        self.assertEqual(before,self.file.read_bytes())

    def test_no_web_echo(self):
        local=dict(self.article,web=[2,"publish","",""])
        old={}
        with patch.object(sync,"snapshot",return_value=({"A":local},[])), patch.object(sync,"receive"), patch("auto_upload.safety.checkpoint"):
            sync.finish(self.store,{"A":(self.p,"Demo")},{"A":local},({},{"A":(1,self.article)},{},0,0),self.root/"state",old)
        self.assertEqual(sync.exchange(lambda op:{"A":1},{"A":local},old,{})[3],0)
