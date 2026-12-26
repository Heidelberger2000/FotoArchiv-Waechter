"""One-container PID 1: a read-only web process and a group-gated quarantine process.

No network service or arbitrary commands run as root. No mount namespace manipulation.
Both children and the supervisor drop privileges permanently. A fixed *supplementary*
group grants only the quarantine process traversal of the private writable bind mount.
On an incompatible host, checks fail closed rather than exposing the writable path.
"""
import ctypes
import logging
import os
from pathlib import Path
import select
import signal
import socket
import stat
import time

from entrypoint import configure_logging,run_service

LOG=logging.getLogger("fotoarchiv.supervisor")
GATE_GID=60000
GATE=Path("/quarantine-private")
PHOTO_READ=Path("/photos")
DATA=Path("/data")
HOME_WRITE=GATE/"homearchive"
PHOTO_WRITE=HOME_WRITE/"Photos"
QUARANTINE=HOME_WRITE/"FotoArchiv-Quarantaene-V3"
START_TIMEOUT=75
STOP_TIMEOUT=45

def fail(message):
    raise RuntimeError(message)

def identity(reference=PHOTO_READ):
    owner=reference.stat()
    uid=int(os.environ.get("RUN_UID") or owner.st_uid)
    gid=int(os.environ.get("RUN_GID") or owner.st_gid)
    if not 0<uid<2**31 or not 0<gid<2**31 or gid==GATE_GID:
        fail("RUN_UID/RUN_GID müssen Nicht-root sein; GID 60000 ist intern reserviert.")
    return uid,gid

def verify_gate(gate=GATE):
    s=gate.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_gid!=GATE_GID or stat.S_IMODE(s.st_mode)!=0o710:
        fail("Schreibpfad-Schutz fehlt oder hat falsche Rechte; Start verweigert.")

def prctl(option,arg=0):
    libc=ctypes.CDLL(None,use_errno=True)
    fn=libc.prctl
    fn.argtypes=[ctypes.c_int,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong]
    fn.restype=ctypes.c_int
    result=fn(option,arg,0,0,0)
    if result<0:raise OSError(ctypes.get_errno(),"prctl-Sicherheitsprüfung fehlgeschlagen")
    return result

def drop_privileges(uid,gid,worker=False):
    """Do not exec after setting dumpability; exec can reset this protection."""
    groups=[GATE_GID] if worker else []
    os.setgroups(groups)
    os.setgid(gid)
    os.setuid(uid)
    os.umask(0o077)
    # PR_SET_NO_NEW_PRIVS is also set by Compose; enforce it in both children.
    prctl(38,1)
    # PR_SET_DUMPABLE=0 protects /proc/<pid>/fd, root and ptrace from other
    # processes with the archive UID. Both children need the same UID for DSM.
    prctl(4,0)
    if (os.getresuid()!=(uid,uid,uid) or os.getresgid()!=(gid,gid,gid)
            or sorted(os.getgroups())!=groups or prctl(3)!=0 or prctl(39)!=1):
        fail("Privilegienabgabe konnte nicht verifiziert werden.")
    with open("/proc/self/status",encoding="ascii") as f:
        caps={line.split(":",1)[0]:line.split(":",1)[1].strip()
              for line in f if line.startswith(("CapEff:","CapPrm:","CapAmb:"))}
    if not {"CapEff","CapPrm"}.issubset(caps) or any(int(v,16) for v in caps.values()):
        fail("Dienst besitzt unerwartete Linux-Capabilities.")

def verify_readonly_mount_tree(photo=PHOTO_READ,mountinfo=Path("/proc/self/mountinfo")):
    """Reject writable submounts below the read-only bind on older Docker kernels."""
    root=str(photo)
    found=False
    def unescape(field):
        import re
        return re.sub(r"\\([0-7]{3})",lambda m:chr(int(m.group(1),8)),field)
    for line in mountinfo.read_text().splitlines():
        fields=line.split()
        if len(fields)<6:continue
        point=unescape(fields[4])
        if point==root or point.startswith(root.rstrip("/")+"/"):
            if point==root:found=True
            if "ro" not in fields[5].split(","):
                fail("Foto-Mount enthält einen beschreibbaren Unter-Mount; Start verweigert.")
    if not found:fail("Foto-Mount konnte nicht in mountinfo verifiziert werden.")

def verify_readonly_web(photo=PHOTO_READ,gate=GATE):
    if not photo.is_dir() or not os.access(photo,os.R_OK|os.X_OK):
        fail("Foto-Archiv ist im Webdienst nicht lesbar.")
    if not os.statvfs(photo).f_flag & os.ST_RDONLY:
        fail("Foto-Mount des Webdienstes ist nicht schreibgeschützt.")
    verify_readonly_mount_tree(photo)
    if os.access(gate,os.X_OK):
        fail("Webdienst kann den privaten Schreibpfad betreten; Start verweigert.")
    try:
        (gate/"homearchive").stat()
    except PermissionError:
        return
    fail("Webdienst-Schreibpfad konnte nicht sicher gesperrt werden.")

def verify_worker(photo_read=PHOTO_READ,photo_write=PHOTO_WRITE):
    if not photo_write.is_dir() or photo_write.is_symlink():
        fail("Geschützter Foto-Schreibpfad fehlt.")
    a,b=photo_read.stat(),photo_write.stat()
    if (a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino):
        fail("Lesepfad und Schreibpfad zeigen nicht dasselbe Fotoarchiv.")
    if os.statvfs(photo_write).f_flag & os.ST_RDONLY or not os.access(photo_write,os.R_OK|os.W_OK|os.X_OK):
        fail("Quarantänedienst hat keine Schreibrechte; Änderungen gesperrt.")

def send_ready(fd):
    try:
        os.write(fd,b"1")
        return True
    except BrokenPipeError:
        return False
    finally:os.close(fd)

def wait_ready(fd,timeout=START_TIMEOUT):
    try:
        readable,_,_=select.select([fd],[],[],timeout)
        return bool(readable and os.read(fd,1)==b"1")
    finally:os.close(fd)

def child(role,uid,gid,web_read,web_write,worker_read,worker_write,web_sock,worker_sock):
    signal.signal(signal.SIGTERM,signal.SIG_DFL)
    signal.signal(signal.SIGINT,signal.SIG_DFL)
    try:
        # Keep exactly one endpoint per process; there is no filesystem socket.
        (worker_sock if role=="web" else web_sock).close()
        drop_privileges(uid,gid,worker=(role=="quarantine"))
        if role=="web":
            os.close(web_read);os.close(worker_write)
            verify_readonly_web(PHOTO_READ,GATE)
            LOG.info("Schutzprüfung Web: Foto-Mount nur lesbar; privater Schreibpfad gesperrt.")
            data=DATA
            data.chmod(0o700)
            os.environ["FOTO_SINGLE_CONTAINER"]="1"
            def start_worker_then_web():
                send_ready(web_write)
                if wait_ready(worker_read):
                    LOG.info("Interner Quarantänedienst ist bereit.")
                else:
                    LOG.warning("Interner Quarantänedienst nicht bereit; Fotoänderungen gesperrt.")
            run_service(False,PHOTO_READ,data,before_web_start=start_worker_then_web,channel=web_sock)
        else:
            os.close(web_write);os.close(worker_read)
            verify_worker(PHOTO_READ,PHOTO_WRITE)
            LOG.info("Schutzprüfung Quarantäne: identisches Archiv; geschützter Schreibpfad erreichbar.")
            if not wait_ready(web_read):fail("Webinitialisierung fehlt; Quarantäne bleibt gesperrt.")
            os.environ["FOTO_SINGLE_CONTAINER"]="1"
            def worker_is_ready():
                if not send_ready(worker_write):
                    fail("Webinitialisierung fehlt oder ist abgelaufen; Quarantäne bleibt gesperrt.")
            run_service(True,PHOTO_WRITE,DATA,QUARANTINE,on_worker_ready=worker_is_ready,channel=worker_sock)
        os._exit(0)
    except BaseException as exc:
        # Fixed, non-sensitive failure descriptions; never print arbitrary filenames.
        if isinstance(exc,RuntimeError) and str(exc).startswith(("RUN_UID","Schreibpfad","Privilegien","Dienst besitzt","Foto-","Webdienst","Geschützter","Lesepfad","Quarantänedienst","Webinitialisierung")):
            LOG.error("%s: %s",role,exc)
        else:
            LOG.error("%s beendet; Fehlerklasse=%s, errno=%s",role,type(exc).__name__,getattr(exc,"errno",None))
        os._exit(1)

def set_readonly_after_worker_exit(data=DATA):
    try:
        import sqlite3
        db=data/"index.sqlite3"
        if not db.is_file():return
        with sqlite3.connect("file:"+str(db)+"?mode=rw",uri=True,timeout=5) as conn:
            conn.execute("BEGIN IMMEDIATE")
            was_write=conn.execute("SELECT value FROM meta WHERE key='mode'").fetchone()
            pending=conn.execute("SELECT 1 FROM moves WHERE state IN ('pending','restore_pending') LIMIT 1").fetchone()
            conn.execute("UPDATE meta SET value='readonly' WHERE key='mode'")
            if (was_write and was_write[0]=="quarantine") or pending:
                conn.execute("UPDATE meta SET value='0' WHERE key='ready'")
        LOG.warning("Quarantänedienst beendet; Nur-Lese-Modus aktiviert. Keine Fotoänderungen möglich.")
    except (OSError,sqlite3.Error):
        LOG.warning("Quarantänedienst beendet; keine Fotoänderungen möglich. Modus-/Indexstatus beim nächsten Start prüfen.")

def terminate(children,timeout=STOP_TIMEOUT):
    deadline=time.monotonic()+timeout
    signalled=set()
    while children and time.monotonic()<deadline:
        for pid in tuple(children):
            if pid not in signalled:
                try:os.kill(pid,signal.SIGTERM);signalled.add(pid)
                except (ProcessLookupError,PermissionError):pass
            try:result,_=os.waitpid(pid,os.WNOHANG)
            except ChildProcessError:result=pid
            if result:children.pop(pid,None)
        if children:time.sleep(.1)
    for pid in tuple(children):
        try:os.kill(pid,signal.SIGKILL)
        except ProcessLookupError:pass
        except PermissionError:
            # Child may not have dropped UID yet; Docker stops the entire PID namespace.
            LOG.error("Dienst konnte nicht signalisiert werden; Container muss beendet werden.")
            continue
        try:os.waitpid(pid,0)
        except ChildProcessError:pass
        children.pop(pid,None)

def main():
    configure_logging()
    LOG.info("FotoArchiv Wächter 2.0: START (STDOUT), Ein-Container-Betrieb.")
    import sys
    print("FotoArchiv Wächter 2.0: START (STDERR).",file=sys.stderr,flush=True)
    if os.getuid()!=0:fail("Container-Startprozess benötigt seine begrenzten Startrechte.")
    verify_gate()
    uid,gid=identity()
    if not DATA.is_dir() or DATA.is_symlink():fail("Datenordner fehlt oder ist ungültig.")
    os.chown(DATA,uid,gid)
    web_read,web_write=os.pipe()
    worker_read,worker_write=os.pipe()
    web_sock,worker_sock=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
    children={}
    stop=False
    def request_stop(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGTERM,request_stop)
    signal.signal(signal.SIGINT,request_stop)
    try:
        for role in ("web","quarantine"):
            pid=os.fork()
            if pid==0:child(role,uid,gid,web_read,web_write,worker_read,worker_write,web_sock,worker_sock)
            children[pid]=role
        for fd in (web_read,web_write,worker_read,worker_write):os.close(fd)
        web_sock.close();worker_sock.close()
        # PID 1 no longer needs privileged operations; its UID matches both children.
        drop_privileges(uid,gid)
        code=0
        while children and not stop:
            try:pid,status=os.waitpid(-1,os.WNOHANG)
            except ChildProcessError:break
            if pid==0:
                time.sleep(.15);continue
            role=children.pop(pid,None)
            if role=="web":
                code=os.waitstatus_to_exitcode(status)
                break
            if role=="quarantine":
                # No automatic writes or restart of an unavailable worker.
                set_readonly_after_worker_exit()
        return code if code>=0 else 128-code
    finally:
        terminate(children)
        LOG.info("FotoArchiv-Dienste beendet.")

if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as exc:
        LOG.error("Start verweigert; Fehlerklasse=%s; Details: %s",type(exc).__name__,
                  str(exc) if isinstance(exc,RuntimeError) else "Konfiguration und Rechte prüfen")
        raise SystemExit(1) from None
