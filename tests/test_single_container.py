import os
import shutil
import socket
import threading
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from PIL import Image
from app import create_app
from core import connect,init_db,meta,set_meta
import accounts
import supervisor
import quarantine_service as qs

H={"X-Foto-Action":"1"}
PASSWORD="single-test-password-123"

class SingleContainerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.photos=self.base/"Photos";self.photos.mkdir()
        self.data=self.base/"data";self.data.mkdir()
        self.q=self.base/"Quarantine"
    def tearDown(self):
        self.temp.cleanup()
    def client(self):
        c=TestClient(create_app(self.photos,self.data,PASSWORD,self.q,False))
        self.assertEqual(c.post("/api/login",headers=H,json={"username":"foto","password":PASSWORD}).status_code,200)
        return c
    def scan(self,c):
        self.assertEqual(c.post("/api/scan",headers=H,json={"threshold":6}).status_code,200)
        for _ in range(500):
            s=c.get("/api/status").json()
            if not s["running"]:break
            time.sleep(.02)
        self.assertTrue(s["ready"],s)
    def test_extensions_across_pages_search_and_case(self):
        # Bytes are intentionally duplicated in three families; no actual video decoding.
        img=self.photos/"image.JPG"
        Image.new("RGB",(200,180),"blue").save(img)
        shutil.copyfile(img,self.photos/"image-copy.jpg")
        (self.photos/"clip.MP4").write_bytes(b"synthetic-video-a"*20)
        (self.photos/"clip-copy.mp4").write_bytes(b"synthetic-video-a"*20)
        (self.photos/"other.MOV").write_bytes(b"synthetic-video-b"*20)
        (self.photos/"other-copy.mov").write_bytes(b"synthetic-video-b"*20)
        (self.photos/"unique.png").write_bytes(b"unique")
        with self.client() as c:
            self.scan(c)
            r=c.get("/api/groups?kind=exact&limit=1").json()
            self.assertEqual(r["total"],3)
            self.assertEqual(r["extensions"],[".jpg",".mov",".mp4"])
            self.assertEqual(len(r["groups"]),1)
            r=c.get("/api/groups?kind=exact&ext=.MP4&limit=1").json()
            self.assertEqual(r["total"],1)
            self.assertEqual(len(r["groups"][0]["members"]),2)
            self.assertTrue(all(Path(m["path"]).suffix.lower()==".mp4" for m in r["groups"][0]["members"]))
            self.assertEqual(c.get("/api/groups?kind=exact&ext=.mp4&q=other").json()["total"],0)
            self.assertEqual(c.get("/api/groups?kind=exact&ext=.png").json()["total"],0)
            self.assertEqual(c.get("/api/groups?kind=similar&ext=.jpg").status_code,400)
            self.assertEqual(c.get("/api/groups?kind=exact&ext=.jpg%27%20OR%201").json()["total"],0)
    def test_mixed_suffix_group_keeps_reference(self):
        img=self.photos/"image.jpg"
        Image.new("RGB",(200,180),"red").save(img)
        shutil.copyfile(img,self.photos/"renamed.mp4")
        with self.client() as c:
            self.scan(c)
            for ext in (".mp4",".jpg"):
                r=c.get("/api/groups?kind=exact&ext="+ext).json()
                self.assertEqual(r["total"],1,r)
                self.assertEqual(r["extensions"],[".jpg",".mp4"])
                self.assertEqual(r["groups"][0]["count"],2)
                self.assertEqual(len(r["groups"][0]["members"]),2)
    def test_mode_fails_closed_if_worker_dies_after_prepare(self):
        with self.client() as c:
            def dispatch(db,root,q,req):
                if req["action"]=="prepare":return {"ok":True}
                raise RuntimeError("worker died")
            with patch("quarantine_service.dispatch",side_effect=dispatch):
                r=c.post("/api/admin/mode",headers=H,json={"mode":"quarantine","password":PASSWORD,"confirm":True,"backup_confirmed":True})
                self.assertEqual(r.status_code,409,r.text)
                self.assertFalse(c.get("/api/status").json()["allow_moves"])
            with connect(self.data/"index.sqlite3") as db:
                self.assertEqual(meta(db,"mode"),"readonly")
    def test_restart_relocks_existing_single_container(self):
        db=self.data/"index.sqlite3";init_db(db)
        accounts.init_accounts(db,"admin",PASSWORD,False)
        with connect(db) as c:
            set_meta(c,"single_1_1_initialized","1")
            set_meta(c,"mode","quarantine")
            set_meta(c,"ready","1")
            set_meta(c,"generation","old")
        with patch.dict(os.environ,{"FOTO_SINGLE_CONTAINER":"1"}):
            with TestClient(create_app(self.photos,self.data)) as c:
                self.assertEqual(c.post("/api/login",headers=H,json={"username":"admin","password":PASSWORD}).status_code,200)
                self.assertFalse(c.get("/api/status").json()["allow_moves"])
        with connect(db) as c:
            self.assertEqual(meta(c,"mode"),"readonly")
            self.assertEqual(meta(c,"ready"),"1")
    def test_worker_exit_keeps_completed_readonly_index(self):
        db=self.data/"index.sqlite3";init_db(db)
        with connect(db) as c:
            set_meta(c,"mode","readonly");set_meta(c,"ready","1")
        supervisor.set_readonly_after_worker_exit(self.data)
        with connect(db) as c:self.assertEqual(meta(c,"ready"),"1")
        with connect(db) as c:set_meta(c,"mode","quarantine")
        supervisor.set_readonly_after_worker_exit(self.data)
        with connect(db) as c:
            self.assertEqual(meta(c,"mode"),"readonly")
            self.assertEqual(meta(c,"ready"),"0")
    def test_mountinfo_blocks_writable_nested_mount(self):
        info=self.base/"mountinfo"
        ro="25 1 0:44 / /photos ro,relatime - btrfs /dev/test rw\n"
        info.write_text(ro)
        supervisor.verify_readonly_mount_tree(Path("/photos"),info)
        info.write_text(ro+"26 25 0:45 / /photos/folder\\040name rw,relatime - btrfs /dev/test rw\n")
        with self.assertRaises(RuntimeError):supervisor.verify_readonly_mount_tree(Path("/photos"),info)
        info.write_text("")
        with self.assertRaises(RuntimeError):supervisor.verify_readonly_mount_tree(Path("/photos"),info)
    def test_worker_must_reference_same_archive(self):
        supervisor.verify_worker(self.photos,self.photos)
        other=self.base/"other";other.mkdir()
        with self.assertRaises(RuntimeError):supervisor.verify_worker(self.photos,other)
    def test_pipe_closed_worker_does_not_break_web_start(self):
        r,w=os.pipe();os.close(r)
        self.assertFalse(supervisor.send_ready(w))
        r,w=os.pipe();os.close(w)
        self.assertFalse(supervisor.wait_ready(r,.01))
    def test_gid_reserved_or_root_rejected(self):
        for uid,gid in (("0","100"),("1024","0"),("1024","60000")):
            with patch.dict(os.environ,{"RUN_UID":uid,"RUN_GID":gid}):
                with self.assertRaises(RuntimeError):supervisor.identity(self.photos)


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.previous=(qs._channel,qs._channel_reader,qs._channel_configured)
        qs._channel=None;qs._channel_reader=None;qs._channel_configured=False
        self.client,self.server=socket.socketpair()
        qs.configure_channel(self.client)
    def tearDown(self):
        qs._close_channel()
        self.server.close()
        qs._channel,qs._channel_reader,qs._channel_configured=self.previous

    def test_invalid_local_request_keeps_channel_and_frames_are_serialized(self):
        with self.assertRaises(ValueError):qs.call_channel("restore",id="x"*9000)
        self.assertIsNotNone(qs._channel)
        def answer():
            with self.server.makefile("rb") as reader:
                for _ in range(2):
                    req=json.loads(reader.readline())
                    self.server.sendall(json.dumps({"ok":True,"action":req["action"]}).encode()+b"\n")
        worker=threading.Thread(target=answer);worker.start()
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(qs.call_channel,"ping")
            b=pool.submit(qs.call_channel,"status")
            self.assertEqual(a.result()["action"],"ping")
            self.assertEqual(b.result()["action"],"status")
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
    def test_bad_frame_permanently_closes_channel_no_retry(self):
        def answer():
            self.server.recv(8192)
            self.server.sendall(b"not-json\n")
        t=threading.Thread(target=answer);t.start()
        with self.assertRaises(RuntimeError):qs.call_channel("ping")
        t.join(timeout=2)
        self.assertTrue(qs._channel_configured)
        self.assertIsNone(qs._channel)
        with self.assertRaises(RuntimeError):qs.call_channel("restore",id="test")
    def test_eof_does_not_fall_back_to_filesystem_socket(self):
        self.server.close()
        with self.assertRaises(RuntimeError):qs.call(Path("/not-a-data-path"),"ping")
        self.assertIsNone(qs._channel)
        with self.assertRaises(RuntimeError):qs.call(Path("/not-a-data-path"),"ping")
