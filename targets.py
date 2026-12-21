"""Only directories inside the mounted photo library may be selected."""
import json
import os
import stat
from pathlib import Path
from core import EXCLUDED,meta

def folder(root,rel):
    if not isinstance(rel,str) or len(rel)>2048 or "\x00" in rel or "\\" in rel:
        raise ValueError("Ungültiger Ordner.")
    if rel in ("","."): return root
    parts=rel.split("/")
    if any(not p or p in (".","..") or p.startswith(".") or p.casefold() in EXCLUDED for p in parts):
        raise ValueError("Ordner nicht zulässig.")
    dest=root
    for part in parts:
        dest=dest/part
        st=dest.lstat()
        if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
            raise ValueError("Nur echte Ordner innerhalb des Fotoarchivs zulässig.")
    if not os.access(dest,os.R_OK|os.X_OK): raise ValueError("Ordner nicht lesbar.")
    return dest

def normalize(root,items):
    if not items or len(items)>100: raise ValueError("Bitte 1 bis 100 Scanordner wählen.")
    results=[]
    for rel in items:
        path=folder(root,rel)
        rel=str(path.relative_to(root))
        rel="" if rel=="." else rel
        if rel not in results: results.append(rel)
    if "" in results and len(results)>1:
        raise ValueError("Gesamtes Archiv oder einzelne Scanordner wählen, nicht beides.")
    results.sort(key=lambda s:(s.count("/")+(1 if s else 0),s.casefold(),s))
    out=[]
    for rel in results:
        if not any(not p or rel==p or rel.startswith(p+"/") for p in out): out.append(rel)
    return out

def selected(c):
    return json.loads(meta(c,"scan_targets",'[""]'))

def list_folders(root,rel):
    path=folder(root,rel)
    res=[]
    with os.scandir(path) as entries:
        for e in entries:
            if e.name.startswith(".") or e.name.casefold() in EXCLUDED or not e.is_dir(follow_symlinks=False): continue
            res.append({"name":e.name,"path":str(Path(e.path).relative_to(root))})
    res.sort(key=lambda x:x["name"].casefold())
    return res
