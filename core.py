"""Local, incremental duplicate finder. Never modifies original files during scanning."""
import collections
import hashlib
import itertools
import math
import os
import sqlite3
import stat
import time
import warnings
import uuid
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps
from photo_quality import extract_exif, evaluate, path_hints, model_info

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIF_AVAILABLE = True
except ImportError:
    HEIF_AVAILABLE = False

# 108 MP phone photos are legitimate. Keep a strict 150 MP ceiling, including previews.
MAX_PHOTO_PIXELS = 150_000_000
Image.MAX_IMAGE_PIXELS = MAX_PHOTO_PIXELS
warnings.filterwarnings("error", category=Image.DecompressionBombWarning)

IMAGE_EXTS = set(".jpg .jpeg .jpe .png .webp .bmp .gif .tif .tiff .heic .heif .avif".split())
OTHER_EXTS = set(".raw .cr2 .cr3 .nef .nrw .arw .sr2 .srf .dng .raf .rw2 .orf .pef .rwl .3fr .erf .mrw .x3f .iiq .psd .mp4 .mov .m4v .avi .mkv .mts .m2ts .3gp .wmv .mpg .mpeg .webm .vob .mod .tod".split())
EXCLUDED = {"@eadir", "#recycle", "#snapshot", ".snapshot", "@tmp", "@synologydrive"}
ALGORITHM = "phash-dhash-brquality-v3"
QUALITY_COLUMNS = {
    "blur_status":"TEXT", "ai_quality":"REAL", "exif_points":"INTEGER",
    "exif_json":"TEXT", "wa_hint":"TEXT", "origin_hint":"TEXT",
    "origin_points":"REAL", "quality_reason":"TEXT"
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
 id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, size INTEGER NOT NULL,
 mtime INTEGER NOT NULL, ctime INTEGER NOT NULL, dev INTEGER NOT NULL,
 ino INTEGER NOT NULL, links INTEGER NOT NULL, seen INTEGER NOT NULL,
 present INTEGER NOT NULL DEFAULT 1, digest TEXT, phash TEXT, dhash TEXT,
 width INTEGER, height INTEGER, sharp REAL, exposure REAL, exif INTEGER,
 date_taken TEXT, score REAL, visual_done INTEGER NOT NULL DEFAULT 0,
 visual_error TEXT, io_error TEXT,
 blur_status TEXT, ai_quality REAL, exif_points INTEGER, exif_json TEXT,
 wa_hint TEXT, origin_hint TEXT, origin_points REAL, quality_reason TEXT
);
CREATE INDEX IF NOT EXISTS files_scan_size ON files(present, seen, size);
CREATE INDEX IF NOT EXISTS files_digest ON files(digest);
CREATE TABLE IF NOT EXISTS groups (id INTEGER PRIMARY KEY, kind TEXT, keeper INTEGER, total INTEGER, saving INTEGER);
CREATE TABLE IF NOT EXISTS members (group_id INTEGER, file_id INTEGER, distance INTEGER, PRIMARY KEY(group_id,file_id));
CREATE INDEX IF NOT EXISTS members_file ON members(file_id);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS moves(
 id TEXT PRIMARY KEY, original TEXT NOT NULL, destination TEXT NOT NULL,
 state TEXT NOT NULL, file_id INTEGER NOT NULL, fingerprint TEXT NOT NULL, created TEXT NOT NULL,
 note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS issues (path TEXT, reason TEXT);
"""

def connect(db):
    c = sqlite3.connect(db, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=30000")
    return c

def init_db(db):
    with connect(db) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        # Additive schema migration. Exact hashes, file IDs and move journal stay intact.
        present={r["name"] for r in c.execute("PRAGMA table_info(files)")}
        for name,kind in QUALITY_COLUMNS.items():
            if name not in present:
                c.execute(f"ALTER TABLE files ADD COLUMN {name} {kind}")
        # Legacy scan results do not carry a confirmation generation.
        if meta(c,"ready")=="1" and not meta(c,"generation"):
            set_meta(c,"ready","0")
        engine="brisque-live" if model_info()["available"] else "classical"
        old = meta(c, "algorithm")
        if old != ALGORITHM or meta(c,"quality_engine")!=engine:
            c.execute("""UPDATE files SET phash=NULL,dhash=NULL,visual_done=0,visual_error=NULL,
                sharp=NULL,exposure=NULL,exif=NULL,date_taken=NULL,score=NULL,
                blur_status=NULL,ai_quality=NULL,exif_points=NULL,exif_json=NULL,
                wa_hint=NULL,origin_hint=NULL,origin_points=NULL,quality_reason=NULL""")
            set_meta(c, "algorithm", ALGORITHM)
            set_meta(c, "quality_engine", engine)
            set_meta(c, "ready", "0")

def meta(c, k, default=""):
    r = c.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
    return r[0] if r else default

def set_meta(c,k,v):
    c.execute("INSERT INTO meta VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(k,str(v)))

def fingerprint(st):
    return (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_dev, st.st_ino)

def row_fingerprint(row):
    return tuple(row[k] for k in ("size","mtime","ctime","dev","ino"))

def clean_relative(rel):
    p = Path(rel)
    if p.is_absolute() or not p.parts or any(x in (".","..") for x in p.parts):
        raise ValueError("Ungültiger relativer Pfad")
    return p

def safe_file(root, rel):
    """Reject symlinks, non-regular files and traversal."""
    p = root
    for part in clean_relative(rel).parts:
        p = p / part
        s = p.lstat()
        if stat.S_ISLNK(s.st_mode):
            raise ValueError("Symbolischer Link: nicht zulässig")
    if not stat.S_ISREG(s.st_mode):
        raise ValueError("Keine reguläre Datei")
    return p, s

def stable_file(root, row):
    p, s = safe_file(root,row["path"])
    if fingerprint(s) != row_fingerprint(row):
        raise ValueError("Datei wurde seit dem Scan verändert. Bitte erneut scannen.")
    return p

def hash_file(path, expected, cancelled=lambda:False):
    h = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        if fingerprint(os.fstat(f.fileno())) != expected:
            raise ValueError("Datei wurde verändert")
        while True:
            if cancelled():
                raise InterruptedError()
            chunk = f.read(4*1024*1024)
            if not chunk:
                break
            h.update(chunk)
        if fingerprint(os.fstat(f.fileno())) != expected:
            raise ValueError("Datei wurde beim Lesen verändert")
    return h.hexdigest()

# 8 low frequency DCT components in each direction, 32x32 input.
_DCT = np.cos((np.arange(32)[None,:]+0.5)*np.arange(8)[:,None]*np.pi/32)
_DCT[0] *= 1/math.sqrt(2)
def bits(values):
    value = 0
    for bit in values.reshape(-1):
        value = (value << 1) | int(bit)
    return f"{value:016x}"

def analyze(path, expected, rel=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        if fingerprint(os.fstat(f.fileno())) != expected:
            raise ValueError("Datei wurde verändert")
        with Image.open(f) as im:
            if im.width*im.height>MAX_PHOTO_PIXELS:
                raise ValueError("Bild überschreitet 150 Megapixel; nur Bytevergleich.")
            # Animated images: exact matching only, to avoid first-frame false matches.
            if getattr(im, "is_animated", False):
                raise ValueError("Animiertes/mehrseitiges Bild: nur exakter Vergleich")
            details,points,camera_hint,orient=extract_exif(im)
            date_taken=details["capture"]
            exif=int(points>0)
            w,h = im.size
            if orient in (5,6,7,8):
                w,h = h,w
            # JPEG decoder can reduce resolution before decoding.
            im.draft("RGB", (1024,1024))
            im = ImageOps.exif_transpose(im)
            im.thumbnail((768,768),Image.Resampling.LANCZOS)
            if im.mode in ("RGBA","LA") or "transparency" in im.info:
                rg = im.convert("RGBA")
                bg = Image.new("RGBA",rg.size,(255,255,255,255))
                bg.alpha_composite(rg)
                im = bg.convert("RGB")
            gray = im.convert("L")
            a = np.asarray(gray.resize((32,32),Image.Resampling.LANCZOS),dtype=np.float64)
            d = _DCT @ a @ _DCT.T
            d[0,0] = 0
            ph = bits(d > np.median(d.reshape(-1)[1:]))
            b = np.asarray(gray.resize((9,8),Image.Resampling.LANCZOS),dtype=np.int16)
            dh = bits(b[:,1:] > b[:,:-1])
            q=evaluate(im,gray,rel or path.name,w,h,details,points,camera_hint)
        if fingerprint(os.fstat(f.fileno())) != expected:
            raise ValueError("Datei wurde beim Lesen verändert")
    return (ph,dh,w,h,q["sharp"],q["exposure"],exif,date_taken,q["score"],
            q["blur_status"],q["ai_quality"],q["exif_points"],q["exif_json"],q["wa_hint"],
            q["origin_hint"],q["origin_points"],q["quality_reason"])

def choose_key(r,exact=False):
    # All exact copies contain identical bytes: favor a plausible non-messenger location.
    path=r["path"].casefold()
    _,source=path_hints(path)
    messenger=source=="messenger"
    quality=-float(r["score"] or 0)
    origin=-float(r["origin_points"] or 0)
    common=(origin,messenger,-int(r["size"]),len(path),path,int(r["id"]))
    return (messenger,quality)+common if exact else (quality,)+common

def write_group(c, kind, keeper, candidates):
    if not candidates:
        return
    saving = sum(r["size"] for r,_ in candidates if r["links"] == 1)
    group_id = c.execute("INSERT INTO groups(kind,keeper,total,saving) VALUES(?,?,?,?)",
                         (kind,keeper["id"],len(candidates)+1,saving)).lastrowid
    c.executemany("INSERT INTO members VALUES(?,?,?)",
                  itertools.chain([(group_id,keeper["id"],0)], ((group_id,r["id"],dist) for r,dist in candidates)))

def band_masks(radius):
    result=[0]
    for n in range(1,radius+1):
        for indexes in itertools.combinations(range(16),n):
            result.append(sum(1<<j for j in indexes))
    return result

def visual_groups(rows, threshold, cancelled, progress):
    """Four 16-bit partitions; pigeonhole guarantee for pHash distance <= threshold.
    Anchor-based clustering: every match is directly checked against its reference.
    """
    masks = band_masks(threshold//4)
    rows.sort(key=choose_key)
    hashes = [int(r["phash"],16) for r in rows]
    dhashes = [int(r["dhash"],16) for r in rows]
    aspect = [r["width"]/r["height"] for r in rows]
    buckets = [collections.defaultdict(list) for _ in range(4)]
    for i, h in enumerate(hashes):
        if i%1024==0 and cancelled(): raise InterruptedError()
        for b in range(4):
            buckets[b][(h>>(16*b))&65535].append(i)
    active = bytearray(b"\1")*len(rows)
    for i, r in enumerate(rows):
        if i%64==0:
            if cancelled(): raise InterruptedError()
            progress(i,len(rows))
        if not active[i]: continue
        active[i] = 0
        possibilities=set()
        h=hashes[i]
        for b in range(4):
            key=(h>>(16*b))&65535
            for mask in masks:
                possibilities.update(buckets[b].get(key^mask,()))
        candidates=[]
        for j in possibilities:
            if j<=i or not active[j]: continue
            distance=(h^hashes[j]).bit_count()
            if distance>threshold or (dhashes[i]^dhashes[j]).bit_count()>threshold+4: continue
            if abs(math.log(aspect[i]/aspect[j]))>0.15: continue
            active[j]=0
            candidates.append((rows[j],distance))
        # If all members are byte-identical, only show them under exact duplicates.
        if candidates and not (r["digest"] and all(x["digest"]==r["digest"] for x,_ in candidates)):
            candidates.sort(key=lambda v:(v[1],choose_key(v[0])))
            yield r,candidates
    progress(len(rows),len(rows))

def scan(root, db, threshold, progress, cancelled, targets=None):
    if not root.is_dir():
        raise ValueError("Fotoordner nicht erreichbar. Bitte Pfad und Berechtigungen prüfen.")
    c=connect(db)
    run=time.time_ns()
    done=0
    def issue(p,msg):
        c.execute("INSERT INTO issues VALUES (?,?)",(str(p)[:2000],str(msg)[:500]))
    try:
        set_meta(c,"ready","0")
        c.execute("DELETE FROM issues")
        c.commit()
        progress("Dateien erfassen",0,0)
        def walk_error(exc): issue(getattr(exc,"filename","?"),exc)
        from targets import folder as target_folder, normalize
        roots=[target_folder(root,rel) for rel in normalize(root,targets if targets is not None else [""])]
        walks=itertools.chain.from_iterable(os.walk(base,followlinks=False,onerror=walk_error) for base in roots)
        for folder,dirs,files in walks:
            if cancelled(): raise InterruptedError()
            dirs[:]=[d for d in dirs if d.casefold() not in EXCLUDED and not d.startswith(".") and not (Path(folder)/d).is_symlink()]
            for name in files:
                if cancelled(): raise InterruptedError()
                if name.startswith(".") or Path(name).suffix.lower() not in IMAGE_EXTS|OTHER_EXTS: continue
                p=Path(folder)/name
                rel=str(p.relative_to(root))
                try:
                    st=p.lstat()
                    if not stat.S_ISREG(st.st_mode): continue
                    fp=fingerprint(st)
                    hit=c.execute("SELECT * FROM files WHERE path=?",(rel,)).fetchone()
                    if hit and row_fingerprint(hit)==fp:
                        c.execute("UPDATE files SET seen=?,present=1,links=?,io_error=NULL WHERE id=?",(run,st.st_nlink,hit["id"]))
                        if hit["wa_hint"] is None:
                            wa,source=path_hints(rel)
                            hint="Messenger-Hinweis" if source=="messenger" else "Kamera-Dateiname/Ordner" if source=="camera_path" else "Herkunft nicht nachweisbar"
                            c.execute("UPDATE files SET wa_hint=?,origin_hint=?,origin_points=? WHERE id=?",(wa,hint,0 if source=="messenger" else .6 if source=="camera_path" else .25,hit["id"]))
                    else:
                        wa,source=path_hints(rel)
                        hint="Messenger-Hinweis" if source=="messenger" else "Kamera-Dateiname/Ordner" if source=="camera_path" else "Herkunft nicht nachweisbar"
                        c.execute("""INSERT INTO files(path,size,mtime,ctime,dev,ino,links,seen,present,wa_hint,origin_hint,origin_points)
                        VALUES (?,?,?,?,?,?,?,?,1,?,?,?) ON CONFLICT(path) DO UPDATE SET size=excluded.size,mtime=excluded.mtime,ctime=excluded.ctime,
                        dev=excluded.dev,ino=excluded.ino,links=excluded.links,seen=excluded.seen,present=1,
                        digest=NULL,phash=NULL,dhash=NULL,width=NULL,height=NULL,sharp=NULL,exposure=NULL,exif=NULL,date_taken=NULL,score=NULL,
                        visual_done=0,visual_error=NULL,io_error=NULL, blur_status=NULL,ai_quality=NULL,exif_points=NULL,
                        exif_json=NULL,quality_reason=NULL,wa_hint=excluded.wa_hint,origin_hint=excluded.origin_hint,origin_points=excluded.origin_points
                        """,(rel,*fp,st.st_nlink,run,wa,hint,0 if source=="messenger" else .6 if source=="camera_path" else .25))
                    done+=1
                except (OSError,ValueError,UnicodeError) as e:
                    issue(repr(rel),e)
                if done%500==0:
                    c.commit()
                    progress("Dateien erfassen",done,0)
        c.execute("UPDATE files SET present=0 WHERE seen<>?",(run,))
        c.commit()
        if not done:
            raise ValueError("Keine unterstützten Fotodateien/Videos gefunden. Pfad oder Rechte prüfen.")
        # Only sizes with at least two files need a full content hash.
        query="""FROM files WHERE present=1 AND digest IS NULL AND size IN
            (SELECT size FROM files WHERE present=1 GROUP BY size HAVING COUNT(*)>1)"""
        total=c.execute("SELECT COUNT(*) "+query).fetchone()[0]
        c.execute("CREATE TEMP TABLE work AS SELECT id "+query)
        def work_rows():
            last=0
            while True:
                batch=c.execute("SELECT f.* FROM work w JOIN files f ON f.id=w.id WHERE w.id>? ORDER BY w.id LIMIT 256",(last,)).fetchall()
                if not batch: return
                yield from batch
                last=batch[-1]["id"]
        c.execute("CREATE UNIQUE INDEX work_idx ON work(id)")
        for i,r in enumerate(work_rows(),1):
            if cancelled(): raise InterruptedError()
            try:
                digest=hash_file(stable_file(root,r),row_fingerprint(r),cancelled)
                c.execute("UPDATE files SET digest=? WHERE id=?",(digest,r["id"]))
            except InterruptedError: raise
            except (OSError,ValueError) as e:
                c.execute("UPDATE files SET io_error=? WHERE id=?",(str(e)[:500],r["id"]))
                issue(r["path"],e)
            if i%50==0:
                c.commit()
            progress("Identische Dateien prüfen",i,total)
        c.commit()
        progress("Identische Dateien prüfen",total,total)
        # Process visual data one at a time; successful analysis cached by fingerprint.
        # Intentionally retry earlier decode failures on later scans.
        visual_where="present=1 AND visual_done=0"
        if model_info()["available"]:
            # Retry a missing score on a later scan without discarding other cached results.
            visual_where="present=1 AND (visual_done=0 OR (ai_quality IS NULL AND phash IS NOT NULL AND min(width,height)>=64))"
        total=c.execute("SELECT COUNT(*) FROM files WHERE "+visual_where).fetchone()[0]
        c.execute("DELETE FROM work")
        c.execute("INSERT INTO work SELECT id FROM files WHERE "+visual_where)
        for i,r in enumerate(work_rows(),1):
            if cancelled(): raise InterruptedError()
            if Path(r["path"]).suffix.lower() in IMAGE_EXTS:
                try:
                    result=analyze(stable_file(root,r),row_fingerprint(r),r["path"])
                    c.execute("""UPDATE files SET phash=?,dhash=?,width=?,height=?,sharp=?,exposure=?,exif=?,date_taken=?,score=?,
                         blur_status=?,ai_quality=?,exif_points=?,exif_json=?,wa_hint=?,origin_hint=?,origin_points=?,quality_reason=?,
                         visual_done=1,visual_error=NULL WHERE id=?""",(*result,r["id"]))
                    if model_info()["available"] and result[10] is None and min(result[2],result[3])>=64:
                        issue(r["path"],"KI-Bewertung nicht verfügbar; technische Bewertungsmerkmale wurden trotzdem gespeichert.")
                except (Exception,) as e:
                    if isinstance(e, (MemoryError,InterruptedError)): raise
                    reason="Bild überschreitet 150 Megapixel; nur Bytevergleich." if isinstance(e,(Image.DecompressionBombWarning,Image.DecompressionBombError)) else str(e)
                    c.execute("UPDATE files SET visual_error=? WHERE id=?",(reason[:500],r["id"]))
                    issue(r["path"],"Bildanalyse: "+reason)
            else:
                c.execute("UPDATE files SET visual_done=1 WHERE id=?",(r["id"],))
            if i%50==0: c.commit()
            progress("Bildqualität, KI und EXIF",i,total)
        c.commit()
        progress("Bildqualität, KI und EXIF",total,total)
        if cancelled(): raise InterruptedError()
        # Replace results transactionally only once the scan reaches grouping.
        c.execute("DELETE FROM members")
        c.execute("DELETE FROM groups")
        digests=c.execute("""SELECT digest FROM files WHERE present=1 AND digest IS NOT NULL AND io_error IS NULL
                             GROUP BY digest,size HAVING COUNT(*)>1""")
        for j, d in enumerate(digests):
            if cancelled(): raise InterruptedError()
            group=list(c.execute("SELECT * FROM files WHERE present=1 AND digest=? AND io_error IS NULL",(d[0],)))
            group.sort(key=lambda r:choose_key(r,exact=True))
            write_group(c,"exact",group[0],[(r,0) for r in group[1:]])
        rows=list(c.execute("SELECT * FROM files WHERE present=1 AND phash IS NOT NULL AND io_error IS NULL AND width>0 AND height>0"))
        for keeper,cands in visual_groups(rows,threshold,cancelled,lambda a,b:progress("Ähnliche Fotos gruppieren",a,b)):
            write_group(c,"similar",keeper,cands)
        if cancelled(): raise InterruptedError()
        set_meta(c,"generation",uuid.uuid4().hex)
        set_meta(c,"ready","1")
        set_meta(c,"last_scan",time.strftime("%Y-%m-%d %H:%M:%S"))
        set_meta(c,"threshold",threshold)
        c.commit()
    except BaseException:
        c.rollback()
        # Keep valid cache commits, but never offer partial group results.
        set_meta(c,"ready","0")
        c.commit()
        raise
    finally:
        c.close()
