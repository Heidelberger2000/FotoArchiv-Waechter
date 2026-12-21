"""Signed application updates only. Docker image, worker, dependencies remain immutable."""
import hashlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
import uuid
from pathlib import Path
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from cryptography.exceptions import InvalidSignature

BASE_VERSION="1.0"
ABI=100
MAX_BYTES=12*1024*1024
BASE=Path(__file__).resolve().parent
PUBLIC_KEY=BASE/"update_public.pem"
FILES={"app.py","accounts.py","targets.py","static/index.html","static/app.js","static/style.css",
       "static/login.html","static/login.js","static/login.css","static/admin.html","static/admin.js","static/admin.css","static/theme.js"}
def version_tuple(v):
    if not isinstance(v,str) or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}(?:\.[0-9]{1,3})?",v):
        raise ValueError("Ungültige Versionsnummer.")
    a=list(map(int,v.split(".")))
    return tuple(a+[0]*(3-len(a)))

def verify_manifest(raw,sig,public_key=PUBLIC_KEY):
    try:
        load_pem_public_key(public_key.read_bytes()).verify(sig,raw)
    except (InvalidSignature,ValueError,TypeError) as e:
        raise ValueError("Update-Signatur ungültig. Nur offiziell signierte Updates sind zulässig.") from e
    m=json.loads(raw)
    if m.get("abi")!=ABI or set(m.get("files",{}))!=FILES:
        raise ValueError("Update ist nicht mit der installierten Containerbasis kompatibel.")
    version_tuple(m.get("version"))
    return m

def pointer(data):
    p=data/"active-release-neu-v1.json"
    if not p.exists(): return {"active":BASE_VERSION,"previous":None}
    if p.is_symlink() or p.stat().st_size>8192: raise ValueError("Ungültiger Update-Zeiger.")
    r=json.loads(p.read_bytes())
    if not isinstance(r,dict): raise ValueError("Ungültiger Update-Zeiger.")
    version_tuple(r["active"])
    if r.get("previous"): version_tuple(r["previous"])
    return r

def write_pointer(data,r):
    p=data/"active-release-neu-v1.json.tmp"
    with p.open("w") as f:
        json.dump(r,f);f.flush();os.fsync(f.fileno())
    p.replace(data/"active-release-neu-v1.json")

def verified_release(data,v,public_key=PUBLIC_KEY):
    version_tuple(v)
    if v==BASE_VERSION: return BASE
    if version_tuple(v)<version_tuple(BASE_VERSION): raise ValueError("Update älter als Containerbasis.")
    d=data/"releases-neu-v1"/v
    if d.is_symlink() or not d.is_dir() or d.parent.is_symlink():
        raise ValueError("Ungültiges Update-Verzeichnis.")
    allowed=FILES|{"manifest.json","manifest.sig"}
    allowed_dirs={str(Path(n).parent) for n in FILES if str(Path(n).parent)!="."}
    for path in d.rglob("*"):
        rel=path.relative_to(d).as_posix()
        if path.is_symlink() or (path.is_dir() and rel not in allowed_dirs) or (not path.is_dir() and (rel not in allowed or not path.is_file())):
            raise ValueError("Unsignierte Datei oder unerwartetes Verzeichnis: "+rel)
    raw=(d/"manifest.json").read_bytes()
    sig=(d/"manifest.sig").read_bytes()
    m=verify_manifest(raw,sig,public_key)
    if m["version"]!=v: raise ValueError("Versionskonflikt.")
    for name,digest in m["files"].items():
        p=d/name
        if p.is_symlink() or not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:
            raise ValueError("Update-Datei beschädigt: "+name)
    return d

def install(data,content,public_key=PUBLIC_KEY):
    if len(content)>MAX_BYTES: raise ValueError("Update-Datei zu groß (maximal 12 MB).")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            infos=z.infolist()
            names=[i.filename for i in infos]
            expected=FILES|{"manifest.json","manifest.sig"}
            if len(names)!=len(expected) or set(names)!=expected or sum(i.file_size for i in infos)>MAX_BYTES:
                raise ValueError("Unzulässige oder fehlende Update-Dateien.")
            for i in infos:
                if stat.S_ISLNK(i.external_attr>>16) or i.file_size>4*1024*1024:
                    raise ValueError("Unzulässige Update-Datei.")
            raw=z.read("manifest.json");sig=z.read("manifest.sig")
            m=verify_manifest(raw,sig,public_key)
            # Validate uploaded payload even if the same signed release is retained.
            for n,digest in m["files"].items():
                if hashlib.sha256(z.read(n)).hexdigest()!=digest:
                    raise ValueError("Datei-Prüfsumme ungültig: "+n)
            p=pointer(data);v=m["version"]
            if version_tuple(v)<=version_tuple(p["active"]):
                raise ValueError("Update muss neuer als die aktive Version sein.")
            releases=data/"releases-neu-v1";releases.mkdir(exist_ok=True)
            dest=releases/v
            if dest.exists():
                verified_release(data,v,public_key)
                if (dest/"manifest.json").read_bytes()!=raw:
                    raise ValueError("Derselbe Versionsname ist bereits belegt.")
            else:
                stage=Path(tempfile.mkdtemp(prefix=".stage-",dir=releases))
                try:
                    for n,digest in m["files"].items():
                        content=z.read(n)
                        if hashlib.sha256(content).hexdigest()!=digest: raise ValueError("Datei-Prüfsumme ungültig: "+n)
                        path=stage/n;path.parent.mkdir(exist_ok=True);path.write_bytes(content)
                        if n.endswith(".py"): compile(content,n,"exec")
                    (stage/"manifest.json").write_bytes(raw);(stage/"manifest.sig").write_bytes(sig)
                    stage.rename(dest)
                finally:
                    if stage.exists(): shutil.rmtree(stage)
            write_pointer(data,{"active":v,"previous":p["active"]})
            return v
    except (zipfile.BadZipFile,RuntimeError,KeyError,UnicodeError,SyntaxError) as e:
        raise ValueError("Ungültiges Update-Paket.") from e

def rollback(data,public_key=PUBLIC_KEY):
    p=pointer(data)
    if not p.get("previous"): raise ValueError("Keine vorherige Version verfügbar.")
    verified_release(data,p["previous"],public_key)
    write_pointer(data,{"active":p["previous"],"previous":p["active"]})
    return p["previous"]

def select(data):
    try:
        p=pointer(data)
        if version_tuple(p["active"])<version_tuple(BASE_VERSION):
            raise ValueError("Frühere Containerbasis: Update-Zeiger wird archiviert.")
    except (OSError,ValueError,TypeError,KeyError) as e:
        print("Update-Zeiger ungültig oder veraltet; Basis wird aktiviert:",e,flush=True)
        old=data/"active-release-neu-v1.json"
        if old.exists() or old.is_symlink():
            old.rename(data/("active-release-neu-v1.archived-"+uuid.uuid4().hex+".json"))
        write_pointer(data,{"active":BASE_VERSION,"previous":None})
        return BASE,BASE_VERSION
    try: return verified_release(data,p["active"]),p["active"]
    except Exception as e:
        print("Update konnte nicht verifiziert werden, Rückkehr zur vorherigen Version:",e,flush=True)
        try:
            v=rollback(data);return verified_release(data,v),v
        except Exception:
            write_pointer(data,{"active":BASE_VERSION,"previous":None})
            return BASE,BASE_VERSION
