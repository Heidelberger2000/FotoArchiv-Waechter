"""Regression tests for the V3.1 review findings; only isolated temporary photos."""
import tempfile
import time
import unittest
import shutil
import json
import stat
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient
from app import create_app
import accounts
import update_manager
from core import connect, init_db, meta, set_meta
from quarantine_service import dispatch

H={"X-Foto-Action":"1"}
PASSWORD="locally-tested-long-password"

class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.root=self.base/"Photos";self.root.mkdir()
        self.data=self.base/"data";self.data.mkdir()
        self.q=self.base/"Quarantine";self.q.mkdir()
        self.clients=[]
    def tearDown(self):
        for c in self.clients:c.close()
        self.temp.cleanup()
    def client(self,production=False):
        c=TestClient(create_app(self.root,self.data,None if production else PASSWORD,self.q,True))
        self.clients.append(c)
        return c
    def login(self,c,username,password):
        return c.post("/api/login",headers=H,json={"username":username,"password":password})
    def scan(self,c):
        self.assertEqual(c.post("/api/scan",json={"threshold":6},headers=H).status_code,200)
        for _ in range(500):
            s=c.get("/api/status").json()
            if not s["running"]:break
            time.sleep(.02)
        self.assertTrue(s["ready"],s)
        return c.get("/api/groups?kind=exact").json()["groups"][0]

    def test_stale_move_and_comparison_rejected(self):
        c=self.client(); self.assertEqual(self.login(c,"foto",PASSWORD).status_code,200)
        def pair(color):
            Image.new("RGB",(120,100),color).save(self.root/"a.jpg")
            shutil.copy2(self.root/"a.jpg",self.root/"b.jpg")
        pair("red"); old=self.scan(c)
        m=next(m for m in old["members"] if not m["keeper"])
        payload={"group_id":old["id"],"file_id":m["id"],"generation":old["generation"],"confirm":True}
        pair("blue"); new=self.scan(c)
        self.assertEqual(old["id"],new["id"])
        self.assertNotEqual(old["generation"],new["generation"])
        self.assertEqual(c.post("/api/quarantine",headers=H,json=payload).status_code,409)
        self.assertEqual(c.get(f'/api/groups/{old["id"]}/compare/{m["id"]}?generation={old["generation"]}').status_code,409)
        self.assertEqual(c.get(f'/api/groups/{old["id"]}?generation={old["generation"]}').status_code,409)
        self.assertEqual(c.get(f'/api/preview/{m["id"]}?generation={old["generation"]}').status_code,409)
        self.assertEqual(c.get(f'/api/preview/{m["id"]}?generation={new["generation"]}').status_code,200)
        self.assertTrue((self.root/m["path"]).is_file())
        self.assertEqual(c.post("/api/quarantine",headers=H,json={k:v for k,v in payload.items() if k!="generation"}).status_code,409)
        actual=next(m for m in new["members"] if not m["keeper"])
        result=c.post("/api/quarantine",headers=H,json={"group_id":new["id"],"file_id":actual["id"],"generation":new["generation"],"confirm":True})
        self.assertEqual(result.status_code,200,result.text)
        self.assertFalse((self.root/actual["path"]).exists())
        self.assertNotEqual(c.get("/api/status").json()["generation"],new["generation"])
    def test_random_initial_password_and_cleanup(self):
        c=self.client(production=True)
        path=self.data/accounts.BOOTSTRAP_FILE
        secret=path.read_text().strip()
        self.assertGreaterEqual(len(secret),24)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        self.assertEqual(self.login(c,"admin","admin").status_code,401)
        self.assertTrue(self.login(c,"admin",secret).json()["must_change"])
        self.assertEqual(c.get("/api/status").status_code,403)
        self.assertEqual(c.post("/api/password",headers=H,json={"current":secret,"new":PASSWORD}).status_code,200)
        self.assertFalse(path.exists())
        self.assertEqual(c.get("/api/status").json()["mode"],"readonly")
        self.assertEqual(self.login(c,"admin",secret).status_code,401)
    def test_legacy_default_rotated_and_old_results_invalidated(self):
        db=self.data/"index.sqlite3";init_db(db)
        accounts.init_accounts(db,"admin","admin",True)
        with connect(db) as c:
            set_meta(c,"ready","1");set_meta(c,"mode","quarantine")
        client=self.client(production=True)
        secret=(self.data/accounts.BOOTSTRAP_FILE).read_text().strip()
        self.assertEqual(self.login(client,"admin","admin").status_code,401)
        self.assertTrue(self.login(client,"admin",secret).json()["must_change"])
        with connect(db) as c:
            self.assertEqual(meta(c,"ready"),"0");self.assertEqual(meta(c,"mode"),"readonly")
    def test_root_and_subfolder_conflict(self):
        c=self.client();self.login(c,"foto",PASSWORD)
        (self.root/"Urlaub").mkdir()
        res=c.post("/api/admin/targets",headers=H,json={"paths":["","Urlaub"]})
        self.assertEqual(res.status_code,400,res.text)
        self.assertEqual(c.post("/api/admin/targets",headers=H,json={"paths":[".","Urlaub"]}).status_code,400)
        res=c.post("/api/admin/targets",headers=H,json={"paths":["Urlaub"]})
        self.assertEqual(res.json()["targets"],["Urlaub"])
        self.assertEqual(c.get("/api/status").json()["scan_targets"],["Urlaub"])
    def test_corrupted_and_old_pointer_fallback(self):
        for pointer in ("{",json.dumps({"active":"0.9","previous":"0.8"}), "[]"):
            (self.data/"active-release-neu-v1.json").write_text(pointer)
            self.assertEqual(update_manager.select(self.data)[1],"1.0")
            self.assertEqual(update_manager.pointer(self.data)["active"],"1.0")
        self.assertEqual(len(list(self.data.glob("active-release-neu-v1.archived-*.json"))),3)
    def test_login_limit_is_per_account(self):
        c=self.client();self.login(c,"foto",PASSWORD)
        self.assertEqual(c.post("/api/admin/users",headers=H,json={"username":"other","password":"other-test-password","role":"viewer"}).status_code,200)
        for _ in range(8):
            self.assertEqual(self.login(c,"nonexistent","bad").status_code,401)
        self.assertEqual(self.login(c,"nonexistent","bad").status_code,429)
        self.assertEqual(self.login(c,"other","other-test-password").status_code,200)
        self.assertEqual(self.login(c,"nonexistent","bad").status_code,429)
    def test_minimal_health_and_worker(self):
        c=self.client();self.assertEqual(c.get("/healthz").json(),{"ok":True})
        self.assertEqual(c.get("/api/status").status_code,401)
        self.assertEqual(dispatch(self.data/"index.sqlite3",self.root,self.q,{"action":"ping"}),{"ok":True})
        from quarantine_service import SOCKET_NAME
        self.assertEqual(SOCKET_NAME,"quarantine-neu-v10.sock")
        self.root.rename(self.base/"Photos-away")
        self.assertEqual(c.get("/healthz").status_code,503)

if __name__=="__main__":unittest.main()
