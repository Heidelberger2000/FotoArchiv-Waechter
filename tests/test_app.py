import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
from fastapi.testclient import TestClient
from app import create_app
from core import connect,init_db,scan,band_masks,visual_groups,meta

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.photos=self.base/"Photos";self.photos.mkdir()
        self.data=self.base/"data";self.data.mkdir()
        self.q=self.base/"Quarantine";self.q.mkdir()
        self.password="testing-long-password"
        im=Image.new("RGB",(640,480),"#dae5d4")
        d=ImageDraw.Draw(im);d.rectangle((45,50,400,260),fill="#193d60");d.ellipse((250,120,540,410),fill="#ff8050");d.polygon([(10,410),(200,180),(330,450)],fill="black")
        im.save(self.photos/"original.jpg",quality=95)
        shutil.copy2(self.photos/"original.jpg",self.photos/"copy.jpg")
        im.resize((320,240)).save(self.photos/"small.jpg",quality=70)
        (self.photos/"@eaDir").mkdir()
        shutil.copy2(self.photos/"original.jpg",self.photos/"@eaDir"/"thumb.jpg")
        (self.photos/"vid.mp4").write_bytes(b"fake video bytes")
        shutil.copy2(self.photos/"vid.mp4",self.photos/"vid2.mov")
        (self.photos/"link.jpg").symlink_to(self.photos/"original.jpg")
        (self.photos/"bad.jpg").write_bytes(b"broken")
        other=Image.new("RGB",(641,480),"#b9d1ff")
        d=ImageDraw.Draw(other)
        for i in range(0,641,55): d.rectangle((i,i%160,i+30,430),fill="#090909")
        other.save(self.photos/"other.jpg")
    def tearDown(self): self.temp.cleanup()
    def client(self,write=False):
        client=TestClient(create_app(self.photos,self.data,self.password,self.q,write))
        res=client.post("/api/login",json={"username":"foto","password":self.password},headers={"X-Foto-Action":"1"})
        self.assertEqual(res.status_code,200,res.text)
        return client
    def start(self,c):
        resp=c.post("/api/scan",json={"threshold":6},headers={"X-Foto-Action":"1"})
        self.assertEqual(resp.status_code,200,resp.text)
        for _ in range(300):
            status=c.get("/api/status").json()
            if not status["running"]: break
            time.sleep(.025)
        self.assertTrue(status["ready"],status)
    def test_login_logout_and_protection(self):
        c=TestClient(create_app(self.photos,self.data,self.password))
        headers={"X-Foto-Action":"1"}
        r=c.get("/",follow_redirects=False)
        self.assertEqual(r.status_code,303)
        self.assertEqual(r.headers["location"],"/login")
        r=c.get("/login")
        self.assertEqual(r.status_code,200)
        self.assertIn("Willkommen zurück.",r.text)
        for asset in ["login.css","login.js"]:
            self.assertEqual(c.get("/static/"+asset).status_code,200)
        for endpoint in ["/api/status","/api/preview/1","/api/export","/static/index.html"]:
            response=c.get(endpoint)
            self.assertEqual(response.status_code,401)
            self.assertNotIn("WWW-Authenticate",response.headers)
        # Old browser Basic credentials must not bypass the new form.
        self.assertEqual(c.get("/api/status",auth=("foto",self.password)).status_code,401)
        body={"username":"foto","password":self.password}
        self.assertEqual(c.post("/api/login",json=body).status_code,403)
        self.assertEqual(c.post("/api/login",json=body|{"password":"wrong"},headers=headers).status_code,401)
        r=c.post("/api/login",json=body,headers=headers)
        self.assertEqual(r.status_code,200)
        cookie=r.headers["set-cookie"]
        self.assertIn("HttpOnly",cookie)
        self.assertIn("SameSite=strict",cookie)
        token=c.cookies["fotoarchiv_session"]
        self.assertNotIn(self.password,token)
        self.assertEqual(c.get("/").status_code,200)
        self.assertEqual(c.get("/api/status").status_code,200)
        self.assertEqual(c.get("/login",follow_redirects=False).status_code,303)
        self.assertEqual(c.post("/api/logout").status_code,403)
        self.assertEqual(c.post("/api/logout",headers=headers).status_code,200)
        self.assertEqual(c.get("/api/status").status_code,401)
        # Reusing a copied token after logout must not work.
        c.cookies.set("fotoarchiv_session",token)
        self.assertEqual(c.get("/api/status").status_code,401)
        self.assertEqual(c.get("/",follow_redirects=False).status_code,303)

    def test_rate_limit_and_expired_session(self):
        c=TestClient(create_app(self.photos,self.data,self.password))
        h={"X-Foto-Action":"1"}
        body={"username":"foto","password":"wrong"}
        for _ in range(8):
            self.assertEqual(c.post("/api/login",json=body,headers=h).status_code,401)
        r=c.post("/api/login",json=body,headers=h)
        self.assertEqual(r.status_code,429)
        self.assertIn("retry-after",r.headers)
        c=TestClient(create_app(self.photos,self.data,self.password))
        with patch("app.time.monotonic",return_value=100):
            self.assertEqual(c.post("/api/login",json=body|{"password":self.password},headers=h).status_code,200)
            self.assertEqual(c.get("/api/status").status_code,200)
        with patch("app.time.monotonic",return_value=100+12*60*60+1):
            self.assertEqual(c.get("/api/status").status_code,401)

    def test_update_restart_keeps_cache(self):
        c=self.client()
        self.start(c)
        summary=c.get("/api/summary").json()
        token=c.cookies["fotoarchiv_session"]
        c.post("/api/logout",headers={"X-Foto-Action":"1"},json={})
        self.assertEqual(c.get("/api/summary").status_code,401)
        restarted=TestClient(create_app(self.photos,self.data,self.password))
        restarted.cookies.set("fotoarchiv_session",token)
        self.assertEqual(restarted.get("/api/status").status_code,401)
        restarted.cookies.clear()
        restarted.post("/api/login",json={"username":"foto","password":self.password},headers={"X-Foto-Action":"1"})
        self.assertEqual(restarted.get("/api/summary").json(),summary)

    def test_scan_and_cache(self):
        c=self.client()
        self.start(c)
        summary=c.get("/api/summary").json()
        self.assertEqual(summary["files"],7,summary)
        self.assertEqual(summary["exact"],2)
        self.assertEqual(summary["similar"],1)
        self.assertEqual(summary["issues"],1)
        groups=c.get("/api/groups?kind=exact").json()["groups"]
        photos=next(x for x in groups if any(m["path"]=="original.jpg" for m in x["members"]))
        self.assertEqual(photos["count"],2)
        self.assertTrue(c.get("/api/preview/"+str(photos["members"][0]["id"])).headers["content-type"].startswith("image/jpeg"))
        sim=c.get("/api/groups?kind=similar").json()["groups"][0]
        self.assertEqual(sim["members"][0]["width"],640)
        self.assertEqual({m["path"] for m in sim["members"]},{"original.jpg","copy.jpg","small.jpg"})
        self.assertNotIn("other.jpg",{m["path"] for m in sim["members"]})
        self.assertIn("Identisch",c.get("/api/export").text)
        with patch("core.hash_file",side_effect=AssertionError("Hash cache not reused")):
            self.start(c)
        self.assertEqual(c.get("/api/summary").json()["exact"],2)
    def test_permissions_quarantine_restore(self):
        c=self.client()
        with TestClient(create_app(self.photos,self.data,self.password)) as anonymous:
            self.assertEqual(anonymous.get("/api/status").status_code,401)
        self.assertEqual(c.post("/api/scan",json={"threshold":6}).status_code,403)
        self.start(c)
        group=next(g for g in c.get("/api/groups?kind=exact").json()["groups"] if any(m["path"]=="original.jpg" for m in g["members"]))
        keeper=group["members"][0];target=group["members"][1]
        headers={"X-Foto-Action":"1"}
        body={"group_id":group["id"],"file_id":target["id"],"generation":group["generation"],"confirm":True}
        self.assertEqual(c.post("/api/quarantine",json=body,headers=headers).status_code,403)
        c=self.client(True)
        body["file_id"]=keeper["id"]
        self.assertEqual(c.post("/api/quarantine",json=body,headers=headers).status_code,409)
        body["file_id"]=target["id"]
        result=c.post("/api/quarantine",json=body,headers=headers)
        self.assertEqual(result.status_code,200,result.text)
        ident=result.json()["id"]
        self.assertFalse((self.photos/target["path"]).exists())
        self.assertTrue((self.photos/keeper["path"]).exists())
        self.assertTrue((self.q/ident/Path(target["path"]).name).exists())
        (self.photos/target["path"]).write_text("do not overwrite")
        self.assertEqual(c.post("/api/restore/"+ident,json={"confirm":True},headers=headers).status_code,409)
        self.assertEqual((self.photos/target["path"]).read_text(),"do not overwrite")
        (self.photos/target["path"]).unlink()
        result=c.post("/api/restore/"+ident,json={"confirm":True},headers=headers)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual((self.photos/target["path"]).read_bytes(),(self.photos/keeper["path"]).read_bytes())
        self.assertFalse(c.get("/api/status").json()["ready"])
    def test_changed_file_rejected(self):
        c=self.client(True);self.start(c)
        g=next(g for g in c.get("/api/groups?kind=exact").json()["groups"] if any(m["path"]=="original.jpg" for m in g["members"]))
        target=g["members"][1]
        (self.photos/target["path"]).write_bytes(b"changed")
        res=c.post("/api/quarantine",json={"group_id":g["id"],"file_id":target["id"],"generation":g["generation"],"confirm":True},headers={"X-Foto-Action":"1"})
        self.assertEqual(res.status_code,409)
        self.assertTrue((self.photos/target["path"]).exists())
    def test_cancel(self):
        db=self.data/"index.sqlite3";init_db(db)
        with self.assertRaises(InterruptedError):scan(self.photos,db,6,lambda *_:None,lambda:True)
        with connect(db) as c:self.assertEqual(meta(c,"ready"),"0")

if __name__=="__main__":unittest.main()
