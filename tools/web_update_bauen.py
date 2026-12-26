"""Signiertes Web-Update bauen (nur openssl, keine Python-Zusatzpakete).

Aufruf:  python tools/web_update_bauen.py VERSION [ZIEL.zip]
Die Version muss höher als die des Images sein, z. B. 2.0.1 oder 2.1.
"""
import ast
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
PRIVATE = APP.parent / "Schluessel" / "update_private.pem"
RELEASE = APP.parent / "release"


def openssl():
    for candidate in (shutil.which("openssl"), r"C:\Program Files\Git\mingw64\bin\openssl.exe",
                      r"C:\Program Files\Git\usr\bin\openssl.exe"):
        if candidate and Path(candidate).is_file():
            return candidate
    sys.exit("openssl nicht gefunden (ist in Git für Windows enthalten).")


def constants():
    tree = ast.parse((APP / "update_manager.py").read_text(encoding="utf-8"))
    return {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("BASE_VERSION", "ABI", "FILES")}


def number(version):
    parts = [int(x) for x in version.split(".")]
    if not 2 <= len(parts) <= 3 or any(not 0 <= x <= 999 for x in parts):
        sys.exit("Ungültige Versionsnummer: " + version)
    return tuple(parts + [0] * (3 - len(parts)))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    version, c = sys.argv[1], constants()
    if number(version) <= number(c["BASE_VERSION"]):
        sys.exit("Die Version muss höher sein als " + c["BASE_VERSION"] + ".")
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else RELEASE / f"Web-Update-{version}.zip"
    files = {name: (APP / name).read_bytes() for name in sorted(c["FILES"])}
    manifest = json.dumps({"version": version, "abi": c["ABI"],
                           "files": {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}},
                          sort_keys=True, separators=(",", ":")).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        raw, sig = Path(tmp, "manifest.json"), Path(tmp, "manifest.sig")
        raw.write_bytes(manifest)
        ssl = openssl()
        subprocess.run([ssl, "pkeyutl", "-sign", "-rawin", "-inkey", str(PRIVATE),
                        "-in", str(raw), "-out", str(sig)], check=True)
        # Gegenprobe mit dem öffentlichen Schlüssel, der im Image steckt.
        subprocess.run([ssl, "pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", str(APP / "update_public.pem"),
                        "-in", str(raw), "-sigfile", str(sig)], check=True, stdout=subprocess.DEVNULL)
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", manifest)
            z.writestr("manifest.sig", sig.read_bytes())
            for name, data in files.items():
                z.writestr(name, data)
    print("Web-Update gebaut:", output)


if __name__ == "__main__":
    main()
