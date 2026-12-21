"""Tests for quality/provenance, migration, API and comparison with local fixtures."""
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image,ImageDraw,ImageFilter,ExifTags
from fastapi.testclient import TestClient
from app import create_app
from core import SCHEMA,QUALITY_COLUMNS,connect,init_db,meta,set_meta,fingerprint
from photo_quality import extract_exif,sharpness,path_hints,ai_score,model_info

HEADERS={"X-Foto-Action":"1"}

class QualityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.photos=self.base/"Photos";self.photos.mkdir()
        self.data=self.base/"data";self.data.mkdir()
        self.pw="quality-test-password"
    def tearDown(self):
        self.temp.cleanup()
    def client(self):
        c=TestClient(create_app(self.photos,self.data,self.pw))
        self.assertEqual(c.post("/api/login",json={"username":"foto","password":self.pw},headers=HEADERS).status_code,200)
        return c
    def scan(self,c,threshold=6):
        result=c.post("/api/scan",json={"threshold":threshold},headers=HEADERS)
        self.assertEqual(result.status_code,200,result.text)
        for _ in range(400):
            s=c.get("/api/status").json()
            if not s["running"]: break
            time.sleep(.025)
        self.assertTrue(s["ready"],s)
    def photo(self):
        im=Image.new("RGB",(960,720),"#c9dded")
        d=ImageDraw.Draw(im)
        for x in range(0,960,53):
            for y in range(0,720,47):
                if (x+y)%11>5: d.rectangle((x,y,x+28,y+25),fill="#22394e")
        d.ellipse((140,180,680,600),fill="#be5f30")
        d.polygon([(10,680),(260,70),(430,680)],fill="#101010")
        return im
    def exif(self):
        ex=Image.Exif()
        ex[271]="Test Hersteller";ex[272]="Test Kamera"
        ex[34665]={36867:"2023:05:12 09:14:03",34855:100,33434:0.01,33437:4.0,37386:35.0,42036:"Test Objektiv"}
        return ex
    def test_quality_and_comparison(self):
        original=self.photo()
        (self.photos/"DCIM").mkdir(); (self.photos/"WhatsApp").mkdir()
        original.save(self.photos/"DCIM"/"DSC_1234.jpg",quality=95,exif=self.exif())
        original.resize((480,360)).save(self.photos/"WhatsApp"/"IMG-20230512-WA0001.jpg",quality=70)
        original.resize((480,360)).save(self.photos/"export.jpg",quality=50)
        # Exact byte copy in a different path should not double-count similar potential.
        (self.photos/"duplicate.jpg").write_bytes((self.photos/"DCIM"/"DSC_1234.jpg").read_bytes())
        original.filter(ImageFilter.GaussianBlur(12)).save(self.photos/"blurred.jpg",quality=83)
        c=self.client()
        self.scan(c,10)
        state=c.get("/api/status").json()
        self.assertEqual(state["ai"]["available"],model_info()["available"])
        result=c.get("/api/summary").json()
        self.assertEqual(result["files"],5)
        self.assertEqual(result["whatsapp"],1, result)
        self.assertGreaterEqual(result["blurry"],1,result)
        self.assertGreater(result["saving"],0)
        self.assertGreaterEqual(result["similar_extra"],0)
        self.assertLessEqual(result["saving"]+result["similar_extra"],result["bytes"])
        wa=c.get("/api/quality?kind=wa").json()
        self.assertEqual(wa["total"],1)
        self.assertIn("WhatsApp",wa["items"][0]["wa_hint"])
        groups=c.get("/api/groups?kind=similar").json()["groups"]
        group=next(g for g in groups if any(m["wa_hint"] for m in g["members"]))
        keeper=group["members"][0]
        self.assertTrue(keeper["keeper"])
        self.assertEqual(keeper["exif_details"]["camera"],"Test Kamera")
        self.assertEqual(keeper["exif_details"]["capture"],"2023:05:12 09:14:03")
        self.assertEqual(keeper["origin_hint"],"Kamera-EXIF vorhanden")
        self.assertTrue(group["potential_saving"]>0)
        # Exact and additional visual estimates must not count the same file twice.
        exact_groups=c.get("/api/groups?kind=exact").json()["groups"]
        all_groups=exact_groups+groups
        keepers={m["id"] for g in all_groups for m in g["members"] if m["keeper"]}
        exact_candidates={m["id"]:m["size"] for g in exact_groups for m in g["members"] if not m["keeper"] and m["links"]==1}
        visual_candidates={m["id"]:m["size"] for g in groups for m in g["members"] if not m["keeper"] and m["links"]==1}
        self.assertEqual(result["saving"],sum(exact_candidates.values()))
        self.assertEqual(result["similar_extra"],sum(size for ident,size in visual_candidates.items() if ident not in keepers and ident not in exact_candidates))
        blurred=c.get("/api/quality?kind=blur").json()
        self.assertIn("blurred.jpg",{item["path"] for item in blurred["items"]})
        exports=c.get("/api/quality?kind=copy").json()
        self.assertIn("export.jpg",{item["path"] for item in exports["items"]})
        self.assertIn("nicht nachweisbar",next(item["copy_hint"] for item in exports["items"] if item["path"]=="export.jpg"))
        candidate=next(m for m in group["members"] if m["wa_hint"])
        pair=c.get(f"/api/groups/{group['id']}/compare/{candidate['id']}")
        self.assertEqual(pair.status_code,200,pair.text)
        self.assertEqual(pair.json()["members"][1]["id"],candidate["id"])
        self.assertEqual(pair.json()["members"][0]["id"],keeper["id"])
        self.assertEqual(c.get(f"/api/groups/{group['id']}/compare/{keeper['id']}").status_code,404)
        self.assertEqual(c.get(f"/api/preview/{keeper['id']}?large=true").status_code,200)
        self.assertIn("KI-Qualität",c.get("/api/export").text)
        self.assertEqual(c.get("/api/quality?kind=invalid").status_code,400)
        self.assertEqual(c.get("/api/quality?kind=wa&q=nonexistent").json()["total"],0)
        anonymous=TestClient(create_app(self.photos,self.data,self.pw))
        self.assertEqual(anonymous.get("/api/quality?kind=wa").status_code,401)
        self.assertEqual(anonymous.get(f"/api/groups/{group['id']}/compare/{candidate['id']}").status_code,401)

    def test_sharpness_and_model_interface(self):
        im=self.photo().convert("L")
        edge,flag=sharpness(im)
        blurred,blur=sharpness(im.filter(ImageFilter.GaussianBlur(12)))
        self.assertGreater(edge,blurred*5)
        self.assertEqual(blur,"verdacht")
        self.assertEqual(sharpness(Image.new("L",(512,512),128))[1],"unbestimmt")
        class Model:
            def __init__(self,val):self.val=val
            def compute(self,arr):
                assert arr.ndim==2 and max(arr.shape)<=512
                return (self.val,0,0,0)
        with patch("photo_quality._load_model",return_value=(Model(32.5),"")):
            self.assertEqual(ai_score(im),67.5)
        with patch("photo_quality._load_model",return_value=(Model(float("nan")),"")):
            self.assertIsNone(ai_score(im))
        with patch("photo_quality._load_model",return_value=(None,"Nicht verfügbar")):
            self.assertIsNone(ai_score(im))

    def test_ml_value_persisted_through_api(self):
        im=self.photo()
        im.save(self.photos/"picture.jpg",quality=90)
        class Model:
            def compute(self,arr):return (80.0,0,0,0)
        with patch("photo_quality._load_model",return_value=(Model(),"")):
            c=self.client()
            self.scan(c)
            self.assertTrue(c.get("/api/status").json()["ai"]["available"])
            self.assertEqual(c.get("/api/summary").json()["ai_evaluated"],1)
            low=c.get("/api/quality?kind=low").json()
            self.assertEqual(low["total"],1)
            self.assertEqual(low["items"][0]["ai_quality"],20.0)
            with connect(self.data/"index.sqlite3") as db:
                self.assertEqual(db.execute("SELECT ai_quality FROM files").fetchone()[0],20.0)

    def test_legacy_db_migration_preserves_index(self):
        db=self.data/"index.sqlite3"
        old=SCHEMA.replace(" visual_error TEXT, io_error TEXT,\n blur_status TEXT, ai_quality REAL, exif_points INTEGER, exif_json TEXT,\n wa_hint TEXT, origin_hint TEXT, origin_points REAL, quality_reason TEXT",
                           " visual_error TEXT, io_error TEXT")
        with sqlite3.connect(db) as c:
            c.executescript(old)
            c.execute("INSERT INTO files(path,size,mtime,ctime,dev,ino,links,seen,present,digest,visual_done) VALUES('photo.jpg',100,1,1,1,1,1,1,1,'testhash',1)")
            c.execute("INSERT INTO meta VALUES('algorithm','phash-dhash-v1')")
            c.execute("INSERT INTO meta VALUES('ready','1')")
            c.execute("INSERT INTO moves(id,original,destination,state,file_id,fingerprint,created) VALUES('move1','photo.jpg','folder/photo.jpg','quarantined',1,'x','2024-01-01')")
        init_db(db)
        with connect(db) as c:
            row=c.execute("SELECT * FROM files WHERE id=1").fetchone()
            self.assertEqual(row["digest"],"testhash")
            self.assertEqual(row["visual_done"],0)
            self.assertEqual(meta(c,"ready"),"0")
            self.assertTrue(set(QUALITY_COLUMNS)<=set(row.keys()))
            self.assertEqual(c.execute("SELECT original FROM moves WHERE id='move1'").fetchone()[0],"photo.jpg")
        init_db(db)
        with connect(db) as c:
            self.assertEqual(c.execute("SELECT digest FROM files WHERE id=1").fetchone()[0],"testhash")

    def test_path_hints(self):
        self.assertTrue(path_hints("Album/IMG-20250101-WA0042.jpg")[0])
        self.assertTrue(path_hints("WhatsApp Images/photo.jpg")[0])
        self.assertFalse(path_hints("DCIM/IMG_1234.JPG")[0])
        self.assertEqual(path_hints("DCIM/IMG_1234.JPG")[1],"camera_path")

if __name__=="__main__":unittest.main()
