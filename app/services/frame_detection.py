"""Phase 1 transient frame analysis: face count + YOLO person/phone detection.

Frames are decoded in memory and are never written to disk by this service.

Face counting used to run through OpenCV's Haar cascade
(haarcascade_frontalface_default.xml). Under real webcam conditions --
uneven lighting, a slight angle, browser-side JPEG compression -- it was
unreliable enough to report zero faces even with people clearly in frame
(person_count from YOLO correctly non-zero on the very same frame), which
silently broke multiple_faces detection (needs face_count > 1) and
face-identity matching (only ever attempted when face_count == 1, so it
never ran at all). Face counting is now delegated to the same
InsightFace/SCRFD detector already used for identity verification (see
app/ai/face/arcface_service.py) -- reusing its cached FaceAnalysis
instance rather than loading a second model, and meaningfully more
accurate than a Haar cascade under the same conditions.
"""
import io
import importlib.util
import os
from functools import lru_cache


class DetectorUnavailable(RuntimeError):
    pass


def detector_readiness() -> dict:
    """Report setup state without loading a model or processing a frame."""
    path = os.getenv("YOLO_MODEL_PATH", "").strip()
    missing = []
    if importlib.util.find_spec("ultralytics") is None: missing.append("ultralytics")
    if importlib.util.find_spec("cv2") is None: missing.append("opencv-python-headless")
    if importlib.util.find_spec("numpy") is None: missing.append("numpy")
    if not path: missing.append("YOLO_MODEL_PATH")
    elif not os.path.isfile(path): missing.append("YOLO model file")
    return {"ready": not missing, "missing": missing, "frame_storage": "disabled"}


@lru_cache(maxsize=1)
def _models():
    try:
        import cv2
        from ultralytics import YOLO
    except ImportError as exc:
        raise DetectorUnavailable("Phase 1 detector dependencies are not installed") from exc
    path = os.getenv("YOLO_MODEL_PATH", "").strip()
    if not path or not os.path.isfile(path):
        raise DetectorUnavailable("YOLO_MODEL_PATH must point to a downloaded local YOLO11 model")
    return cv2, YOLO(path)


def _count_faces(cv2, rgb) -> int:
    """Face count via the same InsightFace/SCRFD detector used for identity
    verification (see app/ai/face/arcface_service.py's _face_app) --
    shares its cached model instance rather than loading a second one.
    Falls back to 0 (never raises) if InsightFace itself isn't installed on
    this deployment; that's already surfaced separately via GET
    /proctoring/admin/face-detector-status, so it doesn't need to also
    block phone/person detection here."""
    try:
        from app.ai.face.arcface_service import _face_app
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        return len(_face_app().get(bgr))
    except Exception:
        return 0


def analyze_frame(raw: bytes) -> dict:
    try:
        from PIL import Image
        import numpy as np
        image = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception as exc:
        raise ValueError("Invalid image frame") from exc
    cv2, yolo = _models()
    rgb = np.asarray(image)
    face_count = _count_faces(cv2, rgb)
    result = yolo.predict(source=rgb, verbose=False, conf=float(os.getenv("PHONE_CONFIDENCE_THRESHOLD", "0.60")))[0]
    names = result.names
    person_count = 0
    phone_confidence = 0.0
    for box in result.boxes:
        label = str(names[int(box.cls[0])]).lower()
        confidence = float(box.conf[0])
        if label == "person": person_count += 1
        if label in {"cell phone", "mobile phone", "phone"}: phone_confidence = max(phone_confidence, confidence)
    return {"face_count": face_count, "person_count": person_count, "phone_detected": phone_confidence > 0, "phone_confidence": round(phone_confidence, 4)}
