"""Validated, tenant-safe file upload storage and serving helpers."""

import os
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404

DOC_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt"}
IMG_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_DOC_BYTES = 5 * 1024 * 1024
MAX_IMG_BYTES = 2 * 1024 * 1024


def _sniff_ok(ext, head):
    if ext == ".pdf":
        return head.startswith(b"%PDF-")
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == ".txt":
        return b"\x00" not in head
    return False


def validate_upload(uploaded, kind="doc"):
    if not uploaded:
        return uploaded
    ext = Path(uploaded.name or "").suffix.lower()
    allowed = IMG_EXTENSIONS if kind == "img" else DOC_EXTENSIONS
    limit = MAX_IMG_BYTES if kind == "img" else MAX_DOC_BYTES
    if ext not in allowed:
        raise ValidationError(
            "Unsupported file type. Allowed: " + ", ".join(sorted(allowed))
        )
    if uploaded.size > limit:
        raise ValidationError(f"File too large. Max {limit // (1024 * 1024)} MB.")
    pos = uploaded.tell()
    head = uploaded.read(16)
    uploaded.seek(pos)
    if not _sniff_ok(ext, head):
        raise ValidationError("File content does not match its extension.")
    return uploaded


def _build_path(folder, filename):
    ext = Path(filename or "").suffix.lower()
    if ext not in DOC_EXTENSIONS:
        ext = ".bin"
    return f"{folder}/{uuid.uuid4().hex}{ext}"


def LESSON_PATH(instance, filename):
    return _build_path("lessons", filename)


def ASSIGNMENT_PATH(instance, filename):
    return _build_path("assignments", filename)


def SUBMISSION_PATH(instance, filename):
    return _build_path("submissions", filename)


def PHOTO_PATH(instance, filename):
    return _build_path("photos", filename)


def serve_protected_file(file_field, as_attachment=True):
    if not file_field or not file_field.name:
        raise Http404
    base = Path(settings.MEDIA_ROOT).resolve()
    target = (base / file_field.name).resolve()
    if not str(target).startswith(str(base) + os.sep) or not target.is_file():
        raise Http404
    ext = target.suffix.lower()
    mime = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".txt": "text/plain; charset=utf-8",
    }.get(ext, "application/octet-stream")
    resp = FileResponse(
        open(target, "rb"),
        content_type=mime,
        as_attachment=as_attachment,
        filename=target.name,
    )
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
