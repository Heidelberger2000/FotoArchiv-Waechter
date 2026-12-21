import io
import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from app import create_app
from core import scan, connect, fingerprint, analyze, MAX_PHOTO_PIXELS
import update_manager
from quarantine_service import dispatch

H={"X-Foto-Action":"1"}
PASSWORD="A-new-admin-password-2026"
class V3(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name);self.root=self.base/"Photos";self.root.mkdir()
        self.data=self.base/"data";self.data.mkdir()
        self.q=self.base/"Quarantine"
        self.c=TestClient(create_app(self.root,self.data))
        self.bootstrap=(self.data/"initial-admin-password.txt").read_text().strip()
    def tearDown(self):
        self.c.close();self.temp.cleanup()
    def login(self,c,name="admin",password=None):
        if password is None: password=self.bootstrap
        return c.post("/api/login",headers=H,json={"username":name,"password":password})
    def post(self,path,payload,c=None):
        return (c or self.c).post(path,headers=H,json=payload)
    def setup_admin(self):
        self.assertTrue(self.login(self.c).json()["must_change"])
        self.assertEqual(self.c.get("/api/status").status_code,403)
        self.assertEqual(self.c.get("/",follow_redirects=False).headers["location"],"/account")
        self.assertEqual(self.c.get("/account").status_code,200)
        self.assertEqual(self.post("/api/password",{"current":self.bootstrap,"new":"admin"}).status_code,400)
        self.assertEqual(self.post("/api/password",{"current":self.bootstrap,"new":PASSWORD}).status_code,200)
        self.assertEqual(self.c.get("/api/status").status_code,200)
    def test_bootstrap_persistence(self):
        self.setup_admin()
        other=TestClient(create_app(self.root,self.data))
        self.assertEqual(self.login(other).status_code,401)
        self.assertEqual(self.login(other,password=PASSWORD).status_code,200)
        self.assertFalse(other.get("/api/me").json()["must_change"])
        self.assertEqual(other.get("/api/status").json()["mode"],"readonly")
        self.assertNotIn(PASSWORD,(self.data/"index.sqlite3").read_bytes().decode("latin1"))
    def test_roles_reset_and_deactivate(self):
        self.setup_admin()
        temp="new-user-2026-123"
        self.assertEqual(self.post("/api/admin/users",{"username":"guest","password":temp,"role":"viewer"}).status_code,200)
        guest=TestClient(create_app(self.root,self.data))
        self.assertTrue(self.login(guest,"guest",temp).json()["must_change"])
        self.assertEqual(guest.get("/api/status").status_code,403)
        self.assertEqual(self.post("/api/password",{"current":temp,"new":"guest-private-password"},guest).status_code,200)
        self.assertEqual(guest.get("/api/status").status_code,200)
        self.assertEqual(self.post("/api/scan",{"threshold":6},guest).status_code,403)
        self.assertEqual(guest.get("/api/admin/users").status_code,403)
        self.assertEqual(self.post("/api/admin/mode",{"mode":"quarantine","confirm":True,"password":PASSWORD},guest).status_code,403)
        users=self.c.get("/api/admin/users").json()["users"]
        ident=next(u["id"] for u in users if u["username"]=="guest")
        self.assertEqual(self.post(f"/api/admin/users/{ident}",{"role":"operator","active":True,"reset_password":temp}).status_code,200)
        # Sessions invalidated after role change/password reset.
        self.assertEqual(guest.get("/api/status").status_code,401)
        self.assertTrue(self.login(guest,"guest",temp).json()["must_change"])
        self.assertEqual(self.post(f"/api/admin/users/{ident}",{"role":"viewer","active":False}).status_code,200)
        self.assertEqual(guest.get("/api/me").status_code,401)
        self.assertEqual(self.login(guest,"guest",temp).status_code,401)
        own=self.c.get("/api/me").json()["id"]
        self.assertEqual(self.post(f"/api/admin/users/{own}",{"role":"viewer","active":False}).status_code,400)
    def test_targets_and_worker_mode(self):
        self.setup_admin()
        (self.root/"A").mkdir();(self.root/"B").mkdir();(self.root/"A"/"Nested").mkdir()
        (self.root/"escape").symlink_to(self.base,target_is_directory=True)
        for folder in ("A","B"):
            Image.new("RGB",(150,120),"green").save(self.root/folder/"image.jpg")
        (self.root/"A"/"copy.jpg").write_bytes((self.root/"A"/"image.jpg").read_bytes())
        fs=self.c.get("/api/admin/folders").json()["folders"];self.assertEqual({f["name"] for f in fs},{"A","B"})
        for bad in ("..","/etc","escape","A/../B"):
            self.assertEqual(self.post("/api/admin/targets",{"paths":[bad]}).status_code,400)
        self.assertEqual(self.post("/api/admin/targets",{"paths":["A","A/Nested"]}).json()["targets"],["A"])
        self.assertEqual(self.post("/api/scan",{"threshold":6}).status_code,200)
        for i in range(500):
            st=self.c.get("/api/status").json()
            if not st["running"]: break
            time.sleep(.02)
        self.assertTrue(st["ready"],st)
        self.assertEqual(self.c.get("/api/summary").json()["files"],2)
        # The sandbox denies Unix socket creation. Exercise the real worker dispatch
        # and mutations via an in-process transport adapter instead.
        transport=patch("quarantine_service.call",side_effect=lambda data,action,**kw:dispatch(data/"index.sqlite3",self.root,self.q,{"action":action,**kw}))
        transport.start();self.addCleanup(transport.stop)
        self.assertEqual(self.post("/api/admin/mode",{"mode":"quarantine","password":PASSWORD,"confirm":True}).status_code,400)
        self.assertEqual(self.post("/api/admin/mode",{"mode":"quarantine","password":"wrong","confirm":True,"backup_confirmed":True}).status_code,403)
        self.assertEqual(self.post("/api/admin/mode",{"mode":"quarantine","password":PASSWORD,"confirm":False}).status_code,400)
        self.assertEqual(self.post("/api/admin/mode",{"mode":"quarantine","password":PASSWORD,"confirm":True,"backup_confirmed":True}).status_code,200)
        self.assertTrue(self.q.is_dir())
        self.assertTrue(self.c.get("/api/status").json()["allow_moves"])
        groups=self.c.get("/api/groups?kind=exact").json()
        group=groups["groups"][0]
        member=next(m for m in group["members"] if not m["keeper"])
        moved=self.post("/api/quarantine",{"group_id":group["id"],"file_id":member["id"],"generation":group["generation"],"confirm":True})
        self.assertEqual(moved.status_code,200,moved.text)
        self.assertFalse((self.root/member["path"]).exists())
        self.assertEqual(self.post("/api/admin/mode",{"mode":"readonly","password":"wrong","confirm":True}).status_code,403)
        self.assertEqual(self.post("/api/admin/mode",{"mode":"readonly","password":PASSWORD,"confirm":True}).status_code,200)
        self.assertEqual(self.post("/api/restore/"+moved.json()["id"],{"confirm":True}).status_code,403)
        self.assertEqual(self.post("/api/admin/mode",{"mode":"quarantine","password":PASSWORD,"confirm":True,"backup_confirmed":True}).status_code,200)
        self.assertEqual(self.post("/api/restore/"+moved.json()["id"],{"confirm":True}).status_code,200)
        self.assertTrue((self.root/member["path"]).exists())
        self.assertEqual(self.post("/api/admin/targets",{"paths":["B"]}).status_code,200)
        self.assertFalse(self.c.get("/api/status").json()["ready"])
        self.assertEqual(self.c.get("/api/admin/settings").json()["targets"],["B"])
    def test_108_megapixels(self):
        self.assertEqual(MAX_PHOTO_PIXELS,150_000_000)
        p=self.root/"108mp.jpg"
        # Create actual high-resolution JPEG, then analyze and ensure no decompression warning.
        im=Image.new("L",(12000,9000),128);im.save(p,quality=70);im.close()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            a=analyze(p,fingerprint(p.stat()))
        self.assertEqual(a[2:4],(12000,9000))
        self.assertFalse(any(isinstance(w.message,Image.DecompressionBombWarning) for w in caught))
        # A header advertising a larger raster still triggers the retained protection.
        raw=p.read_bytes()
        # JPEG SOF0 holds two-byte height/width.
        offset=raw.index(b"\xff\xc0")
        large=bytearray(raw);large[offset+5:offset+9]=(13000).to_bytes(2,"big")+(13000).to_bytes(2,"big")
        huge=self.root/"oversize.jpg";huge.write_bytes(large)
        with warnings.catch_warnings():
            warnings.simplefilter("error",Image.DecompressionBombWarning)
            with self.assertRaises((Image.DecompressionBombWarning,Image.DecompressionBombError,ValueError)):
                analyze(huge,fingerprint(huge.stat()))
    def test_update_signature_and_rollback(self):
        self.setup_admin()
        key=Ed25519PrivateKey.generate()
        pub=self.base/"public.pem";pub.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
        files={f:(Path(__file__).resolve().parents[1]/f).read_bytes() for f in update_manager.FILES}
        def bundle(version,tampered=False,extra=False):
            manifest=json.dumps({"version":version,"abi":update_manager.ABI,"files":{f:hashlib.sha256(b).hexdigest() for f,b in files.items()}},sort_keys=True).encode()
            out=io.BytesIO()
            with zipfile.ZipFile(out,"w") as z:
                z.writestr("manifest.json",manifest);z.writestr("manifest.sig",key.sign(manifest))
                for f,b in files.items(): z.writestr(f,b+b"a" if tampered and f=="app.py" else b)
                if extra:z.writestr("../escape",b"bad")
            return out.getvalue()
        with self.assertRaises(ValueError):update_manager.install(self.data,bundle("1.0.1",tampered=True),pub)
        with self.assertRaises(ValueError):update_manager.install(self.data,bundle("1.0.1",extra=True),pub)
        self.assertEqual(update_manager.pointer(self.data)["active"],"1.0")
        self.assertEqual(update_manager.install(self.data,bundle("1.0.1"),pub),"1.0.1")
        installed=update_manager.verified_release(self.data,"1.0.1",pub)
        self.assertEqual(installed.name,"1.0.1")
        # A local executable module outside the signed manifest must never be accepted.
        extra=installed/"core.py";extra.write_text("# unsigned test-only module")
        with self.assertRaises(ValueError):update_manager.verified_release(self.data,"1.0.1",pub)
        extra.unlink()
        self.assertEqual(update_manager.verified_release(self.data,"1.0.1",pub).name,"1.0.1")
        with self.assertRaises(ValueError):update_manager.install(self.data,bundle("1.0.1"),pub)
        self.assertEqual(update_manager.rollback(self.data,pub),"1.0")
        self.assertFalse((self.base/"escape").exists())

if __name__=="__main__":unittest.main()
