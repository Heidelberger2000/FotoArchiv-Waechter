"""Persistent local accounts; never store plaintext passwords."""
import hashlib
import hmac
import re
import secrets
import os
import stat
from pathlib import Path
from core import connect

ROLES=("admin","operator","viewer")
def validate_name(value):
    if not re.fullmatch(r"[a-zA-Z0-9._-]{3,48}",value):
        raise ValueError("Benutzername: 3–48 Zeichen (Buchstaben, Ziffern, Punkt, Unterstrich, Bindestrich).")
    return value.lower()

def validate_password(value):
    if not 12<=len(value)<=256 or value.lower()=="admin" or not value.strip():
        raise ValueError("Neues Passwort: mindestens 12, höchstens 256 Zeichen; nicht admin.")
    return value

def password_hash(password):
    salt=secrets.token_bytes(16)
    digest=hashlib.scrypt(password.encode(),salt=salt,n=32768,r=8,p=1,maxmem=64*1024*1024,dklen=32)
    return salt.hex()+":"+digest.hex()

def verify(password,stored):
    try:
        salt,digest=stored.split(":")
        actual=hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=32768,r=8,p=1,maxmem=64*1024*1024,dklen=32)
        return hmac.compare_digest(actual,bytes.fromhex(digest))
    except (ValueError,TypeError): return False

BOOTSTRAP_FILE="initial-admin-password.txt"

def _bootstrap_secret(data):
    path=Path(data)/BOOTSTRAP_FILE
    try:
        # A previous interrupted setup can safely reuse its still-private secret.
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    except FileNotFoundError:
        secret=secrets.token_urlsafe(24)
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            f.write(secret+"\n");f.flush();os.fsync(f.fileno())
        return secret
    with os.fdopen(fd,"r",encoding="utf-8") as f:
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise RuntimeError("Initialpasswort-Datei hat unsichere Berechtigungen.")
        secret=f.read(256).strip()
        validate_password(secret)
        return secret

def clear_bootstrap(data):
    try:
        (Path(data)/BOOTSTRAP_FILE).unlink(missing_ok=True)
    except OSError:
        # The credential is already invalid. Do not misreport a committed password change.
        print("Initialpasswort-Datei konnte nicht entfernt werden; Dateirechte prüfen.",flush=True)

def init_accounts(db,bootstrap_name="admin",bootstrap_password=None,must_change=True):
    data=Path(db).parent
    with connect(db) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
          password TEXT NOT NULL, role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
          must_change INTEGER NOT NULL DEFAULT 1, revision INTEGER NOT NULL DEFAULT 0)""")
        c.execute("BEGIN IMMEDIATE")
        user=c.execute("SELECT * FROM users WHERE username='admin'").fetchone()
        any_user=c.execute("SELECT id FROM users LIMIT 1").fetchone()
        if not any_user:
            secret=bootstrap_password if bootstrap_password is not None else _bootstrap_secret(data)
            c.execute("INSERT INTO users(username,password,role,must_change) VALUES(?,?,'admin',?)",
                      (validate_name(bootstrap_name),password_hash(secret),int(must_change)))
        elif bootstrap_password is None and user and user["must_change"] and verify("admin",user["password"]):
            # Upgrade an unclaimed V3.0 default account; never change established passwords.
            secret=_bootstrap_secret(data)
            c.execute("UPDATE users SET password=?,revision=revision+1 WHERE id=?",(password_hash(secret),user["id"]))
        elif bootstrap_password is None and user and not user["must_change"]:
            clear_bootstrap(data)


def public(user):
    return {k:user[k] for k in ("id","username","role","active","must_change")}

def by_id(db,ident):
    with connect(db) as c:
        return c.execute("SELECT * FROM users WHERE id=?",(ident,)).fetchone()

def change_password(db,ident,current,new):
    validate_password(new)
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        user=c.execute("SELECT * FROM users WHERE id=? AND active=1",(ident,)).fetchone()
        if not user or not verify(current,user["password"]):
            raise ValueError("Aktuelles Passwort ist falsch.")
        if verify(new,user["password"]):
            raise ValueError("Bitte ein anderes Passwort wählen.")
        c.execute("UPDATE users SET password=?,must_change=0,revision=revision+1 WHERE id=?",(password_hash(new),ident))

def add_user(db,username,password,role):
    if role not in ROLES: raise ValueError("Ungültige Rolle.")
    username=validate_name(username)
    validate_password(password)
    with connect(db) as c:
        if c.execute("SELECT id FROM users WHERE username=?",(username,)).fetchone():
            raise ValueError("Benutzername existiert bereits.")
        c.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",(username,password_hash(password),role))

def edit_user(db,ident,actor,role,active,reset_password=None):
    if role not in ROLES: raise ValueError("Ungültige Rolle.")
    if reset_password is not None: validate_password(reset_password)
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        user=c.execute("SELECT * FROM users WHERE id=?",(ident,)).fetchone()
        if not user: raise ValueError("Benutzer nicht gefunden.")
        if ident==actor:
            raise ValueError("Eigenes Konto bitte unter Mein Passwort ändern; Rolle/Aktivität nicht selbst ändern.")
        if user["role"]=="admin" and user["active"] and (role!="admin" or not active):
            if c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]<=1:
                raise ValueError("Mindestens ein aktiver Administrator muss bleiben.")
        c.execute("UPDATE users SET role=?,active=?,revision=revision+1 WHERE id=?",(role,int(active),ident))
        if reset_password:
            c.execute("UPDATE users SET password=?,must_change=1 WHERE id=?",(password_hash(reset_password),ident))
