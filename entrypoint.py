"""Discover archive owner, initialize dedicated data directory, then drop privileges."""
import os
import logging
import time
from pathlib import Path
import sys

LOG=logging.getLogger("fotoarchiv.start")

def configure_logging():
    from protocol import configure_console
    configure_console()

def abort(message):
    LOG.error("%s",message)
    raise SystemExit(1)

def main():
    configure_logging()
    worker_mode=len(sys.argv)>1 and sys.argv[1]=="quarantine"
    LOG.info("FotoArchiv Wächter 2.0: START (STDOUT); Dienst=%s",
             "Quarantäne" if worker_mode else "Web/Scan")
    print("FotoArchiv Wächter 2.0: START (STDERR).",file=sys.stderr,flush=True)
    root=Path(os.environ.get("PHOTO_ROOT","/photos"))
    data=Path(os.environ.get("DATA_ROOT","/data"))
    # The worker may not traverse a private DSM home before dropping privileges.
    # A directly mounted read-only Photos reference supplies the same owner.
    reference=Path(os.environ.get("OWNER_REFERENCE",str(root)))
    if not reference.is_dir():
        abort("Foto-Referenz fehlt. Bitte Einbindung in docker-compose.yml prüfen.")
    owner=reference.stat()
    uid=int(os.environ.get("RUN_UID") or owner.st_uid)
    gid=int(os.environ.get("RUN_GID") or owner.st_gid)
    if uid==0 or gid==0:
        abort("Fotoordner gehört root bzw. root-Gruppe. RUN_UID und RUN_GID des DSM-Benutzers explizit setzen (nicht 0).")
    if os.getuid()==0:
        # Only the dedicated data directory, never the photo archive.
        data.mkdir(parents=True,exist_ok=True)
        os.chown(data,uid,gid)
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
    if os.getuid()!=uid or os.getgid()!=gid:
        abort("Falsche Benutzerkennung für Fotoarchiv.")
    run_service(worker_mode,root,data,Path(os.environ["QUARANTINE_ROOT"]) if worker_mode else None)

def run_service(worker_mode,root,data,quarantine=None,before_web_start=None,on_worker_ready=None,channel=None):
    """Run one already-unprivileged service. Supervisor controls the identity and gate."""
    configure_logging()
    os.umask(0o077)
    data.chmod(0o700)
    from protocol import enable_file_logging
    enable_file_logging(data,"quarantine" if worker_mode else "web")
    LOG.info("FotoArchiv Wächter 2.0: Initialisierung.")
    if not root.is_dir() or not os.access(root,os.R_OK|os.X_OK):
        abort("Fotoordner ist nicht lesbar. Bitte DSM-Rechte oder RUN_UID/RUN_GID prüfen.")
    LOG.info("FotoArchiv läuft als UID=%s, GID=%s (kein root); Fotoordner erreichbar.",os.getuid(),os.getgid())
    if worker_mode:
        from quarantine_service import serve,serve_channel
        if channel is not None:serve_channel(data,root,quarantine,channel,on_ready=on_worker_ready)
        else:serve(data,root,quarantine,on_ready=on_worker_ready)
        return
    if channel is not None:
        from quarantine_service import configure_channel
        configure_channel(channel)
    from update_manager import select, BASE_VERSION
    release,version=select(data)
    LOG.info("Aktive Version=%s; Anwendung wird initialisiert.",version)
    os.environ["FOTO_ACTIVE_VERSION"]=version
    os.environ["FOTO_RESTART_ENABLED"]="1"
    if str(release)!=str(Path(__file__).resolve().parent):
        sys.path.insert(0,str(release))
    # Fall back to the built-in version if an update cannot even import its application.
    try:
        import app
        application=app.create_app(root=root,data=data)
    except Exception:
        if version==BASE_VERSION: raise
        from update_manager import rollback
        try: rollback(data)
        except Exception:
            from update_manager import write_pointer
            write_pointer(data,{"active":BASE_VERSION,"previous":None})
        abort("Update-Start fehlgeschlagen; vorherige Version wird neu gestartet.")
    if before_web_start is not None:before_web_start()
    import uvicorn
    LOG.info("Webdienst startet auf Container-Port 8080.")
    uvicorn.run(application,host="0.0.0.0",port=8080,workers=1,proxy_headers=False,access_log=False)
if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        # Keep filenames, paths, credentials and exception payloads out of normal logs.
        LOG.error("Dienst fehlgeschlagen; Fehlerklasse=%s, errno=%s",
                  type(exc).__name__,getattr(exc,"errno",None))
        raise SystemExit(1) from None

