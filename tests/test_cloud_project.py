import tempfile
import unittest
from pathlib import Path

import httpx
from PIL import Image

from auto_upload.cloud_project import (asset, check, collect, download, hydrate, upload,
                                       verify_image, write_record)
from auto_upload.cloud_sync import RPC


class Service(RPC):
    def __init__(self):
        self.objects = {}
        self.data = {}
        self.client = httpx.Client(transport=httpx.MockTransport(self.route))
        super().__init__(self.client,"https://example.org","test","a"*64,"1"*64)

    def route(self,request):
        key = request.url.path.split("/")[-1]
        if request.method=="PUT":
            self.objects[key] = request.content
        return httpx.Response(200,content=self.objects[key])

    def __call__(self,op,data=None):
        if op=="assets":
            return {k:True for k in data if k in self.objects}
        if op=="projects":
            return {self.project:self.data}
        if op=="upload":
            self.data=data
            return {"ok":True}
        if op=="download":
            return self.data
        raise AssertionError(op)


class ProjectsTest(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.rpc=Service()
        self.addCleanup(self.rpc.client.close)
        self.index=self.root/"metadata.json"
        self.out=self.root/"B"
        self.args=("test","https://example.org")
        Image.new("RGB",(20,30),"red").save(self.root/"p.png")
        write_record(self.index,[dict(id=i,json_path=f"{i}.json",path="private.png") for i in (1,2)])
        for i in (1,2):
            write_record(self.root/f"{i}.json",{"Tên sản phẩm":"A","Mã sản phẩm":"123",
                "Ảnh":"p.png","Đơn giá sỉ":"hidden","Ảnh toàn dòng":"private.png"})

    def send(self):
        return upload(self.rpc,self.index,*self.args,"",lambda _:None)

    def receive(self,fetch=asset):
        return download(self.rpc,self.out,*self.args,lambda _:None,fetch=fetch)

    def test_duplicate_sku_and_dedup(self):
        version,n,images=self.send()
        self.assertEqual((n,images),(2,1))
        self.assertEqual(self.send()[2],0)
        self.assertNotIn("hidden",str(self.rpc.data))
        self.assertNotIn("private.png",str(self.rpc.data))
        self.receive()
        self.assertEqual(check(collect(self.out/"metadata.json")[0]),version)
        with self.assertRaises(ValueError):
            self.receive()

    def test_extend(self):
        from auto_upload.cloud_project import extend_catalogue
        base=self.send()[0]
        self.receive(None)
        index=self.out/"metadata.json"
        rows=self.rpc.data["rows"]
        rows.append(dict(rows[0],id="e"*64))
        self.rpc.data["version"]=check(rows)
        version=extend_catalogue(self.rpc,index,*self.args,base)
        self.assertEqual(check(collect(index)[0]),version)
        rows.pop()
        self.rpc.data["version"]=check(rows)
        with self.assertRaises(ValueError):
            extend_catalogue(self.rpc,index,*self.args,version)
        self.assertEqual(check(collect(index)[0]),version)

    def test_lazy(self):
        self.send()
        self.receive(None)
        index=self.out/"metadata.json"
        cache=self.root/"cache"
        self.assertEqual(hydrate(self.rpc,index,cache,str,self.out/"products/00001_img.png"),1)
        self.rpc.objects.clear()
        self.assertEqual(hydrate(self.rpc,index,cache,str),1)
        self.assertEqual(hydrate(self.rpc,index,cache,str),0)

    def test_bad_image_and_manifest(self):
        self.send()
        with self.assertRaises(ValueError):
            self.receive(lambda *_:b"broken")
        self.assertFalse(self.out.exists())
        self.rpc.data["rows"][0]["image"]="../file"
        with self.assertRaises(ValueError):
            self.receive()
        self.assertFalse(self.out.exists())

    def test_conflict(self):
        self.send()
        self.rpc.data["version"]="3"*64
        with self.assertRaises(ValueError):
            self.send()

    def test_row_photo_refused(self):
        write_record(self.index,[dict(id=1,json_path="1.json",path="p.png")])
        with self.assertRaises(ValueError):
            self.send()
