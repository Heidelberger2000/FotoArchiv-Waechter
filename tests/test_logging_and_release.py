"""Tests for the independent, private application protocol and new release line."""
import io
import logging
import os
from pathlib import Path
import tempfile
import time
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import create_app
import accounts
from core import connect,init_db,meta,set_meta
import protocol
import update_manager

H={"X-Foto-Action":"1"}
PASSWORD="Unique-protocol-password-2026"

class NewProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.data=self.base/"data";self.data.mkdir()
        self.photos=self.base/"photos";self.photos.mkdir()
        self.logger=logging.getLogger("fotoarchiv")
        self.original=(list(self.logger.handlers),self.logger.level,self.logger.propagate)
        self.logger.handlers=[]
        self.stdout=io.StringIO()
        with redirect_stdout(self.stdout):
            protocol.configure_console()
        self.assertTrue(protocol.enable_file_logging(self.data,"web"))
    def tearDown(self):
        for h in list(self.logger.handlers):
            self.logger.removeHandler(h);h.close()
        self.logger.handlers=self.original[0];self.logger.setLevel(self.original[1]);self.logger.propagate=self.original[2]
        self.temp.cleanup()
    def test_api_security_download_and_both_streams(self):
        with TestClient(create_app(self.photos,self.data,PASSWORD,allow_moves=False)) as c:
            url="/api/admin/protocol"
            self.assertEqual(c.get(url).status_code,401)
            self.assertEqual(c.get(url+"/download").status_code,401)
            self.assertEqual(c.post("/api/login",headers=H,json={"username":"foto","password":PASSWORD}).status_code,200)
            self.assertEqual(c.post(url+"/test").status_code,403)
            err=io.StringIO()
            with redirect_stderr(err):
                r=c.post(url+"/test",headers=H,json={})
            self.assertEqual(r.status_code,200,r.text)
            ref=r.json()["reference"]
            self.assertIn(ref,self.stdout.getvalue())
            self.assertIn(ref,err.getvalue())
            view=c.get(url).json()
            self.assertTrue(view["available"])
            self.assertNotIn("text",view)
            self.assertTrue(any(ref in line for line in view["lines"]))
            content=c.get(url+"/download")
            self.assertEqual(content.status_code,200)
            self.assertIn("attachment; filename=web.log",content.headers["Content-Disposition"])
            self.assertIn(ref,content.text)
            self.assertNotIn(PASSWORD,content.text)
            self.assertEqual(c.get(url+"?service=../index.sqlite3").status_code,400)
            self.assertEqual(c.get(url+"?lines=1001").status_code,422)
            self.assertFalse(c.get(url+"?service=quarantine").json()["available"])
            self.assertEqual(c.get(url+"/download?service=quarantine").status_code,404)
            self.assertEqual(c.post("/api/admin/users",headers=H,json={"username":"viewer","password":PASSWORD,"role":"viewer"}).status_code,200)
            c.post("/api/logout",headers=H)
            c.post("/api/login",headers=H,json={"username":"viewer","password":PASSWORD})
            self.assertEqual(c.get(url).status_code,403)
            self.assertEqual(c.post("/api/password",headers=H,json={"current":PASSWORD,"new":PASSWORD+"new"}).status_code,200)
            self.assertEqual(c.get(url).status_code,403)
            self.assertEqual(c.get(url+"/download").status_code,403)
            self.assertEqual(c.post(url+"/test",headers=H,json={}).status_code,403)

    def test_private_modes_and_symlink_rejection(self):
        directory=self.data/"protokoll";log=directory/"web.log"
        self.assertEqual(directory.stat().st_mode&0o777,0o700)
        self.assertEqual(log.stat().st_mode&0o777,0o600)
        target=self.base/"secret";target.write_text("not a log")
        (directory/"quarantaene.log").symlink_to(target)
        self.assertFalse(protocol.enable_file_logging(self.data,"quarantine"))
        with self.assertRaises(RuntimeError):protocol.read_log(self.data,"quarantine")
        self.assertEqual(target.read_text(),"not a log")
        with self.assertRaises(ValueError):protocol.read_log(self.data,"../secret")

    def test_rotation_and_bounded_tail(self):
        for h in self.logger.handlers[:]:
            if isinstance(h,protocol.PrivateRotatingFileHandler):
                self.logger.removeHandler(h);h.close()
        with patch.object(protocol,"MAX_FILE_BYTES",512),patch.object(protocol,"BACKUP_COUNT",2):
            self.assertTrue(protocol.enable_file_logging(self.data,"web"))
            for i in range(50):self.logger.info("Meldung %02d %s",i,"x"*20)
            files=list((self.data/"protokoll").glob("web.log*"))
            self.assertEqual(len(files),3)
            self.assertTrue(all(f.stat().st_size<=512 and f.stat().st_mode&0o777==0o600 for f in files))
            self.assertIn("Meldung 49",protocol.read_log(self.data,"web",download=True)["text"])
        result=protocol.read_log(self.data,"web",tail_lines=1)
        self.assertEqual(len(result["lines"]),1)
        self.assertIn("Meldung 49",result["lines"][0])

    def test_heartbeat_without_polling(self):
        with patch("app.HEARTBEAT_INTERVAL",.02):
            with TestClient(create_app(self.photos,self.data,PASSWORD,allow_moves=False)):
                time.sleep(.12)
        self.assertIn("Lebenszeichen: Webdienst aktiv",self.stdout.getvalue())
        self.assertIn("Lebenszeichen: Webdienst aktiv",protocol.read_log(self.data,"web")["text"])

    def test_migration_new_pointer_and_safe_mode(self):
        db=self.data/"index.sqlite3"
        init_db(db)
        accounts.init_accounts(db,"admin",PASSWORD,False)
        with connect(db) as c:
            set_meta(c,"base_3_1_activated","1")
            set_meta(c,"mode","quarantine")
            set_meta(c,"ready","1")
        old=self.data/"active-release-single-v11.json"
        old.write_text('{"active":"3.1.1","previous":"3.1"}')
        self.assertEqual(update_manager.select(self.data)[1],"2.1")
        self.assertIn("3.1.1",old.read_text())
        old_v10=self.data/"active-release-neu-v1.json"
        old_v10.write_text('{"active":"1.0.1","previous":"1.0"}')
        self.assertEqual(update_manager.select(self.data)[1],"2.1")
        self.assertIn("1.0.1",old_v10.read_text())
        with TestClient(create_app(self.photos,self.data)) as c:
            self.assertEqual(c.post("/api/login",headers=H,json={"username":"admin","password":PASSWORD}).status_code,200)
            self.assertFalse(c.get("/api/status").json()["ready"])
            self.assertFalse(c.get("/api/status").json()["allow_moves"])
        with connect(db) as c:
            self.assertEqual(meta(c,"mode"),"readonly")
            self.assertEqual(meta(c,"single_1_1_initialized"),"1")
