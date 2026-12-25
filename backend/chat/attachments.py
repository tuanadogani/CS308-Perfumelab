"""Which files may be sent in the chat (req 13, 17).

The type is read from the first bytes of the file. The extension and the Content-Type header
come from the sender, so renaming virus.exe to invoice.pdf must not be enough to get in.
SVG is left out on purpose: it is an "image" that can run JavaScript.
"""
import uuid

from django.core.exceptions import ValidationError

MAX_ATTACHMENT_MB = 10
MAX_ATTACHMENT_BYTES = MAX_ATTACHMENT_MB * 1024 * 1024

EXTENSIONS = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}
# HEIC/AVIF photos share the MP4 container ("ftyp"), but most browsers cannot show them.
MP4_BRANDS = {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V ", b"MSNV", b"dash"}


def detect_type(head):
    """MIME type for the first bytes of a file, or None when it is not an allowed type."""
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand == b"qt  ":
            return "video/quicktime"
        return "video/mp4" if brand in MP4_BRANDS else None
    if head.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in head:
        return "video/webm"
    return None


def check_upload(upload):
    """Return the detected MIME type; raise ValidationError when the file is not allowed."""
    if upload.size > MAX_ATTACHMENT_BYTES:
        raise ValidationError(f"Files must be smaller than {MAX_ATTACHMENT_MB} MB.")
    upload.seek(0)
    content_type = detect_type(upload.read(4096))
    upload.seek(0)
    if content_type is None:
        raise ValidationError("Only PDF, image (PNG, JPEG, GIF, WebP) and video (MP4, MOV, WebM) files can be sent.")
    return content_type


def clean_name(name):
    """File name for display: no control characters, at most 150 characters."""
    return "".join(c for c in name if c.isprintable()).strip()[-150:] or "attachment"


def storage_name(content_type):
    """Random name on disk, so file names never collide and never contain user input."""
    return f"{uuid.uuid4().hex}{EXTENSIONS[content_type]}"
