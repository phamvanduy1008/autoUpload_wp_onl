import unittest,sqlite3,tempfile
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from auto_upload.safety import checkpoint,space


class Safety(unittest.TestCase):
    def test_worker_backup(self):
        from PySide6.QtWidgets import QApplication,QWidget
        from auto_upload.ui.transfer_dialog import protect_batch
        app=QApplication.instance() or QApplication([])
        manager=QWidget()
        manager.index=None
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            (home/"1_ai.json").write_text("{}")
            self.assertTrue(protect_batch(manager,home,[dict(path=home/"1.json")],False))
            self.assertEqual(len(list((home/"backups").glob("*.zip"))),1)
        manager.close()

    def test_missing_photo(self):
        from auto_upload.safety import verify
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            index=root/"metadata.json"
            index.write_text('[{"json_status":"done","json_path":"1.json"}]')
            (root/"1.json").write_text("{}")
            n,issues=verify(index)
            self.assertEqual((n,len(issues)),(1,1))

    def test_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            db=sqlite3.connect(home/"desktop.sqlite")
            db.execute("create table demo(value)")
            db.close()
            (home/".env").write_text("PRIVATE")
            (home/"1_ai.json").write_text("{}")
            path=checkpoint(home,[dict(path=home/"1.json")])
            with ZipFile(path) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(len(z.namelist()),2)
                self.assertNotIn(".env",z.namelist())
                self.assertIn("desktop.sqlite",z.namelist())
            with patch("auto_upload.safety.shutil.disk_usage") as usage:
                usage.return_value.free=2
                with self.assertRaises(OSError):space(home)
