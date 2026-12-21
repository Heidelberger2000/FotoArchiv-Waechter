"""Install official BRISQUE data during Docker build and require a successful inference."""
from pathlib import Path
import urllib.request
import ssl
import time

# Fixed release paths rather than a mutable master branch.
RELEASES=("4.11.0","4.12.0")
ORIGIN="https://raw.githubusercontent.com/opencv/opencv_contrib/"
NAMES=("brisque_model_live.yml","brisque_range_live.yml")
MAX_BYTES=12*1024*1024
DEST=Path(__file__).resolve().parent/"models"

def validate(data):
    if not data.startswith(b"%YAML") or len(data)>MAX_BYTES:
        raise RuntimeError("Ungültiges oder zu großes BRISQUE-Modell")
    return data

def fetch_pair(tag):
    base=ORIGIN+tag+"/modules/quality/samples/"
    out={}
    for name in NAMES:
        for attempt in range(2):
            try:
                request=urllib.request.Request(base+name,headers={"User-Agent":"FotoArchiv-Waechter-model-setup"})
                with urllib.request.urlopen(request,timeout=60,context=ssl.create_default_context()) as response:
                    if not response.geturl().startswith(base):
                        raise RuntimeError("Unerwartete Modellquelle")
                    out[name]=validate(response.read(MAX_BYTES+1))
                break
            except Exception:
                if attempt:
                    raise
                time.sleep(2)
    return out

def install():
    DEST.mkdir(exist_ok=True)
    present=[(DEST/n).is_file() for n in NAMES]
    if all(present):
        # Allows the two official release files to be pre-positioned manually.
        for n in NAMES:
            with (DEST/n).open("rb") as f:
                validate(f.read(MAX_BYTES+1))
        print("Vorgelegte BRISQUE-Dateien werden geprüft.",flush=True)
        return
    if any(present):
        raise RuntimeError("Bitte entweder beide BRISQUE-Dateien bereitstellen oder beide aus models entfernen.")
    errors=[]
    for tag in RELEASES:
        try:
            print(f"Lade BRISQUE aus OpenCV-Contrib {tag} …",flush=True)
            out=fetch_pair(tag)
            for name,data in out.items():
                (DEST/name).write_bytes(data)
            return
        except Exception as exc:
            errors.append(f"{tag}: {exc}")
    raise RuntimeError("BRISQUE-Modelldownload fehlgeschlagen. Prüfe Internet-Zugriff oder models/README.txt: "+"; ".join(errors))

def check_inference():
    import numpy as np
    from PIL import Image
    from photo_quality import model_info, ai_score
    info=model_info()
    if not info["available"]:
        raise RuntimeError("BRISQUE Initialisierung fehlgeschlagen: "+str(info["error"]))
    rng=np.random.default_rng(42)
    test=Image.fromarray(rng.integers(10,245,(192,256),dtype=np.uint8))
    value=ai_score(test)
    if value is None or not 0<=value<=100:
        raise RuntimeError("BRISQUE Testinferenz fehlgeschlagen")
    print(f"BRISQUE Modell erfolgreich geladen und geprüft (Testwert {value})",flush=True)

if __name__=="__main__":
    install()
    check_inference()
