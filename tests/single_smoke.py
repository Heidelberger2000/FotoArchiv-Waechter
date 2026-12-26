"""Local two-process integration test; uses synthetic files only.

This intentionally bypasses privileged Docker mount/credential verification because
the development process is unprivileged. It tests the real pipes, web server, Unix
socket, API and journal; it is NOT a test of the production privilege boundary.
Run from the project directory: python tests/single_smoke.py
"""
import os
from pathlib import Path
import shutil
import signal
import socket
import sys
import tempfile
import time
from unittest.mock import patch
import httpx
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import supervisor
from entrypoint import configure_logging

H={"X-Foto-Action":"1"}
PASSWORD="Single-process-smoke-test-2026!"
def main():
    configure_logging()
    with tempfile.TemporaryDirectory(prefix="v11-smoke-") as name:
        d=Path(name);photos=d/"Photos";photos.mkdir()
        data=d/"data";data.mkdir()
        quarantine=d/"Quarantine"
        Image.new("RGB",(220,180),"blue").save(photos/"first.JPG")
        shutil.copyfile(photos/"first.JPG",photos/"duplicate.jpg")
        (photos/"clip.MP4").write_bytes(b"synthetic-video-data"*40)
        (photos/"clip-copy.mp4").write_bytes(b"synthetic-video-data"*40)
        supervisor.PHOTO_READ=photos;supervisor.PHOTO_WRITE=photos
        supervisor.DATA=data;supervisor.QUARANTINE=quarantine
        web_read,web_write=os.pipe()
        worker_read,worker_write=os.pipe()
        web_sock,worker_sock=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
        children={}
        try:
            # Patch only platform-specific gate checks; actual service code runs unchanged.
            with patch.object(supervisor,"drop_privileges"),patch.object(supervisor,"verify_readonly_web"):
                for role in ("web","quarantine"):
                    pid=os.fork()
                    if pid==0:
                        supervisor.child(role,os.getuid(),os.getgid(),web_read,web_write,worker_read,worker_write,web_sock,worker_sock)
                    children[pid]=role
            for fd in (web_read,web_write,worker_read,worker_write):os.close(fd)
            web_sock.close();worker_sock.close()
            with httpx.Client(base_url="http://127.0.0.1:8080",trust_env=False,timeout=10) as c:
                for _ in range(150):
                    try:
                        if c.get("/healthz").json()=={"ok":True}:break
                    except httpx.HTTPError:pass
                    time.sleep(.1)
                else:raise RuntimeError("local web service not ready")
                password="admin"
                assert c.post("/api/login",headers=H,json={"username":"admin","password":password}).status_code==200
                assert c.post("/api/password",headers=H,json={"current":password,"new":PASSWORD}).status_code==200
                settings=c.get("/api/admin/settings").json()
                assert settings["worker_available"] and settings["mode"]=="readonly",settings
                print("SMOKE: web und internes Unix-Socketpaar erreichbar; Start readonly.",flush=True)
                assert c.post("/api/scan",headers=H,json={"threshold":6}).status_code==200
                for _ in range(200):
                    s=c.get("/api/status").json()
                    if not s["running"]:break
                    time.sleep(.05)
                assert s["ready"],s
                view=c.get("/api/groups?kind=exact&ext=.jpg").json()
                assert view["extensions"]==[".jpg",".mp4"] and view["total"]==1,view
                assert c.get("/api/groups?kind=exact&ext=.mp4").json()["total"]==1
                print("SMOKE: reale Analyse und Dateiendung .jpg/.mp4 getrennt.",flush=True)
                args={"mode":"quarantine","password":PASSWORD,"confirm":True,"backup_confirmed":True}
                assert c.post("/api/admin/mode",headers=H,json=args|{"backup_confirmed":False}).status_code==400
                r=c.post("/api/admin/mode",headers=H,json=args);assert r.status_code==200,r.text
                g=view["groups"][0];m=next(x for x in g["members"] if not x["keeper"])
                moved=c.post("/api/quarantine",headers=H,json={"group_id":g["id"],"file_id":m["id"],"generation":g["generation"],"confirm":True})
                assert moved.status_code==200,moved.text
                assert not (photos/m["path"]).exists()
                assert any(p.is_file() for p in quarantine.rglob("*.jpg")) or any(p.is_file() for p in quarantine.rglob("*.JPG"))
                restored=c.post("/api/restore/"+moved.json()["id"],headers=H,json={"confirm":True})
                assert restored.status_code==200,restored.text
                assert (photos/m["path"]).exists()
                assert c.post("/api/admin/mode",headers=H,json=args|{"mode":"readonly"}).status_code==200
                assert c.get("/api/status").json()["mode"]=="readonly"
                print("SMOKE: UI-Freigabe, atomare Verschiebung, Wiederherstellung und Sperre.",flush=True)
                test=c.post("/api/admin/protocol/test",headers=H,json={}).json()
                assert test["reference"] in (data/"protokoll/web.log").read_text()
                assert "Quarantäne: Verschiebung erfolgreich" in (data/"protokoll/quarantaene.log").read_text()
                print("SMOKE: Web- und Worker-Protokolldatei vollständig.",flush=True)
        finally:
            supervisor.terminate(children,timeout=10)
        assert not children

if __name__=="__main__":
    main()
