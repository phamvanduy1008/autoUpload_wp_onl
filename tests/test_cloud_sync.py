import json
import unittest

import httpx

from auto_upload.cloud_sync import RPC, check_config, digest, exchange


class CloudTests(unittest.TestCase):
    def test_transport(self):
        def server(request):
            self.assertEqual(request.url.path, "/rest/v1/rpc/catalogue_sync")
            self.assertEqual(request.headers["apikey"], "sb_publishable_demo")
            self.assertNotIn("authorization", request.headers)
            self.assertEqual(json.loads(request.content)["p_key"], "c"*64)
            return httpx.Response(200,json={"ok":True})
        with httpx.Client(transport=httpx.MockTransport(server)) as client:
            rpc = RPC(client,"https://demo.supabase.co","sb_publishable_demo","c"*64,"d"*64)
            self.assertEqual(rpc("ping"),{"ok":True})

    def test_credentials(self):
        for host, key in (("http://demo.supabase.co","sb_publishable_demo"),
                          ("https://demo.supabase.co","sb_secret_example"),
                          ("https://demo.supabase.co.example.org","sb_publishable_demo")):
            with self.assertRaises(ValueError):
                check_config(host,key,"a"*64,"demo")

    def test_two_clients(self):
        rows = {}
        def rpc(op, batch=None):
            if op == "list":
                return {k:v[0] for k,v in rows.items()}
            if op == "get":
                return {k:rows[k] for k in batch}
            self.assertLessEqual(len(batch),20)
            result = {}
            for item in batch:
                sku = item["sku"]
                rev = rows.get(sku,(0,None))[0]
                self.assertEqual(rev,item["base"])
                rows[sku] = (rev+1,item["payload"])
                result[sku] = rev+1
            return result
        a = {str(i):dict(name=str(i), title="A") for i in range(44)}
        b = dict.fromkeys(a)
        def drop(op,batch=None):
            response = rpc(op,batch)
            if op=="put":
                raise TimeoutError
            return response
        with self.assertRaises(TimeoutError):
            exchange(drop,a,{}, {})
        self.assertEqual(len(rows),20)
        base, _, _, sent, _ = exchange(rpc,a,{}, {})
        self.assertEqual(sent,24)
        pulls = exchange(rpc,b,{}, {})[1]
        self.assertEqual({k:v[1] for k,v in pulls.items()},a)
        self.assertEqual(exchange(rpc,a,base,{})[3],0)
        b = a.copy()
        a["1"] = dict(name="1",title="A2")
        b["1"] = dict(name="1",title="B2")
        self.assertEqual(exchange(rpc,a,base,{})[3],1)
        self.assertIn("1",exchange(rpc,b,base,{})[2])
        choice = {"1":(2,digest(b["1"]),"local")}
        self.assertEqual(exchange(rpc,b,base,choice)[3],1)
        self.assertEqual(rows["1"],(3,b["1"]))
        self.assertIn("1",exchange(rpc,a,base,choice)[2])

    def test_stale_write(self):
        def rpc(op, batch=None):
            return {"x":1 if op=="list" else 0}
        result = exchange(rpc,{"x":{"name":"demo"}},{"x":[1,"old"]},{})
        self.assertEqual(result[3],0)
        self.assertIn("x",result[2])
        self.assertFalse(result[0])

