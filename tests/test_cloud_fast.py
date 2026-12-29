import unittest
from unittest.mock import patch,Mock
from pathlib import Path
from tempfile import TemporaryDirectory
from auto_upload import cloud_sync as cs

class FastSync(unittest.TestCase):
    def test_wait_releases_claim_and_rechecks_before_writing(self):
        from auto_upload.content.batch_rate import SkipArticle
        from auto_upload.content.model_pool import ModelPool
        with TemporaryDirectory() as d:
            path=Path(d)/"p.json"
            cs.write_record(path,{"Tên sản phẩm":"test"})
            config=(("url","key","secret","project"),Path(d)/"state")
            pool=ModelPool()
            events=[]
            pool.on_quota=lambda seconds:events.append("wait")
            def rpc(op,claim):
                events.append(op)
                return {"ok":events.count("claim")==1}
            def run():
                pool.on_quota(3)
                events.append("write")
            with patch.object(cs,"RPC",return_value=rpc),self.assertRaises(SkipArticle):
                cs.guarded_write(config,Mock(),dict(sku="A",path=path),run,Mock(),pool)
            self.assertEqual(events[:4],["claim","release","wait","claim"])
            self.assertNotIn("write",events)

    def test_claim_and_publish(self):
        with TemporaryDirectory() as d:
            state=Path(d)/"state.json"
            path=Path(d)/"product.json"
            cs.write_record(path,{"Tên sản phẩm":"test"})
            config=(("url","key","secret","project"),state,"v1")
            calls=[]
            def rpc(op,data=None):
                calls.append(op)
                if op=="projects": return {"project":{"version":"v1"}}
                if op=="put":
                    self.assertTrue(data[0]["owner"])
                    return {"sku":1}
                return {"ok":True}
            with patch.object(cs,"RPC",return_value=Mock(side_effect=rpc,project="project")),patch.object(cs,"web_states",return_value={}),patch.object(cs,"snapshot",return_value=({"sku":{"name":"test"}},[])):
                cs.guarded_write(config,Mock(),dict(sku="sku",path=path),lambda:calls.append("write"),str)
                self.assertEqual(calls,["projects","claim","write","put","release"])
                self.assertEqual(cs.read(state)["sku"][0],1)

    def test_cache_only(self):
        import os,hashlib,time
        from auto_upload.retention import sweep
        with TemporaryDirectory() as temp:
            home=Path(temp)
            folder=home/"cloud"/"cache"
            folder.mkdir(parents=True)
            (home/"output").mkdir()
            data=b"download"
            cached=folder/(hashlib.sha256(data).hexdigest()+".asset")
            for file in (cached,home/"output"/"original.png",folder/("0"*64+".asset")):
                file.write_bytes(data)
                os.utime(file,(1,1))
            self.assertEqual(sweep(home,home/"output",7,remove=True)[0],1)
            self.assertFalse(cached.exists())
            self.assertTrue((home/"output"/"original.png").exists())

    def test_drop_after_write(self):
        import httpx
        with TemporaryDirectory() as d:
            path=Path(d)/"product.json"
            state=Path(d)/"state.json"
            cs.write_record(path,{"Tên sản phẩm":"test"})
            notes=[]
            def rpc(op,data=None):
                if op=="put": raise httpx.ReadTimeout("offline")
                return {"ok":True}
            with patch.object(cs,"RPC",return_value=rpc),patch.object(cs,"web_states",return_value={}),patch.object(cs,"snapshot",return_value=({"sku":{"name":"test"}},[])):
                cs.guarded_write((("url","key","secret","project"),state),Mock(),dict(sku="sku",path=path),lambda:cs.write_record(cs.sidecar(path),{"draft":True}),notes.append)
            self.assertTrue(cs.read(cs.sidecar(path))["draft"])
            self.assertFalse(state.exists())
            self.assertIn("chờ đồng bộ",notes[0])
