"""Tiny quarantine worker with local Unix IPC. No arbitrary commands or paths."""
import json
import logging
import os
import socket
import socketserver
import signal
import threading
from pathlib import Path
from core import connect,init_db,meta
from mutations import validate_roots,move_item,restore_item,delete_item,recover_pending

SOCKET_NAME="quarantine.sock"
LOG=logging.getLogger("fotoarchiv.quarantine")

def dispatch(db,root,quarantine,req):
    action=req.get("action")
    descriptions={"prepare":"Vorbereitung","move":"Verschiebung","restore":"Wiederherstellung","delete":"Endgültiges Löschen"}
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
    if action=="delete":
        delete_item(db,root,quarantine,str(req["id"]))
        return {"ok":True}
    raise ValueError("Unzulässige Aktion.")

def serve(data,root,quarantine,on_ready=None):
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
        LOG.info("Quarantänedienst bereit (lokaler Unix-Socket, kein eigener Netzwerk-Port).")
        if on_ready is not None:on_ready()
        stop_heartbeat=threading.Event()
        def heartbeat():
            while not stop_heartbeat.wait(60):
                LOG.info("Lebenszeichen: Quarantänedienst aktiv.")
        thread=threading.Thread(target=heartbeat,name="protocol-heartbeat",daemon=True)
        thread.start()
        # Graceful stop: finish the current journalled request before closing.
        # socketserver.shutdown() must be invoked from a separate thread.
        stopping=threading.Event()
        previous={}
        def request_stop(*_):
            if not stopping.is_set():
                stopping.set()
                threading.Thread(target=server.shutdown,daemon=True).start()
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGTERM,signal.SIGINT):
                previous[sig]=signal.signal(sig,request_stop)
        try:
            server.serve_forever()
        finally:
            for sig,handler in previous.items():signal.signal(sig,handler)
            stop_heartbeat.set()
            thread.join(timeout=2)
            try:path.unlink()
            except FileNotFoundError:pass

# Production single-container IPC: an anonymous AF_UNIX socketpair inherited
# from PID 1. No filesystem endpoint and no unrelated process can reconnect.
_channel=None
_channel_reader=None
_channel_lock=threading.Lock()
_channel_configured=False

def configure_channel(sock):
    global _channel,_channel_reader,_channel_configured
    if _channel_configured:raise RuntimeError("Interner Kanal bereits konfiguriert.")
    _channel=sock
    _channel_reader=sock.makefile("rb")
    _channel_configured=True

def _close_channel():
    global _channel,_channel_reader
    if _channel_reader is not None:
        _channel_reader.close()
        _channel_reader=None
    if _channel is not None:
        _channel.close()
        _channel=None

def call_channel(action,**kw):
    # Local validation must not break an otherwise healthy channel.
    try:req=json.dumps({"action":action,**kw},ensure_ascii=False).encode()+b"\n"
    except (TypeError,ValueError,UnicodeError) as exc:raise ValueError("Ungültige Quarantäneanfrage.") from exc
    if len(req)>8192:raise ValueError("Anfrage zu groß.")
    timeout=3 if action in ("ping","status") else 40
    if not _channel_lock.acquire(timeout=timeout):
        raise RuntimeError("Quarantänedienst bearbeitet bereits einen Vorgang.")
    try:
        if _channel is None:raise RuntimeError("Interner Quarantänedienst nicht erreichbar.")
        try:
            _channel.settimeout(timeout)
            _channel.sendall(req)
            raw=_channel_reader.readline(8193)
            if not raw or len(raw)>8192 or not raw.endswith(b"\n"):
                raise OSError("Unvollständige Antwort.")
            result=json.loads(raw)
            if not isinstance(result,dict) or not isinstance(result.get("ok"),bool):
                raise ValueError("Unzulässige Antwort.")
        except (OSError,ValueError) as exc:
            # Never reuse a possibly desynchronized stream or retry a mutation.
            _close_channel()
            raise RuntimeError("Interne Quarantänekommunikation unterbrochen; Containerzustand prüfen.") from exc
        if not result["ok"]:raise ValueError(result.get("error","Quarantänefehler."))
        return result
    finally:
        _channel_lock.release()

def serve_channel(data,root,quarantine,sock,on_ready=None):
    """Serial request processing through inherited, private socketpair."""
    db=data/"index.sqlite3"
    init_db(db)
    if quarantine.is_dir() and not quarantine.is_symlink():recover_pending(db,root,quarantine)
    stopping=threading.Event()
    previous={}
    def request_stop(*_):
        if not stopping.is_set():
            stopping.set()
            # Wake an idle read without interrupting an in-progress journalled move.
            try:sock.shutdown(socket.SHUT_RD)
            except OSError:pass
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM,signal.SIGINT):
            previous[sig]=signal.signal(sig,request_stop)
    def heartbeat():
        while not stopping.wait(60):
            LOG.info("Lebenszeichen: Quarantänedienst aktiv.")
    thread=threading.Thread(target=heartbeat,name="protocol-heartbeat",daemon=True)
    thread.start()
    try:
        with sock,sock.makefile("rb") as reader:
            LOG.info("Quarantänedienst bereit (privates Unix-Socketpaar; kein eigener Netzwerk-Port).")
            if on_ready is not None:on_ready()
            while not stopping.is_set():
                sock.settimeout(None)
                raw=reader.readline(8193)
                if not raw:break
                if len(raw)>8192 or not raw.endswith(b"\n"):break
                try:response=dispatch(db,root,quarantine,json.loads(raw))
                except Exception as exc:response={"ok":False,"error":str(exc)[:800]}
                sock.settimeout(45)
                sock.sendall(json.dumps(response,ensure_ascii=False).encode()+b"\n")
    finally:
        stopping.set()
        for sig,handler in previous.items():signal.signal(sig,handler)
        thread.join(timeout=2)

def call(data,action,**kw):
    if _channel_configured:return call_channel(action,**kw)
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
