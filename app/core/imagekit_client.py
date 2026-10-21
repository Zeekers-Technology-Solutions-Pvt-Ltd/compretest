"""
ImageKit client helper for uploading user profile pictures.

Configure in project .env:

    IMAGEKIT_PRIVATE_KEY=private_xxx

Optional:

    IMAGEKIT_PUBLIC_KEY=public_xxx
    IMAGEKIT_URL_ENDPOINT=https://ik.imagekit.io/your_imagekit_id

Install:

    python -m pip install -U imagekitio
"""

import os
from pathlib import Path

from dotenv import load_dotenv


# ---------------------------------------------------------
# Environment
# ---------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BASE_DIR / ".env"

load_dotenv(ENV_FILE)


IMAGEKIT_PUBLIC_KEY = os.getenv(
    "IMAGEKIT_PUBLIC_KEY",
    "",
).strip()

IMAGEKIT_PRIVATE_KEY = os.getenv(
    "IMAGEKIT_PRIVATE_KEY",
    "",
).strip()

IMAGEKIT_URL_ENDPOINT = os.getenv(
    "IMAGEKIT_URL_ENDPOINT",
    "",
).strip()


# ---------------------------------------------------------
# ImageKit client
# ---------------------------------------------------------

_client = None


def _get_client():
    """
    Lazily create and return the ImageKit client.
    """

    global _client

    if _client is not None:
        return _client

    if not IMAGEKIT_PRIVATE_KEY:
        raise RuntimeError(
            "ImageKit is not configured. "
            "Set IMAGEKIT_PRIVATE_KEY in the project .env file."
        )

    try:
        from imagekitio import ImageKit
    except ImportError as exc:
        raise RuntimeError(
            "The 'imagekitio' package is not installed. "
            "Run: python -m pip install -U imagekitio"
        ) from exc

    _client = ImageKit(
        private_key=IMAGEKIT_PRIVATE_KEY,
    )

    return _client


# ---------------------------------------------------------
# Configuration check
# ---------------------------------------------------------

def is_configured() -> bool:
    """
    Return True when ImageKit is configured.
    """

    return bool(IMAGEKIT_PRIVATE_KEY)


# ---------------------------------------------------------
# Image signature check
# ---------------------------------------------------------
# Shared by every upload endpoint that accepts images from a browser
# (profile pictures, organization logos, question/option images -- see
# app/routers/auth.py, app/routers/organization.py, app/routers/admin.py).
# `Content-Type` is a client-supplied header and can be spoofed, so this
# checks the actual leading bytes instead -- in particular it makes sure
# nothing claiming to be a JPEG/PNG/GIF/WEBP is actually an SVG (which can
# carry a <script> tag) or some other disguised file type.

_IMAGE_SIGNATURES = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/webp": (b"RIFF",),
}


def is_valid_image(contents: bytes, content_type: str) -> bool:
    """True if `contents` actually looks like the declared `content_type`."""
    if content_type == "image/webp":
        return contents.startswith(b"RIFF") and len(contents) >= 12 and contents[8:12] == b"WEBP"
    return any(contents.startswith(signature) for signature in _IMAGE_SIGNATURES.get(content_type, ()))


# ---------------------------------------------------------
# Filename helper
# ---------------------------------------------------------

def _safe_filename(filename: str) -> str:
    """
    Sanitize uploaded filename.
    """

    filename = filename or "profile.jpg"

    safe_name = "".join(
        character
        for character in filename
        if character.isalnum() or character in "._-"
    )

    if not safe_name:
        return "profile.jpg"

    return safe_name


# ---------------------------------------------------------
# Profile picture upload
# ---------------------------------------------------------

def upload_profile_picture(
    file_bytes: bytes,
    filename: str,
    user_id: int,
) -> str:
    """
    Upload a profile picture to ImageKit.

    Returns:
        str: Public ImageKit URL.

    Raises:
        RuntimeError: If upload fails.
    """

    if not file_bytes:
        raise RuntimeError(
            "Cannot upload an empty profile picture."
        )

    client = _get_client()

    safe_name = _safe_filename(filename)

    upload_filename = (
        f"user-{user_id}-{safe_name}"
    )

    try:
        result = client.files.upload(
            file=file_bytes,
            file_name=upload_filename,
            folder="/quizv2/profile-pictures/",
            use_unique_file_name=True,
        )

    except Exception as exc:
        raise RuntimeError(
            f"ImageKit upload failed: {exc}"
        ) from exc

    url = getattr(result, "url", None)

    if not url:
        raise RuntimeError(
            "ImageKit upload succeeded, "
            "but no URL was returned."
        )

    return str(url)


# ---------------------------------------------------------
# Organization logo upload
# ---------------------------------------------------------

def upload_organization_logo(
    file_bytes: bytes,
    filename: str,
    organization_id: int,
) -> str:
    """
    Upload an organization's logo to ImageKit.

    Returns:
        str: Public ImageKit URL.

    Raises:
        RuntimeError: If upload fails.
    """

    if not file_bytes:
        raise RuntimeError(
            "Cannot upload an empty logo."
        )

    client = _get_client()

    safe_name = _safe_filename(filename)

    upload_filename = (
        f"org-{organization_id}-{safe_name}"
    )

    try:
        result = client.files.upload(
            file=file_bytes,
            file_name=upload_filename,
            folder="/quizv2/organization-logos/",
            use_unique_file_name=True,
        )

    except Exception as exc:
        raise RuntimeError(
            f"ImageKit upload failed: {exc}"
        ) from exc

    url = getattr(result, "url", None)

    if not url:
        raise RuntimeError(
            "ImageKit upload succeeded, "
            "but no URL was returned."
        )

    return str(url)


# ---------------------------------------------------------
# Question / option image upload (Question Customization module)
# ---------------------------------------------------------

def _do_upload(file_bytes: bytes, upload_filename: str, folder: str) -> str:
    """
    Shared upload path for question + option images.

    `upload_filename` is always built from safe, server-controlled parts
    (ids + a sanitized fragment of the original name via _safe_filename)
    and `use_unique_file_name=True` is always set, so the caller's
    filename is never trusted as-is and can never collide with another
    upload.

    Raises:
        RuntimeError: If upload fails.
    """

    if not file_bytes:
        raise RuntimeError("Cannot upload an empty image.")

    client = _get_client()

    try:
        result = client.files.upload(
            file=file_bytes,
            file_name=upload_filename,
            folder=folder,
            use_unique_file_name=True,
        )
    except Exception as exc:
        raise RuntimeError(
            f"ImageKit upload failed: {exc}"
        ) from exc

    url = getattr(result, "url", None)

    if not url:
        raise RuntimeError(
            "ImageKit upload succeeded, "
            "but no URL was returned."
        )

    return str(url)


def upload_question_image(
    file_bytes: bytes,
    filename: str,
    quiz_id: int,
    question_id: int,
) -> str:
    """
    Upload a question's image to ImageKit.

    Returns:
        str: Public ImageKit URL.

    Raises:
        RuntimeError: If upload fails.
    """

    safe_name = _safe_filename(filename or "question.jpg")
    upload_filename = f"quiz-{quiz_id}-question-{question_id}-{safe_name}"
    return _do_upload(file_bytes, upload_filename, folder="/quizv2/question-images/")


def upload_option_image(
    file_bytes: bytes,
    filename: str,
    quiz_id: int,
    question_id: int,
    option_index: int,
) -> str:
    """
    Upload the image for one answer option to ImageKit.

    Returns:
        str: Public ImageKit URL.

    Raises:
        RuntimeError: If upload fails.
    """

    safe_name = _safe_filename(filename or "option.jpg")
    upload_filename = f"quiz-{quiz_id}-question-{question_id}-option-{option_index}-{safe_name}"
    return _do_upload(file_bytes, upload_filename, folder="/quizv2/option-images/")


# ---------------------------------------------------------
# Paper-ingested question diagram upload (Previous-Year Paper Ingestion)
# ---------------------------------------------------------

def upload_paper_question_diagram(
    file_bytes: bytes,
    paper_id: int,
    question_id: int,
) -> str:
    """
    Upload a diagram cropped from a previous-year paper's source PDF
    (see app/services/paper_page_render.py::render_page_region_to_png_bytes)
    to ImageKit.

    A dedicated function/folder rather than reusing upload_question_image
    -- a paper-ingested draft question has no quiz_id yet (quiz_id=None
    until it's approved and added to a quiz, see
    app/services/paper_persistence.py::build_question_kwargs), so
    upload_question_image's quiz-{quiz_id}-... filename convention
    doesn't fit here.

    Returns:
        str: Public ImageKit URL.

    Raises:
        RuntimeError: If upload fails.
    """

    upload_filename = f"paper-{paper_id}-question-{question_id}-diagram.png"
    return _do_upload(file_bytes, upload_filename, folder="/quizv2/paper-diagrams/")