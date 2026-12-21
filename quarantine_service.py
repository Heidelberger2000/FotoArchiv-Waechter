"""Tiny, non-networked quarantine worker. No arbitrary commands or paths."""
import json
import logging
import os
import socket
import socketserver
import threading
from pathlib import Path
from core import connect,init_db,meta
from mutations import validate_roots,move_item,restore_item,recover_pending

SOCKET_NAME="quarantine-neu-v10.sock"
LOG=logging.getLogger("fotoarchiv.quarantine")

def dispatch(db,root,quarantine,req):
    action=req.get("action")
    descriptions={"prepare":"Vorbereitung","move":"Verschiebung","restore":"Wiederherstellung"}
    if isinstance(action,str) and action in descriptions:
        name=descriptions[action]
        LOG.info("Quarantäne: %s gestartet.",name)
        try:
            result=_dispatch(db,root,quarantine,req)
        except Exception as exc:
            LOG.warning("Quarantäne: %s fehlgeschlagen; Fehlerklasse=%s, errno=%s.",
                        name,type(exc).__name__,getattr(exc,"errno",None))
            raise
        LOG.info("Quarantäne: %s erfolgreich.",name)
        return result
    return _dispatch(db,root,quarantine,req)

def _dispatch(db,root,quarantine,req):
    action=req.get("action")
    if action=="ping":
        with connect(db) as c: c.execute("SELECT 1 FROM meta LIMIT 1").fetchone()
        if not root.is_dir(): raise ValueError("Fotoordner nicht erreichbar.")
        return {"ok":True}
    if action=="prepare":
        if quarantine.is_symlink(): raise ValueError("Quarantäne darf kein Link sein.")
        quarantine.mkdir(mode=0o700,exist_ok=True)
        validate_roots(root,quarantine)
        recover_pending(db,root,quarantine)
        return {"ok":True}
    if action=="status":
        validate_roots(root,quarantine)
        return {"ok":True}
    with connect(db) as c:
        if meta(c,"mode","readonly")!="quarantine": raise ValueError("Nur-Lese-Modus.")
    if action=="move":
        return {"ok":True,"id":move_item(db,root,quarantine,int(req["group_id"]),int(req["file_id"]),req.get("generation"))}
    if action=="restore":
        restore_item(db,root,quarantine,str(req["id"]))
        return {"ok":True}
    raise ValueError("Unzulässige Aktion.")

def serve(data,root,quarantine):
    db=data/"index.sqlite3"
    init_db(db)
    if quarantine.is_dir() and not quarantine.is_symlink():
        recover_pending(db,root,quarantine)
    path=data/SOCKET_NAME
    if path.exists():
        if not path.is_socket(): raise RuntimeError("Unerwartete Datei am Socket-Pfad.")
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as probe:
                probe.settimeout(1)
                probe.connect(str(path))
            raise RuntimeError("Quarantänedienst läuft bereits.")
        except ConnectionRefusedError:
            path.unlink()
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(10)
            try:
                line=self.rfile.readline(8193)
                if len(line)>8192: raise ValueError("Anfrage zu groß.")
                response=dispatch(db,root,quarantine,json.loads(line))
            except Exception as e:
                response={"ok":False,"error":str(e)[:800]}
            self.wfile.write(json.dumps(response).encode()+b"\n")
    with socketserver.UnixStreamServer(str(path),Handler) as server:
        path.chmod(0o600)
        LOG.info("Quarantänedienst bereit (netzwerkisoliert; lokaler Socket).")
        stop_heartbeat=threading.Event()
        def heartbeat():
            while not stop_heartbeat.wait(60):
                LOG.info("Lebenszeichen: Quarantänedienst aktiv.")
        thread=threading.Thread(target=heartbeat,name="protocol-heartbeat",daemon=True)
        thread.start()
        try:
            server.serve_forever()
        finally:
            stop_heartbeat.set()
            thread.join(timeout=2)

def call(data,action,**kw):
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
            s.settimeout(3 if action in ("ping","status") else 40)
            s.connect(str(data/SOCKET_NAME))
            s.sendall(json.dumps({"action":action,**kw}).encode()+b"\n")
            with s.makefile("rb") as f: r=json.loads(f.readline(8193))
    except (OSError,ValueError) as e:
        raise RuntimeError("Quarantänedienst nicht erreichbar. Container Manager prüfen.") from e
    if not r.get("ok"): raise ValueError(r.get("error","Quarantänefehler."))
    return r
