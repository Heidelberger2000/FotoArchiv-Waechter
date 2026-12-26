"""Release-specific checks, including deterministic model setup without external calls."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from PIL import Image
from app import create_app, APP_VERSION
import setup_quality_model as setup

class ReleaseTests(unittest.TestCase):
    def test_fresh_install_version_and_readonly(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"Photos";root.mkdir()
            data=Path(d)/"data";data.mkdir()
            Image.new("RGB",(200,180),"blue").save(root/"original.jpg")
            self.assertFalse((data/"index.sqlite3").exists())
            with TestClient(create_app(root,data,"release-test-password",allow_moves=False)) as c:
                self.assertEqual(APP_VERSION,"2.0")
                self.assertEqual(c.get("/",follow_redirects=False).status_code,303)
                self.assertIn("Version 2.0",c.get("/login").text)
                headers={"X-Foto-Action":"1"}
                self.assertEqual(c.post("/api/login",json={"username":"foto","password":"release-test-password"},headers=headers).status_code,200)
                s=c.get("/api/status").json()
                self.assertEqual(s["version"],"2.0")
                self.assertFalse(s["allow_moves"])
                self.assertFalse(s["ready"])
                self.assertTrue(s["root_ok"])
                self.assertIn("Version 2.0",c.get("/").text)
                self.assertEqual(c.post("/api/quarantine",json={"group_id":1,"file_id":1,"confirm":True},headers=headers).status_code,403)
                self.assertTrue((root/"original.jpg").exists())
                self.assertTrue((data/"index.sqlite3").exists())

    def test_preloaded_pair_no_download(self):
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/"models";dest.mkdir()
            for n in setup.NAMES:(dest/n).write_bytes(b"%YAML:1.0\nmock")
            with patch.object(setup,"DEST",dest),patch.object(setup,"fetch_pair") as fetch:
                setup.install()
                fetch.assert_not_called()
            self.assertTrue(all((dest/n).exists() for n in setup.NAMES))

    def test_release_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/"models"
            data={n:b"%YAML:1.0\nmock" for n in setup.NAMES}
            with patch.object(setup,"DEST",dest),patch.object(setup,"fetch_pair",side_effect=[RuntimeError("remote problem"),data]) as fetch:
                setup.install()
                self.assertEqual(fetch.call_count,2)
            for n in setup.NAMES:self.assertEqual((dest/n).read_bytes(),data[n])

    def test_invalid_partial_and_format(self):
        self.assertRaises(RuntimeError,setup.validate,b"<html>not a model</html>")
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/"models";dest.mkdir()
            (dest/setup.NAMES[0]).write_bytes(b"%YAML:1.0\nmock")
            with patch.object(setup,"DEST",dest),patch.object(setup,"fetch_pair") as fetch:
                with self.assertRaises(RuntimeError):setup.install()
                fetch.assert_not_called()

if __name__=="__main__":unittest.main()
