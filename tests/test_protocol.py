"""Regression tests for the container protocol. No real photos or credentials."""
import io
import logging
import tempfile
import time
import shutil
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient
from app import create_app
from entrypoint import configure_logging
from core import connect

H={"X-Foto-Action":"1"}
PASSWORD="Unique-test-secret-2026"
MARKER="private-file-name-2026"

class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.photos=self.base/("photos-"+MARKER); self.photos.mkdir()
        self.data=self.base/"data";self.data.mkdir()
        self.q=self.base/"quarantine";self.q.mkdir()
        Image.new("RGB",(150,120),"green").save(self.photos/(MARKER+".jpg"))
        shutil.copy2(self.photos/(MARKER+".jpg"),self.photos/"copy.jpg")
        self.clients=[]
    def tearDown(self):
        for c in self.clients:c.close()
        self.temp.cleanup()
    def client(self):
        c=TestClient(create_app(self.photos,self.data,PASSWORD,self.q,True))
        self.clients.append(c)
        return c
    def login(self,c,password=PASSWORD):
        return c.post("/api/login",headers=H,json={"username":"foto","password":password})
    def scan(self,c):
        self.assertEqual(c.post("/api/scan",headers=H,json={"threshold":6}).status_code,200)
        for _ in range(500):
            s=c.get("/api/status").json()
            if not s["running"]: break
            time.sleep(.02)
        self.assertFalse(s["running"],s)
        return s

    def test_logging_to_stdout_with_level_timestamp(self):
        logger=logging.getLogger("fotoarchiv")
        original=(list(logger.handlers),logger.level,logger.propagate)
        # Isolate all handler changes from the rest of the test suite.
        logger.handlers=[]
        try:
            sink=io.StringIO()
            with redirect_stdout(sink):
                with patch.dict("os.environ",{"FOTO_LOG_LEVEL":"INFO"}):
                    configure_logging()
                logging.getLogger("fotoarchiv.web").info("Protokoll-Test")
            line=sink.getvalue().strip()
            self.assertRegex(line,r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z INFO \[fotoarchiv.web\] Protokoll-Test$")
        finally:
            for handler in list(logger.handlers):logger.removeHandler(handler);handler.close()
            logger.handlers=original[0];logger.setLevel(original[1]);logger.propagate=original[2]

    def test_real_scan_login_quarantine_logs_without_private_data(self):
        with self.assertLogs("fotoarchiv",level="INFO") as records:
            c=self.client()
            self.assertEqual(self.login(c,"incorrect-password-private").status_code,401)
            self.assertEqual(self.login(c).status_code,200)
            self.assertTrue(self.scan(c)["ready"])
            g=c.get("/api/groups?kind=exact").json()["groups"][0]
            m=next(x for x in g["members"] if not x["keeper"])
            stale=c.post("/api/quarantine",headers=H,json={"group_id":g["id"],"file_id":m["id"],"generation":"old","confirm":True})
            self.assertEqual(stale.status_code,409)
            moved=c.post("/api/quarantine",headers=H,json={"group_id":g["id"],"file_id":m["id"],"generation":g["generation"],"confirm":True})
            self.assertEqual(moved.status_code,200,moved.text)
            self.assertEqual(c.post("/api/restore/"+moved.json()["id"],headers=H,json={"confirm":True}).status_code,200)
            self.assertEqual(c.post("/api/logout",headers=H).status_code,200)
        log="\n".join(records.output)
        for value in ("Anwendung bereit","Anmeldung abgelehnt","Anmeldung erfolgreich","Scan gestartet",
                      "Dateien erfassen","Scan abgeschlossen","Quarantäneverschiebung abgelehnt",
                      "Quarantäneverschiebung erfolgreich","Wiederherstellung erfolgreich","Abmeldung erfolgreich"):
            self.assertIn(value,log)
        for secret in (PASSWORD,"incorrect-password-private",MARKER,str(self.base),g["generation"]):
            self.assertNotIn(secret,log)

    def test_progress_throttled_and_health_polling_silent(self):
        c=self.client();self.login(c)
        def fake_scan(root,db,threshold,progress,cancelled,selected):
            for i in range(1001):
                progress("Dateien erfassen",i,1000)
        with patch("app.scan",side_effect=fake_scan),self.assertLogs("fotoarchiv.web",level="INFO") as records:
            self.scan(c)
            for _ in range(10):
                self.assertEqual(c.get("/healthz").status_code,200)
                c.get("/api/status")
        lines=[x for x in records.output if "Scan: Dateien erfassen" in x]
        self.assertEqual(len(lines),2,lines)
        self.assertFalse(any("Healthcheck" in x for x in records.output))

    def test_rate_limit_warning_is_throttled(self):
        c=self.client()
        with self.assertLogs("fotoarchiv.web",level="WARNING") as records:
            for _ in range(8):
                self.assertEqual(self.login(c,"incorrect-password-private").status_code,401)
            for _ in range(5):
                self.assertEqual(self.login(c,"incorrect-password-private").status_code,429)
        self.assertEqual(sum("vorübergehend begrenzt" in line for line in records.output),1)

    def test_scan_error_type_only(self):
        c=self.client();self.login(c)
        with patch("app.scan",side_effect=OSError("private-error-"+MARKER)),self.assertLogs("fotoarchiv.web",level="INFO") as records:
            self.assertFalse(self.scan(c)["ready"])
        log="\n".join(records.output)
        self.assertIn("Scan fehlgeschlagen; Fehlerklasse=OSError",log)
        self.assertNotIn(MARKER,log)

if __name__=="__main__":unittest.main()
