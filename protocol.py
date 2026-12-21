"""Private, bounded application logs, independent of Docker's own log storage."""
from pathlib import Path
import logging
from logging.handlers import RotatingFileHandler
import os
import stat
import sys
import time

LOG=logging.getLogger("fotoarchiv.protocol")
NAMES={"web":"web.log","quarantine":"quarantaene.log"}
DIRECTORY="protokoll"
MAX_FILE_BYTES=1024*1024
BACKUP_COUNT=3
MAX_TAIL_BYTES=256*1024
MAX_LINES=1000

def formatter():
    fmt=logging.Formatter("%(asctime)sZ %(levelname)s [%(name)s] %(message)s",
                          datefmt="%Y-%m-%dT%H:%M:%S")
    fmt.converter=time.gmtime
    return fmt

def configure_console():
    logger=logging.getLogger("fotoarchiv")
    # Keep INFO always enabled for verifiable startup and diagnostic messages.
    logger.setLevel(logging.INFO)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    handler=logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter())
    logger.addHandler(handler)
    logger.propagate=False

def _private_directory(data,create=False):
    directory=Path(data)/DIRECTORY
    if create:
        directory.mkdir(mode=0o700,exist_ok=True)
    st=directory.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid():
        raise OSError("Unzulässiges Protokollverzeichnis.")
    if create:
        directory.chmod(0o700)
    elif st.st_mode & 0o077:
        raise OSError("Protokollverzeichnis ist nicht privat.")
    return directory

def _check_file(path):
    try:
        st=path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_nlink!=1:
        raise OSError("Unzulässige Protokolldatei.")

class PrivateRotatingFileHandler(RotatingFileHandler):
    def _open(self):
        fd=os.open(self.baseFilename,
                   os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_nlink!=1:
                raise OSError("Unzulässige Protokolldatei.")
            os.fchmod(fd,0o600)
            return os.fdopen(fd,"a",encoding="utf-8",errors="backslashreplace")
        except Exception:
            os.close(fd)
            raise
    def handleError(self,record):
        # Do not expose the original exception, paths or an exception payload.
        # Console logging remains independent if a file cannot be written.
        with self.lock:
            now=time.monotonic()
            if now-getattr(self,"_last_warning",-120.0)>=60:
                self._last_warning=now
                print("FotoArchiv: Protokolldatei konnte nicht geschrieben werden; Speicherplatz und Rechte prüfen.",
                      file=sys.stderr,flush=True)

def enable_file_logging(data,service):
    if service not in NAMES:
        raise ValueError("Unbekannter Protokolldienst.")
    logger=logging.getLogger("fotoarchiv")
    try:
        directory=_private_directory(data,create=True)
        name=NAMES[service]
        for suffix in ("",)+tuple("."+str(i) for i in range(1,BACKUP_COUNT+1)):
            _check_file(directory/(name+suffix))
        path=directory/name
        # Idempotent only for this process/service; each container has its own file.
        for handler in logger.handlers:
            if isinstance(handler,PrivateRotatingFileHandler) and handler.baseFilename==str(path.resolve()):
                return True
        handler=PrivateRotatingFileHandler(path,maxBytes=MAX_FILE_BYTES,
                                          backupCount=BACKUP_COUNT,encoding="utf-8")
        handler.setFormatter(formatter())
        # Persist first so the file is written even if the console sink stalls.
        logger.handlers.insert(0,handler)
    except (OSError,ValueError) as exc:
        LOG.warning("Dateiprotokoll nicht verfügbar; Fehlerklasse=%s, errno=%s.",
                    type(exc).__name__,getattr(exc,"errno",None))
        return False
    LOG.info("Dateiprotokoll aktiv; Dienst=%s, Rotation=%s MiB × %s Dateien.",
             service,MAX_FILE_BYTES//(1024*1024),BACKUP_COUNT+1)
    return True

def read_log(data,service,tail_lines=300,download=False):
    """Read only fixed private file names; never read Docker daemon files.
    Bounded reads, no symlink or FIFO traversal, even while the logger rotates.
    """
    if service not in NAMES:
        raise ValueError("Unbekannter Protokolldienst.")
    try:
        directory=_private_directory(data)
        dirfd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            fd=os.open(NAMES[service],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=dirfd)
        finally:
            os.close(dirfd)
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid()
                    or st.st_nlink not in (0,1) or st.st_mode&0o077):
                raise OSError("Unzulässige Protokolldatei.")
            cap=MAX_FILE_BYTES if download else MAX_TAIL_BYTES
            start=max(0,st.st_size-cap)
            f.seek(start)
            raw=f.read(cap)
        if start:
            _,sep,raw=raw.partition(b"\n")
            if not sep:raw=b""
        text=raw.decode("utf-8",errors="replace")
        lines=text.splitlines()
        return {"available":True,"service":service,"lines":lines[-min(MAX_LINES,max(1,tail_lines)):],
                "size":st.st_size,"truncated":bool(start or len(lines)>tail_lines),"text":text}
    except FileNotFoundError:
        return {"available":False,"service":service,"lines":[],"size":0,"truncated":False,"text":""}
    except OSError:
        # Distinguish an inaccessible log from a not-yet-created log.
        raise RuntimeError("Protokolldatei nicht lesbar. Bitte data-Berechtigungen prüfen.") from None

def stream_test(reference):
    # stdout is handled through the standard application logger + file handler.
    # An additional explicit stderr marker can reveal DSM stream handling issues.
    LOG.info("Protokoll-Test %s: STDOUT und Dateiprotokoll.",reference)
    print("FotoArchiv Protokoll-Test "+reference+": STDERR.",file=sys.stderr,flush=True)
