"""ArcFace face embedding via InsightFace (pretrained, no custom training).

Lazily loaded: importing this module never fails even if insightface/
onnxruntime aren't installed yet, so the app boots and every other proctoring
feature keeps working. Calling any function without the deps installed raises
DetectorUnavailable with a clear message.
"""
import io
import os
from functools import lru_cache

import numpy as np


class DetectorUnavailable(RuntimeError):
    pass


class FaceQualityError(ValueError):
    """Raised when an image doesn't contain exactly one clear, usable face."""


def arcface_readiness() -> dict:
    """Report setup state without loading the model."""
    import importlib.util
    missing = []
    if importlib.util.find_spec("insightface") is None:
        missing.append("insightface")
    if importlib.util.find_spec("onnxruntime") is None:
        missing.append("onnxruntime")
    if importlib.util.find_spec("cv2") is None:
        missing.append("opencv-python-headless")
    return {"ready": not missing, "missing": missing}


@lru_cache(maxsize=1)
def _face_app():
    try:
        from insightface.app import FaceAnalysis
    except ImportError as exc:
        raise DetectorUnavailable(
            "Face verification dependencies are not installed. "
            "Run: pip install insightface onnxruntime opencv-python-headless"
        ) from exc
    # buffalo_l bundles a pretrained ArcFace recognition model + a
    # pretrained detector (SCRFD). Weights auto-download from InsightFace's
    # model zoo on first run — requires outbound network access once.
    providers = os.getenv("INSIGHTFACE_PROVIDERS", "CPUExecutionProvider").split(",")
    app = FaceAnalysis(name=os.getenv("INSIGHTFACE_MODEL", "buffalo_l"), providers=providers)
    ctx_id = int(os.getenv("INSIGHTFACE_CTX_ID", "-1"))  # -1 = CPU, 0+ = GPU device index
    det_size = int(os.getenv("INSIGHTFACE_DET_SIZE", "640"))
    app.prepare(ctx_id=ctx_id, det_size=(det_size, det_size))
    return app


def _decode_image(raw: bytes) -> np.ndarray:
    try:
        from PIL import Image
        image = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception as exc:
        raise ValueError("Invalid image file") from exc
    import cv2
    rgb = np.asarray(image)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)  # insightface expects BGR


def extract_embedding(raw: bytes) -> tuple[np.ndarray, float]:
    """Detect exactly one face and return (512-d L2-normalized embedding, quality_score).

    Raises FaceQualityError if zero or multiple faces are found, or the
    single face is too small/low-confidence to trust.
    """
    bgr = _decode_image(raw)
    app = _face_app()
    faces = app.get(bgr)
    if len(faces) == 0:
        raise FaceQualityError("No face detected in the image")
    if len(faces) > 1:
        raise FaceQualityError(f"Expected exactly one face, found {len(faces)}")
    face = faces[0]

    det_score = float(getattr(face, "det_score", 1.0))
    min_conf = float(os.getenv("FACE_DETECTION_MIN_CONFIDENCE", "0.50"))
    if det_score < min_conf:
        raise FaceQualityError("Face detection confidence too low; retake the photo in better lighting")

    x1, y1, x2, y2 = face.bbox
    face_width = float(x2 - x1)
    min_width = float(os.getenv("FACE_MIN_WIDTH_PX", "80"))
    if face_width < min_width:
        raise FaceQualityError("Face is too small in the frame; move closer to the camera")

    embedding = np.asarray(face.normed_embedding, dtype=np.float32)  # already L2-normalized
    return embedding, det_score


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    a = a / (np.linalg.norm(a) + 1e-10)
    b = b / (np.linalg.norm(b) + 1e-10)
    return float(np.dot(a, b))
