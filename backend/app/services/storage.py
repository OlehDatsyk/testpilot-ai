"""Private storage for run artifacts (screenshots).

* ``database`` (default): bytes in ``artifacts.data``; deleting a run, project or workspace removes them by
  cascade. Durable on hosts without persistent disks (Render free plan).
* ``local``: files under STORAGE_DIR/<workspace>/<run>/<artifact>.jpg; use a persistent volume.

Artifacts are never served from a public path: the API streams them after a workspace membership check.
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Artifact

log = logging.getLogger("testpilot.storage")
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class StorageError(Exception):
    pass


def _root() -> Path:
    return Path(get_settings().storage_dir).resolve()


def sniff_image(data: bytes) -> str | None:
    if data.startswith(JPEG_MAGIC):
        return "image/jpeg"
    if data.startswith(PNG_MAGIC):
        return "image/png"
    return None


def save_artifact(db: Session, workspace_id: uuid.UUID, run_id: uuid.UUID, data: bytes) -> Artifact | None:
    """Store a screenshot. Returns None (and logs) when it is not an image or is too large."""
    s = get_settings()
    content_type = sniff_image(data)
    if content_type is None or len(data) > s.max_screenshot_kb * 1024:
        log.warning("screenshot rejected (type=%s, size=%d)", content_type, len(data))
        return None
    artifact = Artifact(
        id=uuid.uuid4(), workspace_id=workspace_id, run_id=run_id, content_type=content_type, size=len(data)
    )
    if s.storage_backend == "database":
        artifact.data = data
    else:
        key = f"{workspace_id}/{run_id}/{artifact.id}.{'jpg' if content_type == 'image/jpeg' else 'png'}"
        path = (_root() / key).resolve()
        if not path.is_relative_to(_root()):
            raise StorageError("invalid storage key")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        artifact.storage_key = key
    db.add(artifact)
    return artifact


def read_artifact(artifact: Artifact) -> bytes:
    if artifact.data is not None:
        return artifact.data
    if not artifact.storage_key:
        raise StorageError("artifact has no content")
    path = (_root() / artifact.storage_key).resolve()
    if not path.is_relative_to(_root()) or not path.is_file():
        raise StorageError("artifact file is missing")
    return path.read_bytes()


def file_keys(db: Session, **filters: uuid.UUID) -> list[str]:
    """Storage keys of local-backend artifacts matching e.g. run_id=... or workspace_id=..."""
    query = select(Artifact.storage_key).where(Artifact.storage_key != "")
    for name, value in filters.items():
        query = query.where(getattr(Artifact, name) == value)
    return list(db.scalars(query))


def delete_files(keys: list[str]) -> None:
    root = _root()
    for key in keys:
        path = (root / key).resolve()
        if path.is_relative_to(root):
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
