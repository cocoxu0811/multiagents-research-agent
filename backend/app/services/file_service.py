"""File upload and management service."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from fastapi import UploadFile

from app.config import get_settings

ALLOWED_EXTENSIONS = {".csv", ".parquet", ".pq", ".xlsx"}


async def save_upload(file: UploadFile) -> tuple[str, str]:
    """Save an uploaded file and return (file_id, file_path).

    Raises ValueError for invalid file types or oversized files.
    """
    settings = get_settings()
    upload_dir = Path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)

    ext = Path(file.filename or "data.csv").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    file_id = uuid.uuid4().hex[:12]
    safe_name = f"{file_id}{ext}"
    dest = upload_dir / safe_name

    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)

    size_mb = dest.stat().st_size / (1024 * 1024)
    if size_mb > settings.max_upload_size_mb:
        dest.unlink()
        raise ValueError(f"File too large ({size_mb:.1f} MB). Max: {settings.max_upload_size_mb} MB")

    return file_id, str(dest.resolve())
