"""Build a signed application update from a source directory; requires trusted private key.
Usage: python tools/create_signed_update.py SOURCE VERSION PRIVATE_KEY_PEM OUTPUT_ZIP
The private key must be stored separately, never in the release folder.
"""
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path
from cryptography.hazmat.primitives import serialization
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import update_manager as u

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path);parser.add_argument("version")
    parser.add_argument("private_key",type=Path);parser.add_argument("output",type=Path)
    a=parser.parse_args()
    if u.version_tuple(a.version)<=u.version_tuple(u.BASE_VERSION):
        parser.error("Update-Version muss neuer sein als die Containerbasis.")
    key=serialization.load_pem_private_key(a.private_key.read_bytes(),password=None)
    files={f:(a.source/f).read_bytes() for f in sorted(u.FILES)}
    raw=json.dumps({"version":a.version,"abi":u.ABI,"files":{f:hashlib.sha256(b).hexdigest() for f,b in files.items()}},sort_keys=True,separators=(",",":")).encode()
    sig=key.sign(raw)
    with zipfile.ZipFile(a.output,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json",raw);z.writestr("manifest.sig",sig)
        for f,b in files.items(): z.writestr(f,b)
    print("Signed update:",a.output)

if __name__=="__main__":main()
