from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest
from auto_upload.automation import digest, write_record, sidecar
from auto_upload.retention import sweep


class RetentionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.output = self.home/"output"
        self.src = self.output/"0001.json"
        write_record(self.src,{"name":"example"})
        self.data = dict(key="a"*64,source=digest({"name":"example"}),content=dict(content_html="body"))
        write_record(sidecar(self.src),self.data)
        self.cache = self.home/"cache"/("a"*64+".json")
        write_record(self.cache,dict(key=self.data["key"],content=self.data["content"]))
        self.html = self.src.with_name("0001_preview.html")
        self.html.write_text('<!doctype html><html lang="vi"><title>Catalogue Studio · Xem trước SEO</title>',"utf8")
        self.now = self.html.stat().st_mtime + 8*86400

    def sweep(self,days=7,remove=True):
        return sweep(self.home,self.output,days,remove=remove,now=self.now)

    def test_dry_run_and_expiry(self):
        self.assertEqual(self.sweep(0)[0],0)
        self.assertEqual(self.sweep(14)[0],0)
        self.assertEqual(self.sweep(remove=False)[0],2)
        history=self.output/"0001_versions"/"old.json"
        write_record(history,self.data)
        self.assertEqual(self.sweep()[0],2)
        self.assertTrue(all(p.exists() for p in (history,self.src,sidecar(self.src))))
        self.assertEqual(self.sweep()[0],0)

    def test_manual_and_non_duplicate(self):
        self.html.write_text("user data")
        write_record(self.cache,dict(self.data,content={"content_html":"not saved"}))
        self.assertEqual(self.sweep()[0],0)

    def test_missing_or_changed_article(self):
        write_record(self.src,{"name":"changed"})
        self.assertEqual(self.sweep()[0],0)
        sidecar(self.src).unlink()
        self.assertEqual(self.sweep()[0],0)

    def test_previous_brand(self):
        self.html.write_text(self.html.read_text("utf8").replace("Catalogue Studio","89 Khâm Thiên"),"utf8")
        self.assertEqual(self.sweep()[0],2)

    def test_busy_and_recent(self):
        os.utime(self.html,(self.now,self.now))
        self.assertEqual(self.sweep()[0],1)
        self.assertTrue(self.html.exists())

