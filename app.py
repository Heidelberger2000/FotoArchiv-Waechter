"""Authenticated, LAN-only FastAPI application."""
from collections import deque
import secrets
import csv
import json
import signal
import sqlite3
import io
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, Response, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from PIL import Image, ImageOps
from core import connect, init_db, meta, scan, stable_file, fingerprint, row_fingerprint, HEIF_AVAILABLE, set_meta, MAX_PHOTO_PIXELS
from photo_quality import model_info, exif_details, relative_copy_hint
from mutations import move_item, restore_item, recover_pending, validate_roots
import accounts
import targets
import quarantine_service
import update_manager
import protocol

STATIC=Path(__file__).parent/"static"
APP_VERSION=os.environ.get("FOTO_ACTIVE_VERSION","2.1")
LOG=logging.getLogger("fotoarchiv.web")
SCAN_LOG_INTERVAL=30.0
HEARTBEAT_INTERVAL=60.0

class LoginOptions(BaseModel):
    username:str=Field(max_length=256)
    password:str=Field(max_length=4096)

class ScanOptions(BaseModel):
    threshold:int=6

class MoveOptions(BaseModel):
    group_id:int
    file_id:int
    generation:str|None=Field(default=None,max_length=64)
    confirm:bool=False

class Confirm(BaseModel):
    confirm:bool=False

class PasswordOptions(BaseModel):
    current:str=Field(max_length=256)
    new:str=Field(max_length=256)

class UserOptions(BaseModel):
    username:str=Field(max_length=48)
    password:str=Field(max_length=256)
    role:str=Field(max_length=16)

class EditUser(BaseModel):
    role:str
    active:bool
    reset_password:str|None=Field(default=None,max_length=256)

class TargetsOptions(BaseModel):
    paths:list[str]=Field(min_length=1,max_length=100)

class ModeOptions(BaseModel):
    mode:str
    password:str=Field(max_length=256)
    confirm:bool=False
    backup_confirmed:bool=False

def create_app(root=None,data=None,password=None,quarantine=None,allow_moves=None,username=None):
    root=Path(root or os.environ.get("PHOTO_ROOT","/photos"))
    data=Path(data or os.environ.get("DATA_ROOT","/data"))
    # Explicit password/allow_moves arguments are available only for local tests;
    # deployed containers start with admin/admin (change enforced) and use the persisted mode.
    local_test=password is not None
    quarantine=Path(quarantine) if quarantine else None
    data.mkdir(parents=True,exist_ok=True)
    db=data/"index.sqlite3"
    init_db(db)
    accounts.init_accounts(db,username or ("foto" if local_test else "admin"),
                          password if local_test else None,not local_test)
    if not local_test:
        with connect(db) as c:
            if meta(c,"single_1_1_initialized")!="1":
                set_meta(c,"mode","readonly")
                set_meta(c,"ready","0")
                set_meta(c,"single_1_1_initialized","1")
            elif os.environ.get("FOTO_SINGLE_CONTAINER")=="1":
                set_meta(c,"mode","readonly")
    if local_test and allow_moves is not None:
        with connect(db) as c: set_meta(c,"mode","quarantine" if allow_moves else "readonly")
    if local_test and quarantine: recover_pending(db,root,quarantine)
    dummy_hash=accounts.password_hash(secrets.token_urlsafe(24))
    with connect(db) as c:
        initial_mode=meta(c,"mode","readonly")
        initial_ready=meta(c,"ready")=="1"
    LOG.info("Anwendung bereit: Version=%s, Modus=%s, Index bereit=%s, HEIF=%s, BRISQUE=%s",
             APP_VERSION,initial_mode,initial_ready,HEIF_AVAILABLE,model_info()["available"])
    if (data/accounts.BOOTSTRAP_FILE).is_file():
        LOG.info("Initialpasswort-Datei vorhanden: data/initial-admin-password.txt (Inhalt wird nicht protokolliert).")

    def mode():
        with connect(db) as c: return meta(c,"mode","readonly")

    def worker(action,**kw):
        if local_test and quarantine:
            return quarantine_service.dispatch(db,root,quarantine,{"action":action,**kw})
        return quarantine_service.call(data,action,**kw)

    @asynccontextmanager
    async def lifespan(application):
        stop_heartbeat=threading.Event()
        def heartbeat():
            while not stop_heartbeat.wait(HEARTBEAT_INTERVAL):
                with state_lock:
                    running=state["running"]
                    done=state["done"]
                    total=state["total"]
                if running:
                    LOG.info("Lebenszeichen: Scan läuft; Fortschritt=%s/%s.",done,total)
                else:
                    LOG.info("Lebenszeichen: Webdienst aktiv; kein Scan läuft.")
        thread=threading.Thread(target=heartbeat,name="protocol-heartbeat",daemon=True)
        thread.start()
        LOG.info("Webdienst bereit; regelmäßige Lebenszeichen aktiv.")
        try:
            yield
        finally:
            stop_heartbeat.set()
            thread.join(timeout=2)
            LOG.info("Webdienst wird beendet.")
    app=FastAPI(title="FotoArchiv Wächter",version=APP_VERSION,docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    # Opaque, server-side sessions: no credential in JS storage or the cookie.
    SESSION_COOKIE="fotoarchiv_session"
    SESSION_AGE=12*60*60
    sessions={}
    failures={}
    source_failures={}
    rate_log_last=None
    def rate_check(request,username):
        nonlocal rate_log_last
        now=time.monotonic()
        # Bounded by the short time window; successful accounts cannot erase source failures.
        for mapping in (failures,source_failures):
            for key,queue in list(mapping.items()):
                while queue and queue[0]<=now-60: queue.popleft()
                if not queue: mapping.pop(key,None)
        addr=request.client.host if request.client else "unknown"
        key=username.strip().lower()
        queues=((failures.get(key,()),8),(source_failures.get(addr,()),40))
        for queue,limit in queues:
            if len(queue)>=limit:
                wait=max(1,int(queue[0]+60-now)+1)
                if rate_log_last is None or now-rate_log_last>=60:
                    LOG.warning("Anmelde-/Bestätigungsversuch vorübergehend begrenzt.")
                    rate_log_last=now
                raise HTTPException(429,"Zu viele Versuche. Bitte warte kurz.",headers={"Retry-After":str(wait)})
        return key,addr,now
    def rate_failure(attempt):
        key,addr,now=attempt
        if len(failures)>=4096 or len(source_failures)>=4096:
            raise HTTPException(429,"Zu viele Versuche. Bitte warte kurz.")
        failures.setdefault(key,deque()).append(now)
        source_failures.setdefault(addr,deque()).append(now)
    def rate_success(attempt):
        failures.pop(attempt[0],None)
    auth_lock=threading.Lock()
    force_secure=os.environ.get("PHOTO_COOKIE_SECURE","false").lower()=="true"

    def prune_sessions(now):
        for token,deadline in list(sessions.items()):
            if deadline[2]<=now:
                sessions.pop(token,None)

    def authenticated(request):
        token=request.cookies.get(SESSION_COOKIE,"")
        if not token or len(token)>128: return None
        with auth_lock:
            session=sessions.get(token)
            if not session or session[2]<=time.monotonic():
                sessions.pop(token,None)
                return None
        user=accounts.by_id(db,session[0])
        if not user or not user["active"] or user["revision"]!=session[1]: return None
        return user

    def new_session(request,user,response):
        with auth_lock:
            now=time.monotonic()
            prune_sessions(now)
            sessions.pop(request.cookies.get(SESSION_COOKIE,""),None)
            if len(sessions)>=128: sessions.pop(min(sessions,key=lambda token:sessions[token][2]),None)
            token=secrets.token_urlsafe(32)
            sessions[token]=(user["id"],user["revision"],now+SESSION_AGE)
        response.set_cookie(SESSION_COOKIE,token,max_age=SESSION_AGE,path="/",httponly=True,
                            samesite="strict",secure=force_secure or request.url.scheme=="https")
        return response

    operation=threading.Lock()
    preview_slots=threading.BoundedSemaphore(1)
    state_lock=threading.Lock()
    cancelled=threading.Event()
    state={"running":False,"phase":"Bereit","done":0,"total":0,"error":"","cancel_requested":False}

    def update(**kw):
        with state_lock: state.update(kw)
    progress_log={"phase":None,"at":0.0,"done":None,"total":None}
    availability={"health":None,"worker":None}
    def log_availability(key,ok):
        # Healthchecks and UI polling must not flood the container log.
        with state_lock:
            previous=availability[key]
            availability[key]=ok
        name="Healthcheck" if key=="health" else "Quarantänedienst"
        if previous is not False and not ok:
            LOG.warning("%s nicht verfügbar; Zustand im Container Manager/Browser prüfen.",name)
        elif previous is False and ok:
            LOG.info("%s wieder verfügbar.",name)
    def progress(phase,done,total):
        update(phase=phase,done=done,total=total)
        now=time.monotonic()
        if (phase!=progress_log["phase"] or now-progress_log["at"]>=SCAN_LOG_INTERVAL
                or (total>0 and done>=total and (progress_log["done"],progress_log["total"])!=(done,total))):
            if total>0:
                LOG.info("Scan: %s – %s/%s",phase,done,total)
            else:
                LOG.info("Scan: %s – %s erfasst",phase,done)
            progress_log.update(phase=phase,at=now,done=done,total=total)

    @app.middleware("http")
    async def security(request:Request,call_next):
        path=request.url.path
        method=request.method
        public_asset=method in ("GET","HEAD") and path in {
            "/static/login.css","/static/login.js","/static/theme.js"
        }
        public_login=(path=="/login" and method in ("GET","HEAD")) or (path=="/api/login" and method=="POST")
        public=public_asset or public_login or (path=="/healthz" and method=="GET")
        authorized=authenticated(request)
        request.state.user=authorized
        admin_path=path=="/admin" or path.startswith("/api/admin/") or path=="/api/quarantine" or path.startswith("/api/restore/") or path.startswith("/api/delete/")
        change_allowed=path in {"/account","/api/me","/api/password","/api/logout","/login","/api/login",
                               "/static/admin.css","/static/admin.js","/static/style.css","/static/login.css","/static/login.js","/static/theme.js"}
        if not (authorized or public):
            if path in ("/","/account","/admin") and method in ("GET","HEAD"):
                response=RedirectResponse("/login",status_code=303)
            else:
                response=JSONResponse({"detail":"Bitte erneut anmelden."},401)
        elif method not in ("GET","HEAD","OPTIONS") and request.headers.get("x-foto-action")!="1":
            # Requires JS from this origin (no CORS); strict cookies add CSRF protection.
            response=JSONResponse({"detail":"Fehlender Sicherheitsschlüssel der Anfrage."},403)
        elif authorized and authorized["must_change"] and not change_allowed:
            response=RedirectResponse("/account",status_code=303) if path in ("/","/admin") else JSONResponse({"detail":"Bitte zuerst das Passwort ändern."},403)
        elif admin_path and (not authorized or authorized["role"]!="admin"):
            response=JSONResponse({"detail":"Administratorrechte erforderlich."},403)
        elif path in ("/api/scan","/api/stop") and (not authorized or authorized["role"] not in ("admin","operator")):
            response=JSONResponse({"detail":"Keine Berechtigung zum Scannen."},403)
        else:
            response=await call_next(request)
        response.headers["Cache-Control"]="no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["Content-Security-Policy"]="default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response

    @app.get("/healthz")
    def health():
        try:
            with connect(db) as c: c.execute("SELECT 1 FROM meta LIMIT 1").fetchone()
            if not root.is_dir() or not os.access(root,os.R_OK|os.X_OK):
                log_availability("health",False)
                return JSONResponse({"ok":False},503)
            log_availability("health",True)
            return {"ok":True}
        except (OSError,sqlite3.Error):
            log_availability("health",False)
            return JSONResponse({"ok":False},503)

    @app.get("/login")
    def login_page(request:Request):
        user=request.state.user
        if user:
            return RedirectResponse("/account" if user["must_change"] else "/",status_code=303)
        return FileResponse(STATIC/"login.html")

    @app.post("/api/login")
    def login(opts:LoginOptions,request:Request):
        # Serialize the expensive KDF, while limiting by account and request source.
        with auth_lock:
            attempt=rate_check(request,opts.username)
            with connect(db) as c:
                user=c.execute("SELECT * FROM users WHERE username=?",(opts.username.strip().lower(),)).fetchone()
            valid=accounts.verify(opts.password,user["password"] if user else dummy_hash)
            if not valid or not user or not user["active"]:
                rate_failure(attempt)
                LOG.warning("Anmeldung abgelehnt.")
                raise HTTPException(401,"Benutzername oder Passwort ist falsch.")
            rate_success(attempt)
        LOG.info("Anmeldung erfolgreich; Rolle=%s, Passwortwechsel erforderlich=%s.",user["role"],bool(user["must_change"]))
        response=JSONResponse({"ok":True,"must_change":bool(user["must_change"])})
        return new_session(request,user,response)

    @app.post("/api/logout")
    def logout(request:Request):
        with auth_lock:
            sessions.pop(request.cookies.get(SESSION_COOKIE,""),None)
        response=JSONResponse({"ok":True})
        LOG.info("Abmeldung erfolgreich.")
        response.delete_cookie(SESSION_COOKIE,path="/",httponly=True,samesite="strict",
                               secure=force_secure or request.url.scheme=="https")
        return response

    @app.get("/account")
    def account_page(): return FileResponse(STATIC/"admin.html")
    @app.get("/admin")
    def admin_page(): return FileResponse(STATIC/"admin.html")
    @app.get("/api/me")
    def me(request:Request):
        return {**accounts.public(request.state.user),"version":APP_VERSION}
    @app.post("/api/password")
    def change_password(opts:PasswordOptions,request:Request):
        with auth_lock:
            attempt=rate_check(request,request.state.user["username"])
            try:
                accounts.change_password(db,request.state.user["id"],opts.current,opts.new)
            except ValueError as e:
                rate_failure(attempt)
                raise HTTPException(400,str(e))
            rate_success(attempt)
        if request.state.user["username"]=="admin":
            accounts.clear_bootstrap(data)
        LOG.info("Passwort erfolgreich geändert.")
        return new_session(request,accounts.by_id(db,request.state.user["id"]),JSONResponse({"ok":True}))

    @app.get("/api/admin/users")
    def users():
        with connect(db) as c: return {"users":[accounts.public(u) for u in c.execute("SELECT * FROM users ORDER BY username")]}
    @app.post("/api/admin/users")
    def user_add(opts:UserOptions):
        try: accounts.add_user(db,opts.username,opts.password,opts.role)
        except (ValueError,sqlite3.IntegrityError) as e: raise HTTPException(400,str(e))
        LOG.info("Benutzerkonto angelegt; Rolle=%s.",opts.role)
        return {"ok":True}
    @app.post("/api/admin/users/{ident}")
    def user_edit(ident:int,opts:EditUser,request:Request):
        try: accounts.edit_user(db,ident,request.state.user["id"],opts.role,opts.active,opts.reset_password)
        except ValueError as e: raise HTTPException(400,str(e))
        LOG.info("Benutzerkonto aktualisiert; Rolle=%s, aktiv=%s.",opts.role,opts.active)
        return {"ok":True}

    @app.get("/api/admin/settings")
    def settings():
        with connect(db) as c: result={"targets":targets.selected(c),"mode":mode(),"version":APP_VERSION,"max_pixels":MAX_PHOTO_PIXELS}
        result["release"]=update_manager.pointer(data)
        try:
            worker("ping");result["worker_available"]=True
        except (OSError,ValueError,RuntimeError):
            result["worker_available"]=False
        result["update_enabled"]=os.environ.get("FOTO_RESTART_ENABLED")=="1"
        return result
    @app.get("/api/admin/protocol")
    def protocol_view(service:str="web",lines:int=Query(300,ge=1,le=1000)):
        try:
            result=protocol.read_log(data,service,tail_lines=lines)
            result.pop("text")
            return result
        except ValueError as exc:
            raise HTTPException(400,str(exc))
        except RuntimeError as exc:
            raise HTTPException(503,str(exc))

    @app.get("/api/admin/protocol/download")
    def protocol_download(service:str="web"):
        try:
            result=protocol.read_log(data,service,download=True)
        except ValueError as exc:
            raise HTTPException(400,str(exc))
        except RuntimeError as exc:
            raise HTTPException(503,str(exc))
        if not result["available"]:
            raise HTTPException(404,"Noch keine Protokolldatei vorhanden.")
        return Response(result["text"],media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition":"attachment; filename="+protocol.NAMES[service]})

    @app.post("/api/admin/protocol/test")
    def protocol_test():
        reference=secrets.token_hex(4)
        protocol.stream_test(reference)
        return {"ok":True,"reference":reference}

    @app.get("/api/admin/folders")
    def folders(path:str=""):
        try: return {"path":path,"folders":targets.list_folders(root,path)}
        except (OSError,ValueError) as e: raise HTTPException(400,str(e))
    @app.post("/api/admin/targets")
    def save_targets(opts:TargetsOptions):
        if not operation.acquire(blocking=False): raise HTTPException(409,"Zuerst laufenden Vorgang beenden.")
        try:
            paths=targets.normalize(root,opts.paths)
            with connect(db) as c:
                if paths!=targets.selected(c):
                    set_meta(c,"scan_targets",json.dumps(paths,ensure_ascii=False))
                    set_meta(c,"ready","0")
            LOG.info("Scanordner gespeichert; Anzahl=%s. Keine Pfade im Protokoll.",len(paths))
            return {"ok":True,"targets":paths}
        except (OSError,ValueError) as e: raise HTTPException(400,str(e))
        finally: operation.release()
    @app.post("/api/admin/mode")
    def save_mode(opts:ModeOptions,request:Request):
        if opts.mode not in ("readonly","quarantine") or not opts.confirm: raise HTTPException(400,"Modus und Bestätigung erforderlich.")
        if opts.mode=="quarantine" and not opts.backup_confirmed: raise HTTPException(400,"Bitte Backup und Datenverlustrisiko bestätigen.")
        with auth_lock:
            attempt=rate_check(request,request.state.user["username"])
            if not accounts.verify(opts.password,request.state.user["password"]):
                rate_failure(attempt)
                LOG.warning("Moduswechsel abgelehnt: Bestätigung fehlgeschlagen.")
                raise HTTPException(403,"Bestätigungspasswort ist falsch.")
            rate_success(attempt)
        if not operation.acquire(blocking=False): raise HTTPException(409,"Zuerst laufenden Vorgang beenden.")
        try:
            if opts.mode=="quarantine": worker("prepare")
            with connect(db) as c: set_meta(c,"mode",opts.mode)
            if opts.mode=="quarantine":
                try:
                    worker("status")
                except (OSError,ValueError,RuntimeError):
                    # A worker may have died between prepare and the committed mode.
                    with connect(db) as c: set_meta(c,"mode","readonly")
                    raise RuntimeError("Quarantänedienst nicht bereit; Nur-Lese-Modus bleibt aktiv.") from None
            LOG.info("Betriebsmodus geändert: %s.",opts.mode)
            return {"ok":True,"mode":opts.mode}
        except (OSError,ValueError,RuntimeError) as e:
            LOG.warning("Moduswechsel fehlgeschlagen; Fehlerklasse=%s.",type(e).__name__)
            raise HTTPException(409,str(e))
        finally: operation.release()

    def schedule_restart():
        if os.environ.get("FOTO_RESTART_ENABLED")=="1":
            threading.Timer(1.0,lambda:os.kill(os.getpid(),signal.SIGTERM)).start()
    @app.post("/api/admin/update")
    async def install_update(request:Request):
        if request.headers.get("content-type","").split(";")[0]!="application/zip": raise HTTPException(415,"ZIP-Update erforderlich.")
        if not operation.acquire(blocking=False): raise HTTPException(409,"Zuerst laufenden Vorgang beenden.")
        installed=False
        try:
            content=bytearray()
            async for b in request.stream():
                content.extend(b)
                if len(content)>update_manager.MAX_BYTES: raise HTTPException(413,"Update-Datei zu groß.")
            version=update_manager.install(data,bytes(content))
            installed=True
            LOG.info("Anwendungsversion %s ausgewählt; Neustart geplant.",version)
            schedule_restart()
            return {"ok":True,"version":version,"restart":os.environ.get("FOTO_RESTART_ENABLED")=="1"}
        except (OSError,ValueError,RuntimeError) as e: raise HTTPException(400,str(e))
        finally:
            if not installed or os.environ.get("FOTO_RESTART_ENABLED")!="1": operation.release()
    @app.post("/api/admin/rollback")
    def rollback_update(opts:Confirm):
        if not opts.confirm: raise HTTPException(400,"Bestätigung erforderlich.")
        if not operation.acquire(blocking=False): raise HTTPException(409,"Zuerst laufenden Vorgang beenden.")
        installed=False
        try:
            version=update_manager.rollback(data)
            installed=True
            LOG.info("Anwendungsversion %s ausgewählt; Neustart geplant.",version)
            schedule_restart()
            return {"ok":True,"version":version,"restart":os.environ.get("FOTO_RESTART_ENABLED")=="1"}
        except (OSError,ValueError,RuntimeError) as e: raise HTTPException(400,str(e))
        finally:
            if not installed or os.environ.get("FOTO_RESTART_ENABLED")!="1": operation.release()

    app.mount("/static",StaticFiles(directory=STATIC),name="static")

    @app.get("/")
    def index(): return FileResponse(STATIC/"index.html")
    @app.get("/api/status")
    def status(request:Request):
        with state_lock: result=dict(state)
        # During grouping the scan writes in WAL; old metadata is marked not ready.
        with connect(db) as c:
            c.execute("BEGIN")
            result.update(generation=meta(c,"generation"),scan_targets=targets.selected(c),ready=meta(c,"ready")=="1" and not result["running"],
                          last_scan=meta(c,"last_scan"),threshold=int(meta(c,"threshold","6")))
        active_mode=mode()
        allow_moves=active_mode=="quarantine" and request.state.user["role"]=="admin"
        result.update(mode=active_mode,role=request.state.user["role"],can_scan=request.state.user["role"] in ("admin","operator"),root_ok=root.is_dir() and os.access(root,os.R_OK|os.X_OK),
                      allow_moves=allow_moves,heif=HEIF_AVAILABLE,ai=model_info(),version=APP_VERSION)
        if allow_moves:
            try:
                worker("status")
                result["quarantine_ok"]=True
                log_availability("worker",True)
            except (ValueError,OSError,RuntimeError) as exc:
                result.update(quarantine_ok=False,quarantine_error=str(exc))
                log_availability("worker",False)
        return result

    @app.post("/api/scan")
    def start(opts:ScanOptions):
        if not 3<=opts.threshold<=10:
            raise HTTPException(400,"Ähnlichkeit muss zwischen 3 und 10 liegen.")
        if not operation.acquire(blocking=False):
            raise HTTPException(409,"Ein anderer Vorgang läuft bereits.")
        cancelled.clear()
        progress_log.update(phase=None,at=0.0,done=None,total=None)
        LOG.info("Scan gestartet; Ähnlichkeit=%s.",opts.threshold)
        update(running=True,phase="Scan wird vorbereitet",done=0,total=0,error="",cancel_requested=False)
        def run():
            started=time.monotonic()
            try:
                with connect(db) as c: selected=targets.selected(c)
                LOG.info("Scan: %s Zielordner.",len(selected))
                scan(root,db,opts.threshold,progress,cancelled.is_set,selected)
                update(phase="Scan abgeschlossen",error="")
                try:
                    with connect(db) as c:
                        count=c.execute("SELECT COUNT(*) FROM files WHERE present=1").fetchone()[0]
                        issues=c.execute("SELECT COUNT(*) FROM issues").fetchone()[0]
                    LOG.info("Scan abgeschlossen: %s Dateien, %s Scan-Hinweise, Dauer %.1f s.",count,issues,time.monotonic()-started)
                except (sqlite3.Error,OSError):
                    LOG.info("Scan abgeschlossen; Dauer %.1f s.",time.monotonic()-started)
            except InterruptedError:
                update(phase="Scan gestoppt – Cache bleibt erhalten",error="")
                LOG.info("Scan gestoppt; Cache bleibt erhalten, Dauer %.1f s.",time.monotonic()-started)
            except Exception as e:
                update(phase="Scan fehlgeschlagen",error=str(e)[:800])
                LOG.error("Scan fehlgeschlagen; Fehlerklasse=%s, errno=%s. Details in der Oberfläche.",
                          type(e).__name__,getattr(e,"errno",None))
            finally:
                update(running=False,cancel_requested=False)
                operation.release()
        threading.Thread(target=run,daemon=True,name="scan").start()
        return {"ok":True}

    @app.post("/api/stop")
    def stop():
        with state_lock:
            if not state["running"]: raise HTTPException(409,"Es läuft kein Scan.")
            state["cancel_requested"]=True
            cancelled.set()
        LOG.info("Scanabbruch angefordert.")
        return {"ok":True}

    # Only show groups if reference and at least one candidate still exist in the index.
    LIVE="""g.kind=? AND EXISTS(SELECT 1 FROM files k WHERE k.id=g.keeper AND k.present=1)
            AND EXISTS(SELECT 1 FROM members m JOIN files f ON f.id=m.file_id
              WHERE m.group_id=g.id AND m.file_id<>g.keeper AND f.present=1)"""
    def ready(c):
        if not c.in_transaction: c.execute("BEGIN")
        with state_lock:
            if state["running"]: raise HTTPException(409,"Scan läuft.")
        if meta(c,"ready")!="1": raise HTTPException(409,"Bitte zuerst vollständig scannen.")
    def public_member(r,keeper=None,generation=None):
        keys=("id","path","size","width","height","sharp","exposure","exif","date_taken","score","distance","links","visual_error",
              "blur_status","ai_quality","exif_points","wa_hint","origin_hint","quality_reason")
        present=set(r.keys())
        result={k:r[k] if k in present else None for k in keys}
        result["generation"]=generation
        result["keeper"]=bool(keeper is not None and r["id"]==keeper["id"])
        result["preview"]=r["width"] is not None and r["visual_error"] is None
        result["exif_details"]=exif_details(r)
        result["copy_hint"]=relative_copy_hint(r,keeper)
        if "comparison_group" in present:
            result["comparison_group"]=r["comparison_group"]
        return result

    def members(c,g,offset,limit):
        keeper=c.execute("SELECT * FROM files WHERE id=? AND present=1",(g["keeper"],)).fetchone()
        rows=c.execute("""SELECT f.*,m.distance FROM members m JOIN files f ON f.id=m.file_id
            WHERE m.group_id=? AND f.present=1 ORDER BY (f.id=?) DESC, m.distance, f.score DESC, f.path LIMIT ? OFFSET ?""",
            (g["id"],g["keeper"],limit,offset)).fetchall()
        return [public_member(r,keeper,meta(c,"generation")) for r in rows]

    def group_data(c,g,offset=0,limit=6):
        totals=c.execute("""SELECT COUNT(*) AS count, COALESCE(SUM(CASE WHEN f.id<>? AND f.links=1 THEN f.size ELSE 0 END),0) AS saving
            FROM members m JOIN files f ON f.id=m.file_id WHERE m.group_id=? AND f.present=1""",(g["keeper"],g["id"])).fetchone()
        return {"id":g["id"],"generation":meta(c,"generation"),"kind":g["kind"],"count":totals["count"],"saving":totals["saving"] if g["kind"]=="exact" else None,
                "potential_saving":totals["saving"],"members":members(c,g,offset,limit)}

    @app.get("/api/summary")
    def summary():
        with connect(db) as c:
            ready(c)
            counts=c.execute("""SELECT COUNT(*) AS files, COALESCE(SUM(size),0) AS bytes,
                COALESCE(SUM(CASE WHEN phash IS NOT NULL THEN 1 ELSE 0 END),0) AS images,
                COALESCE(SUM(CASE WHEN visual_error IS NOT NULL OR io_error IS NOT NULL THEN 1 ELSE 0 END),0) AS failures,
                COALESCE(SUM(CASE WHEN ai_quality IS NOT NULL THEN 1 ELSE 0 END),0) AS ai_evaluated,
                COALESCE(SUM(CASE WHEN blur_status='verdacht' THEN 1 ELSE 0 END),0) AS blurry,
                COALESCE(SUM(CASE WHEN wa_hint<>'' THEN 1 ELSE 0 END),0) AS whatsapp
                FROM files WHERE present=1""").fetchone()
            exact=c.execute("SELECT COUNT(*) FROM groups g WHERE "+LIVE,("exact",)).fetchone()[0]
            similar=c.execute("SELECT COUNT(*) FROM groups g WHERE "+LIVE,("similar",)).fetchone()[0]
            saving=c.execute("""SELECT COALESCE(SUM(f.size),0) FROM groups g JOIN members m ON m.group_id=g.id
                JOIN files f ON f.id=m.file_id WHERE """+LIVE+" AND f.id<>g.keeper AND f.present=1 AND f.links=1",("exact",)).fetchone()[0]
            # Count each file at most once; exclude current exact candidates and all live group keepers.
            # This is conditional potential, not a deletion recommendation.
            live=LIVE.replace("g.kind=? AND ","")
            extra=c.execute("""WITH live AS (SELECT g.* FROM groups g WHERE """+live+"""),
                exact_candidates AS (SELECT DISTINCT m.file_id FROM live g JOIN members m ON m.group_id=g.id
                  WHERE g.kind='exact' AND m.file_id<>g.keeper),
                similar_candidates AS (SELECT DISTINCT m.file_id FROM live g JOIN members m ON m.group_id=g.id
                  WHERE g.kind='similar' AND m.file_id<>g.keeper)
                SELECT COALESCE(SUM(f.size),0) FROM similar_candidates s JOIN files f ON f.id=s.file_id
                  WHERE f.present=1 AND f.links=1
                  AND NOT EXISTS(SELECT 1 FROM exact_candidates e WHERE e.file_id=f.id)
                  AND NOT EXISTS(SELECT 1 FROM live WHERE keeper=f.id)""").fetchone()[0]
            return dict(counts)|{"exact":exact,"similar":similar,"saving":saving,"similar_extra":extra,
                                "issues":c.execute("SELECT COUNT(*) FROM issues").fetchone()[0]}

    @app.get("/api/quality")
    def quality(kind:str="blur",q:str="",page:int=Query(1,ge=1),limit:int=Query(12,ge=1,le=24)):
        conditions={
            "blur":"f.blur_status='verdacht'",
            "soft":"f.blur_status='weich'",
            "low":"f.ai_quality IS NOT NULL AND f.ai_quality<40",
            "all":"f.phash IS NOT NULL",
            "wa":"f.wa_hint<>''",
            "copy":"""(f.wa_hint IS NULL OR f.wa_hint='') AND COALESCE(f.exif_points,0)=0
                AND max(f.width,f.height)<=2048
                AND (lower(f.path) LIKE '%.jpg' OR lower(f.path) LIKE '%.jpeg' OR lower(f.path) LIKE '%.jpe')
                AND EXISTS(SELECT 1 FROM members m JOIN groups g ON g.id=m.group_id JOIN files k ON k.id=g.keeper
                  WHERE m.file_id=f.id AND g.kind='similar' AND g.keeper<>f.id AND k.present=1
                  AND f.width*f.height<k.width*k.height*.65 AND f.size<k.size*.75)"""
        }
        if kind not in conditions: raise HTTPException(400,"Unbekannter Qualitätsfilter.")
        where="f.present=1 AND "+conditions[kind]
        params=[]
        if q:
            where+=" AND instr(lower(f.path),lower(?))>0"
            params.append(q[:300])
        with connect(db) as c:
            ready(c)
            total=c.execute("SELECT COUNT(*) FROM files f WHERE "+where,params).fetchone()[0]
            sql="""SELECT f.*, (SELECT g.id FROM members m JOIN groups g ON g.id=m.group_id
                JOIN files k ON k.id=g.keeper AND k.present=1 WHERE m.file_id=f.id AND g.keeper<>f.id
                ORDER BY CASE WHEN g.kind='similar' THEN 0 ELSE 1 END,g.id LIMIT 1) AS comparison_group
                FROM files f WHERE """+where+" ORDER BY (f.ai_quality IS NULL),f.ai_quality,f.sharp,f.path LIMIT ? OFFSET ?"
            rows=c.execute(sql,params+[limit,(page-1)*limit]).fetchall()
            items=[]
            for r in rows:
                item=public_member(r,generation=meta(c,"generation"))
                if kind=="copy":
                    item["copy_hint"]="Mögliche verkleinerte Exportkopie – WhatsApp nicht nachweisbar"
                items.append(item)
            return {"total":total,"generation":meta(c,"generation"),"items":items}

    @app.get("/api/groups")
    def groups(kind:str="exact",q:str="",page:int=Query(1,ge=1),limit:int=Query(8,ge=1,le=20),ext:str=Query("",max_length=16)):
        if kind not in ("exact","similar"): raise HTTPException(400,"Unbekannte Gruppe.")
        with connect(db) as c:
            ready(c)
            where=LIVE
            params=[kind]
            extensions=[]
            if kind=="exact":
                # Options come from every current, live exact group, not just this page.
                # Path.suffix ignores dots in directory names. SQL values are bound.
                c.create_function("foto_ext",1,lambda path:Path(path).suffix.lower(),deterministic=True)
                extensions=[r[0] for r in c.execute("""SELECT DISTINCT foto_ext(f.path) AS ext
                    FROM groups g JOIN members m ON m.group_id=g.id
                    JOIN files f ON f.id=m.file_id WHERE """+LIVE+
                    " AND f.present=1 AND foto_ext(f.path)<>'' ORDER BY ext",("exact",))]
                if ext:
                    ext=ext.lower()
                    if not ext.startswith(".") or ext not in extensions:
                        # Stale selections simply yield an empty result; never reinterpret as all files.
                        return {"total":0,"groups":[],"extensions":extensions}
                    where+=" AND EXISTS(SELECT 1 FROM members em JOIN files ef ON ef.id=em.file_id WHERE em.group_id=g.id AND ef.present=1 AND foto_ext(ef.path)=?)"
                    params.append(ext)
            elif ext:
                raise HTTPException(400,"Dateiendungsfilter nur bei identischen Dateien.")
            if q:
                where+=" AND EXISTS(SELECT 1 FROM members m JOIN files f ON f.id=m.file_id WHERE m.group_id=g.id AND f.present=1 AND instr(lower(f.path),lower(?))>0)"
                params.append(q[:300])
            total=c.execute("SELECT COUNT(*) FROM groups g WHERE "+where,params).fetchone()[0]
            result=c.execute("SELECT g.* FROM groups g WHERE "+where+" ORDER BY g.saving DESC,g.total DESC,g.id LIMIT ? OFFSET ?",params+[limit,(page-1)*limit]).fetchall()
            return {"total":total,"groups":[group_data(c,g) for g in result],"extensions":extensions}
    @app.get("/api/groups/{group_id}")
    def detail(group_id:int,offset:int=Query(0,ge=0),generation:str|None=None):
        with connect(db) as c:
            ready(c)
            if generation is not None and generation!=meta(c,"generation"):
                raise HTTPException(409,"Scanergebnisse wurden aktualisiert. Bitte Ansicht neu laden.")
            g=c.execute("SELECT * FROM groups g WHERE g.id=? AND "+LIVE.replace("g.kind=?","1=1"),(group_id,)).fetchone()
            if not g: raise HTTPException(404,"Gruppe nicht mehr vorhanden.")
            return group_data(c,g,offset,24)

    @app.get("/api/groups/{group_id}/compare/{file_id}")
    def comparison(group_id:int,file_id:int,generation:str|None=None):
        with connect(db) as c:
            ready(c)
            if generation is not None and generation!=meta(c,"generation"):
                raise HTTPException(409,"Scanergebnisse wurden aktualisiert. Bitte Ansicht neu laden.")
            g=c.execute("SELECT * FROM groups g WHERE g.id=? AND "+LIVE.replace("g.kind=?","1=1"),(group_id,)).fetchone()
            if not g or g["keeper"]==file_id:
                raise HTTPException(404,"Vergleichskandidat nicht verfügbar.")
            keeper=c.execute("""SELECT f.*,m.distance FROM members m JOIN files f ON f.id=m.file_id
              WHERE m.group_id=? AND f.id=? AND f.present=1""",(group_id,g["keeper"])).fetchone()
            candidate=c.execute("""SELECT f.*,m.distance FROM members m JOIN files f ON f.id=m.file_id
              WHERE m.group_id=? AND f.id=? AND f.present=1""",(group_id,file_id)).fetchone()
            if not keeper or not candidate: raise HTTPException(404,"Datei nicht mehr verfügbar.")
            return {"id":g["id"],"generation":meta(c,"generation"),"kind":g["kind"],"members":[public_member(keeper,keeper,meta(c,"generation")),public_member(candidate,keeper,meta(c,"generation"))]}

    @app.get("/api/preview/{file_id}")
    def preview(file_id:int,large:bool=False,generation:str|None=None):
        with connect(db) as c:
            ready(c)
            if generation is not None and generation!=meta(c,"generation"):
                raise HTTPException(409,"Scanergebnisse wurden aktualisiert.")
            row=c.execute("SELECT * FROM files WHERE id=? AND present=1 AND width IS NOT NULL",(file_id,)).fetchone()
        if not row: raise HTTPException(404,"Keine Bildvorschau.")
        try:
            path=stable_file(root,row)
            edge=1440 if large else 720
            with preview_slots, os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
                if fingerprint(os.fstat(f.fileno()))!=row_fingerprint(row):
                    raise ValueError("Datei wurde verändert")
                with Image.open(f) as im:
                    if im.width*im.height>MAX_PHOTO_PIXELS: raise ValueError("Bild überschreitet 150 Megapixel.")
                    im.draft("RGB",(edge+80,edge+80))
                    im=ImageOps.exif_transpose(im)
                    im.thumbnail((edge,edge),Image.Resampling.LANCZOS)
                    if im.mode in ("RGBA","LA") or "transparency" in im.info:
                        rgba=im.convert("RGBA")
                        bg=Image.new("RGBA",rgba.size,"white")
                        bg.alpha_composite(rgba)
                        im=bg.convert("RGB")
                    else: im=im.convert("RGB")
                    out=io.BytesIO()
                    im.save(out,"JPEG",quality=89 if large else 81)
                if fingerprint(os.fstat(f.fileno()))!=row_fingerprint(row):
                    raise ValueError("Datei wurde verändert")
            stable_file(root,row)
        except Exception:
            raise HTTPException(404,"Vorschau nicht verfügbar oder Datei geändert.")
        return Response(out.getvalue(),media_type="image/jpeg")
    @app.get("/api/issues")
    def issues(page:int=Query(1,ge=1)):
        with connect(db) as c:
            total=c.execute("SELECT COUNT(*) FROM issues").fetchone()[0]
            rows=c.execute("SELECT * FROM issues ORDER BY rowid LIMIT 100 OFFSET ?",((page-1)*100,)).fetchall()
            return {"total":total,"items":[dict(r) for r in rows]}
    def safe_csv(v):
        return "'"+v if isinstance(v,str) and (v[:1] in ("\t","\r","\n") or v.lstrip()[:1] in ("=","+","-","@")) else v
    @app.get("/api/export")
    def export():
        with connect(db) as c: ready(c)
        def generate():
            yield "\ufeff"
            with connect(db) as c:
                out=io.StringIO()
                w=csv.writer(out,delimiter=";")
                w.writerow(["Gruppe","Typ","Vorschlag","Pfad","Bytes","Breite","Höhe","pHash-Abstand","KI-Qualität / 100","Empfehlungswert / 100","Unschärfe-Hinweis","WhatsApp-Hinweis","Herkunft","EXIF-Felder","Aufnahmedatum","Kamera"])
                yield out.getvalue()
                for r in c.execute("""SELECT g.id,g.kind,g.keeper,m.distance,f.id AS file_id,f.path,f.size,f.width,f.height,f.ai_quality,f.score,f.blur_status,f.wa_hint,f.origin_hint,f.exif_points,f.date_taken,f.exif_json
                  FROM groups g JOIN members m ON m.group_id=g.id JOIN files f ON f.id=m.file_id
                  WHERE f.present=1 AND EXISTS(SELECT 1 FROM files k WHERE k.id=g.keeper AND k.present=1)
                  AND EXISTS(SELECT 1 FROM members m2 JOIN files f2 ON f2.id=m2.file_id WHERE m2.group_id=g.id AND m2.file_id<>g.keeper AND f2.present=1)
                  ORDER BY g.id,(g.keeper=f.id) DESC,f.path"""):
                    out.seek(0);out.truncate(0)
                    w.writerow([r["id"],"Identisch" if r["kind"]=="exact" else "Ähnlich","Behalten" if r["keeper"]==r["file_id"] else "Prüfen",safe_csv(r["path"]),r["size"],r["width"],r["height"],r["distance"],r["ai_quality"],r["score"],safe_csv(r["blur_status"]),safe_csv(r["wa_hint"]),safe_csv(r["origin_hint"]),r["exif_points"],safe_csv(r["date_taken"]),safe_csv(exif_details(r).get("camera"))])
                    yield out.getvalue()
        return StreamingResponse(generate(),media_type="text/csv; charset=utf-8",headers={"Content-Disposition":"attachment; filename=fotoarchiv-duplikate.csv"})
    @app.get("/api/moves")
    def history(page:int=Query(1,ge=1)):
        with connect(db) as c:
            rows=c.execute("SELECT id,original,destination,state,created,note FROM moves ORDER BY created DESC,id LIMIT 100 OFFSET ?",((page-1)*100,)).fetchall()
            ids=[r[0] for r in c.execute("SELECT id FROM moves WHERE state='quarantined' ORDER BY created,id")]
            return {"total":c.execute("SELECT COUNT(*) FROM moves").fetchone()[0],"items":[dict(r) for r in rows],"quarantined":ids}
    @app.post("/api/quarantine")
    def quarantine_action(opts:MoveOptions):
        if mode()!="quarantine": raise HTTPException(403,"Nur-Lese-Modus.")
        if not opts.confirm: raise HTTPException(400,"Bestätigung erforderlich.")
        if not operation.acquire(blocking=False): raise HTTPException(409,"Ein Vorgang läuft bereits.")
        try:
            result=worker("move",group_id=opts.group_id,file_id=opts.file_id,generation=opts.generation)
            LOG.info("Quarantäneverschiebung erfolgreich.")
            # Jede Verschiebung erzeugt eine neue Generation. Sie wird noch unter der Vorgangssperre
            # gelesen, damit eine Mehrfachauswahl verkettet fortfahren kann, ohne fremde Änderungen zu übergehen.
            try:
                with connect(db) as c: result={**result,"generation":meta(c,"generation")}
            except sqlite3.Error: pass
            return result
        except (ValueError,OSError,RuntimeError) as e:
            LOG.warning("Quarantäneverschiebung abgelehnt/fehlgeschlagen; Fehlerklasse=%s.",type(e).__name__)
            raise HTTPException(409,str(e))
        finally: operation.release()
    @app.post("/api/delete/{ident}")
    def delete_action(ident:str,opts:Confirm):
        if mode()!="quarantine": raise HTTPException(403,"Nur-Lese-Modus.")
        if not opts.confirm: raise HTTPException(400,"Bestätigung erforderlich.")
        if not operation.acquire(blocking=False): raise HTTPException(409,"Ein Vorgang läuft bereits.")
        try:
            worker("delete",id=ident)
            LOG.info("Datei aus der Quarantäne endgültig gelöscht.")
            return {"ok":True}
        except (ValueError,OSError,RuntimeError) as e:
            LOG.warning("Löschen abgelehnt/fehlgeschlagen; Fehlerklasse=%s.",type(e).__name__)
            raise HTTPException(409,str(e))
        finally: operation.release()
    @app.post("/api/restore/{ident}")
    def restore_action(ident:str,opts:Confirm):
        if mode()!="quarantine": raise HTTPException(403,"Nur-Lese-Modus.")
        if not opts.confirm: raise HTTPException(400,"Bestätigung erforderlich.")
        if not operation.acquire(blocking=False): raise HTTPException(409,"Ein Vorgang läuft bereits.")
        try:
            worker("restore",id=ident)
            LOG.info("Wiederherstellung erfolgreich.")
            return {"ok":True}
        except (ValueError,OSError,RuntimeError) as e:
            LOG.warning("Wiederherstellung abgelehnt/fehlgeschlagen; Fehlerklasse=%s.",type(e).__name__)
            raise HTTPException(409,str(e))
        finally: operation.release()
    return app
