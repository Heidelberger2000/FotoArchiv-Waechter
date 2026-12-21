"""Incremental, local photo assessment. No network access during inference.

BRISQUE is a trained no-reference image-quality SVR, not an aesthetic model.
All provenance and blur labels below are explicitly heuristic hints.
"""
import json
import math
import os
import re
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image, ExifTags

MODEL_DIR=Path(__file__).parent/"models"
MODEL_NAME="BRISQUE / LIVE (OpenCV)"
WA_PATTERN=re.compile(r"(?i)(?:^|[^a-z0-9])(?:IMG|VID|AUD|PTT)[-_]?\d{8}[-_]WA\d+|whatsapp(?:[\s_-]*(?:image|video|bild|photo|bilder|photos))?")
OTHER_MESSENGERS=re.compile(r"(?i)(?:^|[/_. -])(?:telegram|messenger|signal)(?:[/_. -]|$)")
CAMERA_PATH=re.compile(r"(?i)(?:^|/)DCIM(?:/|$)|(?:^|/)(?:DSC[_-]?\d+|IMG[_-]\d{4,}|P\d{7,})(?:\.|$)")
JPEG_EXTS={".jpg",".jpeg",".jpe"}

@lru_cache(maxsize=1)
def _load_model():
    try:
        # Import lazily. Deployment verifies the downloaded model before the image is built.
        import cv2
        cv2.setNumThreads(1)
        if hasattr(cv2,"ocl"): cv2.ocl.setUseOpenCL(False)
        model=cv2.quality.QualityBRISQUE_create(
            str(MODEL_DIR/"brisque_model_live.yml"),str(MODEL_DIR/"brisque_range_live.yml"))
        if model is None: raise RuntimeError("Leeres BRISQUE-Modell")
        return model,""
    except Exception as exc:
        return None,(str(exc) or type(exc).__name__)[:250]

def model_info():
    model,error=_load_model()
    return {"available":model is not None, "name":MODEL_NAME,"error":error}

def ai_score(gray):
    model,_=_load_model()
    if model is None or min(gray.size)<64:
        return None
    # Fixed practical scale: this reduces computation and normalizes comparison;
    # small/native images are never enlarged by the quality model.
    sample=gray.copy()
    sample.thumbnail((512,512),Image.Resampling.LANCZOS)
    try:
        raw=float(model.compute(np.ascontiguousarray(sample,dtype=np.uint8))[0])
        if math.isfinite(raw):
            # BRISQUE lower=better; present the inverse as an intuitive quality indicator.
            return round(100-max(0,min(100,raw)),1)
    except Exception:
        pass
    return None

def _text(v,max_len=120):
    if v is None or isinstance(v,(bytes,bytearray)):
        return ""
    if isinstance(v,(list,tuple)):
        v=" ".join(_text(x,30) for x in v)
    v=str(v).replace("\x00","").strip()
    return "".join(ch for ch in v if ch.isprintable())[:max_len]

def _number(v,digits=2):
    if v is None: return ""
    try:
        val=float(v)
        if math.isfinite(val) and val>0:
            return f"{val:.{digits}f}".rstrip("0").rstrip(".")
    except (TypeError,ValueError,ZeroDivisionError,OverflowError): pass
    return ""

def _shutter(v):
    try:
        n=float(v)
        if not math.isfinite(n) or n<=0: return ""
        if n<1 and 1/n<1000000:
            return f"1/{round(1/n)} s"
        return f"{n:.3g} s"
    except (TypeError,ValueError,ZeroDivisionError,OverflowError): return ""

def extract_exif(im):
    """Read both IFD0 and Exif IFD. Deliberately omit GPS, serial numbers, comments."""
    ex=im.getexif()
    try:
        sub=ex.get_ifd(ExifTags.IFD.Exif) or {}
    except (KeyError,ValueError,TypeError,SyntaxError,OSError):
        sub={}
    def value(tag):
        v=sub.get(tag)
        return v if v is not None else ex.get(tag)
    original=_text(value(36867),40)
    digitized=_text(value(36868),40)
    edited=_text(value(306),40)
    capture=original or digitized
    iso=_text(value(34855) or value(34867),30)
    focal=_number(value(37386))
    aperture=_number(value(33437))
    details={
        "capture":capture,"capture_source":"original" if original else "digitized" if digitized else "",
        "modified":edited,"make":_text(value(271)),"camera":_text(value(272)),
        "lens":_text(value(42036)),"iso":iso,
        "exposure_time":_shutter(value(33434)),
        "aperture":"f/"+aperture if aperture else "",
        "focal_length":focal+" mm" if focal else "",
        "software":_text(value(305))
    }
    # Count useful provenance hints only; a software or modification timestamp alone
    # is not evidence that the file is a camera original.
    points=sum(bool(details[k]) for k in ("capture","make","camera","lens","iso","exposure_time","aperture","focal_length"))
    camera_hint=bool(details["camera"] and details["capture"] and
                     (details["iso"] or details["exposure_time"] or details["aperture"]))
    try: orientation=int(ex.get(274,1) or 1)
    except (ValueError,TypeError): orientation=1
    return details,points,camera_hint,orientation

def path_hints(rel):
    """Conservative path clues; none can prove provenance."""
    p=str(rel).replace("\\","/")
    if WA_PATTERN.search(p):
        return "WhatsApp-Pfad oder WA-Dateiname","messenger"
    if OTHER_MESSENGERS.search(p):
        return "","messenger"
    return "","camera_path" if CAMERA_PATH.search(p) else ""

def sharpness(gray):
    """Analyze standardized 512px image, not raw differently sized derivatives.
    Low-texture/very small images are not categorically called blurry.
    """
    if min(gray.size)<64:
        return None,"unbestimmt"
    sample=gray.copy()
    # Resize both smaller/larger photos to comparable longest-edge scale.
    w,h=sample.size
    scale=512/max(w,h)
    sample=sample.resize((max(3,round(w*scale)),max(3,round(h*scale))),Image.Resampling.LANCZOS)
    q=np.asarray(sample,dtype=np.float32)
    if min(q.shape)<3 or float(q.std())<9:
        return None,"unbestimmt"
    lap=q[:-2,1:-1]+q[2:,1:-1]+q[1:-1,:-2]+q[1:-1,2:]-4*q[1:-1,1:-1]
    strength=float(np.mean(lap*lap))
    if not math.isfinite(strength):
        return None,"unbestimmt"
    if strength<35:
        label="verdacht"
    elif strength<90:
        label="weich"
    else:
        label="unauffaellig"
    return round(strength,2),label

def provenance(rel,details,points,camera_hint):
    wa,source=path_hints(rel)
    if source=="messenger":
        return wa,"Messenger-Hinweis",0.0
    if camera_hint:
        return wa,"Kamera-EXIF vorhanden",1.0
    if details.get("capture") and (details.get("camera") or details.get("make")):
        return wa,"Kamera- und Aufnahmehinweise",0.8
    if source=="camera_path":
        return wa,"Kamera-Dateiname/Ordner",0.60
    if points:
        return wa,"Teilweise Aufnahme-Metadaten",0.45
    return wa,"Herkunft nicht nachweisbar",0.25

def evaluate(im, gray, rel, w, h, details, points, camera_hint):
    edge,blur=sharpness(gray)
    ai=ai_score(gray)
    q=np.asarray(gray,dtype=np.float32)
    exposure=float(1-np.mean((q<=5)|(q>=250)))
    if edge is None:
        sharp_points=0.5
    else:
        sharp_points=max(0,min(1,math.log1p(edge)/math.log1p(600)))
    res=max(0,min(1,math.log2(max(w*h,100_000)/100_000)/math.log2(24_000_000/100_000)))
    wa,origin,origin_points=provenance(rel,details,points,camera_hint)
    # Technical quality is not aesthetic merit. Weight visual score, resolution,
    # sharpness and provenance independently. Missing model score is not fabricated.
    technical=(ai/100) if ai is not None else (0.65*sharp_points+0.35*exposure)
    score=round(34*technical+19*sharp_points+21*res+15*origin_points+7*min(1,points/6)+4*exposure,1)
    reasons=[]
    if ai is not None: reasons.append(f"KI-Qualität {ai:.0f}/100")
    else: reasons.append("Technische Bewertung ohne KI-Wert")
    if w and h: reasons.append(f"{w*h/1_000_000:.1f} MP")
    if blur=="verdacht": reasons.append("Unschärfeverdacht")
    elif blur=="weich": reasons.append("Geringe Kantenschärfe")
    elif blur=="unauffaellig": reasons.append("Kantenschärfe unauffällig")
    reasons.append(origin)
    return {
        "sharp":edge,"blur_status":blur,"exposure":round(exposure,4),
        "ai_quality":ai,"score":score,"exif_points":points,
        "exif_json":json.dumps(details,ensure_ascii=False,separators=(",",":")),
        "wa_hint":wa,"origin_hint":origin,"origin_points":origin_points,
        "quality_reason":" · ".join(reasons)
    }

def exif_details(row):
    try: 
        value=json.loads(row["exif_json"] or "{}")
        return value if isinstance(value,dict) else {}
    except (ValueError,TypeError,KeyError,IndexError): return {}

def relative_copy_hint(row,keeper):
    """A smaller derivative may be a messenger/export copy; it is not attribution."""
    if row["wa_hint"]:
        return row["wa_hint"]
    if not keeper or row["id"]==keeper["id"]:
        return ""
    if row["origin_hint"]=="Messenger-Hinweis":
        return "Messenger-Pfad (kein WhatsApp-Nachweis)"
    if Path(row["path"]).suffix.casefold() not in JPEG_EXTS:
        return ""
    if not all(row[k] and keeper[k] for k in ("width","height","size")):
        return ""
    area=row["width"]*row["height"]
    refarea=keeper["width"]*keeper["height"]
    if area<refarea*.65 and row["size"]<keeper["size"]*.75 and max(row["width"],row["height"])<=2048 and not row["exif_points"]:
        return "Mögliche verkleinerte Exportkopie – WhatsApp nicht nachweisbar"
    return ""
