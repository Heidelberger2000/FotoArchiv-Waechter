"""Opt-in quarantine: atomic no-overwrite rename, with persistent journal.
Both roots must be within one filesystem mount. Permanent deletion is possible only for
journalled, unchanged files inside the quarantine, one entry per request.
"""
import ctypes
import errno
import json
import os
import stat
import time
import uuid
from pathlib import Path
from core import clean_relative, connect, fingerprint, meta, row_fingerprint, safe_file, stable_file, set_meta

def no_replace(src, dst):
    # Linux renameat2 with RENAME_NOREPLACE. Never fall back to unlink/copy.
    libc=ctypes.CDLL(None,use_errno=True)
    fn=getattr(libc,"renameat2",None)
    if fn is None:
        raise OSError("Atomare Verschiebung ohne Überschreiben wird nicht unterstützt.")
    fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    fn.restype=ctypes.c_int
    if fn(-100,os.fsencode(src),-100,os.fsencode(dst),1):
        err=ctypes.get_errno()
        if err==errno.EXDEV:
            raise OSError("Quarantäne liegt nicht im selben Dateisystem/Mount. Keine Datei wurde verschoben.")
        raise OSError(err,os.strerror(err),str(dst))

def validate_roots(root, quarantine):
    if not quarantine or not root.is_dir() or not quarantine.is_dir():
        raise ValueError("Quarantäneordner muss bereits existieren.")
    if root.is_symlink() or quarantine.is_symlink():
        raise ValueError("Symbolische Links sind für diese Ordner nicht zulässig.")
    root=root.resolve(); quarantine=quarantine.resolve()
    if root==quarantine or root in quarantine.parents or quarantine in root.parents:
        raise ValueError("Quarantäne muss außerhalb des Fotoordners liegen.")
    if root.stat().st_dev!=quarantine.stat().st_dev:
        raise ValueError("Quarantäne muss auf demselben Dateisystem liegen.")
    if not os.access(root,os.W_OK) or not os.access(quarantine,os.W_OK):
        raise ValueError("Fotoordner oder Quarantäne ist nicht beschreibbar.")

def restore_parent(root, rel):
    # Only existing parents are allowed; avoid accidentally restoring into a renamed tree.
    p=root
    for part in clean_relative(rel).parts[:-1]:
        p=p/part
        s=p.lstat()
        if not stat.S_ISDIR(s.st_mode) or stat.S_ISLNK(s.st_mode):
            raise ValueError("Ursprünglicher Ordner nicht vorhanden oder unsicher.")
    return root/clean_relative(rel)

def move_item(db,root,quarantine,group_id,file_id,generation):
    validate_roots(root,quarantine)
    with connect(db) as c:
        if not generation or generation!=meta(c,"generation") or meta(c,"mode","readonly")!="quarantine":
            raise ValueError("Veraltete oder ungültige Bestätigung. Bitte aktuelle Scanergebnisse öffnen.")
        if meta(c,"ready")!="1":
            raise ValueError("Bitte zuerst einen vollständigen Scan durchführen.")
        group=c.execute("SELECT * FROM groups WHERE id=?",(group_id,)).fetchone()
        if not group or group["keeper"]==file_id:
            raise ValueError("Behalten-Vorschlag darf nicht in dieser Gruppe verschoben werden.")
        if not c.execute("SELECT 1 FROM members WHERE group_id=? AND file_id=?",(group_id,file_id)).fetchone():
            raise ValueError("Datei ist nicht Teil dieser Gruppe.")
        row=c.execute("SELECT * FROM files WHERE id=? AND present=1",(file_id,)).fetchone()
        keeper=c.execute("SELECT * FROM files WHERE id=? AND present=1",(group["keeper"],)).fetchone()
        if not row or not keeper: raise ValueError("Datei oder Referenz nicht mehr vorhanden.")
        src=stable_file(root,row)
        stable_file(root,keeper)
        if row["links"]>1:
            raise ValueError("Datei hat mehrere Hardlinks. Bitte manuell prüfen.")
        ident=uuid.uuid4().hex
        qdir=quarantine/ident
        qdir.mkdir(mode=0o700)
        dest=qdir/src.name
        rel=str(dest.relative_to(quarantine))
        fp=json.dumps(row_fingerprint(row))
        # Also preserve the original path alongside the photo, independent of the DB.
        manifest=qdir/"original-path.json"
        with manifest.open("x",encoding="utf-8") as mf:
            json.dump({"original":row["path"],"destination":rel,"id":ident},mf,ensure_ascii=False,indent=2)
            mf.flush()
            os.fsync(mf.fileno())
        c.execute("INSERT INTO moves(id,original,destination,state,file_id,fingerprint,created) VALUES(?,?,?,?,?,?,?)",
                  (ident,row["path"],rel,"pending",file_id,fp,time.strftime("%Y-%m-%d %H:%M:%S")))
        c.commit()
        try:
            # Hold the database write lock across the final validation and filesystem rename.
            c.execute("BEGIN IMMEDIATE")
            if generation!=meta(c,"generation") or meta(c,"ready")!="1" or meta(c,"mode","readonly")!="quarantine":
                raise ValueError("Scanergebnisse oder Modus wurden geändert. Bitte erneut prüfen.")
            # Final stat check just before the atomic rename; never overwrite another file.
            stable_file(root,keeper)
            stable_file(root,row)
            no_replace(src,dest)
        except Exception as e:
            c.execute("UPDATE moves SET state='failed',note=? WHERE id=?",(str(e)[:500],ident))
            c.commit()
            try:
                manifest.unlink()
                qdir.rmdir()
            except OSError: pass
            raise
        # A rename changes ctime; store the new fingerprint.
        c.execute("UPDATE moves SET state='quarantined',fingerprint=? WHERE id=?",(json.dumps(fingerprint(dest.lstat())),ident))
        c.execute("UPDATE files SET present=0 WHERE id=?",(file_id,))
        set_meta(c,"generation",uuid.uuid4().hex)
        c.commit()
        return ident

def restore_item(db,root,quarantine,ident):
    validate_roots(root,quarantine)
    with connect(db) as c:
        row=c.execute("SELECT * FROM moves WHERE id=? AND state='quarantined'",(ident,)).fetchone()
        if not row: raise ValueError("Kein wiederherstellbarer Quarantäne-Eintrag.")
        src,s=safe_file(quarantine,row["destination"])
        if list(fingerprint(s))!=json.loads(row["fingerprint"]):
            raise ValueError("Quarantänedatei wurde verändert. Bitte manuell prüfen.")
        dest=restore_parent(root,row["original"])
        if dest.exists() or dest.is_symlink():
            raise ValueError("Am ursprünglichen Pfad existiert bereits eine Datei. Keine Überschreibung.")
        c.execute("UPDATE moves SET state='restore_pending' WHERE id=?",(ident,))
        c.commit()
        try:
            c.execute("BEGIN IMMEDIATE")
            if meta(c,"mode","readonly")!="quarantine":
                raise ValueError("Nur-Lese-Modus.")
            final_src,final_stat=safe_file(quarantine,row["destination"])
            if list(fingerprint(final_stat))!=json.loads(row["fingerprint"]):
                raise ValueError("Quarantänedatei wurde verändert. Bitte manuell prüfen.")
            final_dest=restore_parent(root,row["original"])
            no_replace(final_src,final_dest)
        except Exception:
            c.execute("UPDATE moves SET state='quarantined' WHERE id=?",(ident,))
            c.commit()
            raise
        c.execute("UPDATE moves SET state='restored' WHERE id=?",(ident,))
        set_meta(c,"ready","0")
        c.commit()
        try: src.parent.rmdir()
        except OSError: pass

def delete_item(db,root,quarantine,ident):
    """Permanently delete exactly one journalled quarantine file. Never touches the photo root."""
    validate_roots(root,quarantine)
    with connect(db) as c:
        row=c.execute("SELECT * FROM moves WHERE id=? AND state='quarantined'",(ident,)).fetchone()
        if not row: raise ValueError("Kein löschbarer Quarantäne-Eintrag.")
        def target():
            rel=clean_relative(row["destination"])
            if len(rel.parts)!=2 or rel.parts[0]!=row["id"]:
                raise ValueError("Unerwarteter Quarantänepfad. Bitte manuell prüfen.")
            path,s=safe_file(quarantine,row["destination"])
            if list(fingerprint(s))!=json.loads(row["fingerprint"]):
                raise ValueError("Quarantänedatei wurde verändert. Bitte manuell prüfen.")
            return path
        target()
        c.execute("UPDATE moves SET state='delete_pending' WHERE id=?",(ident,))
        c.commit()
        try:
            c.execute("BEGIN IMMEDIATE")
            if meta(c,"mode","readonly")!="quarantine":
                raise ValueError("Nur-Lese-Modus.")
            path=target()
            path.unlink()
        except Exception:
            c.execute("UPDATE moves SET state='quarantined' WHERE id=?",(ident,))
            c.commit()
            raise
        c.execute("UPDATE moves SET state='deleted',note=? WHERE id=?",
                  ("Endgültig gelöscht am "+time.strftime("%Y-%m-%d %H:%M:%S"),ident))
        c.commit()
        try:
            (path.parent/"original-path.json").unlink()
            path.parent.rmdir()
        except OSError: pass

def recover_pending(db,root,quarantine):
    """Recover interrupted journal state only if inode/device/size/mtime identify the moved file.
    Ambiguous cases remain visible for manual resolution; no automated move.
    """
    if not quarantine or not quarantine.is_dir():
        return
    with connect(db) as c:
        rows=c.execute("SELECT * FROM moves WHERE state IN ('pending','restore_pending','delete_pending')").fetchall()
        for row in rows:
            expected=json.loads(row["fingerprint"])
            def check(base,rel):
                try:
                    path,s=safe_file(base,rel)
                    f=list(fingerprint(s))
                    return f if f[:2]==expected[:2] and f[3:]==expected[3:] else None
                except (OSError,ValueError):
                    return None
            if row["state"]=="delete_pending":
                # Only a missing file counts as deleted; anything else stays visible.
                if os.path.lexists(quarantine/row["destination"]):
                    c.execute("UPDATE moves SET state='quarantined',note='Löschen unterbrochen' WHERE id=?",(row["id"],))
                else:
                    c.execute("UPDATE moves SET state='deleted',note='Nach Neustart erkannt' WHERE id=?",(row["id"],))
                continue
            original=check(root,row["original"])
            moved=check(quarantine,row["destination"])
            if moved and not original:
                c.execute("UPDATE moves SET state='quarantined',fingerprint=?,note='Nach Neustart erkannt' WHERE id=?",(json.dumps(moved),row["id"]))
                c.execute("UPDATE files SET present=0 WHERE id=?",(row["file_id"],))
            elif original and not moved:
                state="restored" if row["state"]=="restore_pending" else "failed"
                c.execute("UPDATE moves SET state=?,note='Nach Neustart erkannt' WHERE id=?",(state,row["id"]))
            else:
                c.execute("UPDATE moves SET state='manual',note='Unterbrochener Vorgang: beide Pfade in File Station prüfen.' WHERE id=?",(row["id"],))
            set_meta(c,"ready","0")
