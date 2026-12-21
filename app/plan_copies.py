"""
Copies of the floor-plan pictures this machine has already verified (11 Dec 2026).

`show_plan` downloads the floor's picture from the sales app (~750 KB) and
checks its sha256 against the one pinned in the project's asset manifest. On
the robot that download was most of the wait: show_plan p50 3.1 s, p90 4.6 s
(10 calls), the picture alone 0.4-1.8 s, again whenever the last look was more
than five minutes ago -- for bytes that must equal a hash we already hold.

So the bytes are kept here, one file per sha256. A copy is read back only if
it still hashes to its own name, and the name asked for is always the
manifest's pin -- exactly the check a download gets, so a copy can never show
a picture a download would not have. What a copy cannot know is that the sales
app has since replaced the picture behind that path, or taken it down;
units._verified_plan_asset asks in the background and drops the copy when it
has, so the plan is blocked as before until the two agree again.

Nothing here raises: a full or read-only disk means downloading, as before.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path

from app.config import settings

logger = logging.getLogger("condo_voice.plan_copies")

#: The most a floor plan may be (units._verified_plan_asset's own limit).
MAX_BYTES = 20 * 1024 * 1024
#: Eight floors, and room for the pictures of one manifest update.
MAX_FILES = 24

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def _path(sha256: str) -> Path:
    return Path(settings.plan_picture_dir) / (sha256 + ".webp")


def read(sha256: object) -> bytes | None:
    """The picture whose bytes hash to `sha256`, or None."""
    if not isinstance(sha256, str) or not _SHA256.fullmatch(sha256):
        return None
    path = _path(sha256)
    try:
        if not 0 < path.stat().st_size <= MAX_BYTES:
            return None
        body = path.read_bytes()
    except OSError:
        return None
    if hashlib.sha256(body).hexdigest() != sha256:
        logger.warning("floor plan copy %s... no longer matches its own hash -- not used", sha256[:12])
        return None
    return body


def save(sha256: object, body: bytes) -> bool:
    """Keep a picture that was just verified. True when it is on disk."""
    if (not isinstance(sha256, str) or not _SHA256.fullmatch(sha256) or not 0 < len(body) <= MAX_BYTES
            or hashlib.sha256(body).hexdigest() != sha256):
        return False
    path = _path(sha256)
    part = path.with_name("%s.%d.part" % (path.name, os.getpid()))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(body)
        os.replace(part, path)          # never half a picture, whatever stops it
    except OSError as exc:
        logger.warning("floor plan copy not kept (%s)", type(exc).__name__)
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    _sweep()
    return True


def drop(sha256: object) -> None:
    """The sales app no longer serves this picture: forget it, so a restart
    does not bring it back either."""
    if isinstance(sha256, str) and _SHA256.fullmatch(sha256):
        try:
            _path(sha256).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("floor plan copy not removed (%s)", type(exc).__name__)


def _sweep() -> None:
    """Pictures of manifests long past."""
    try:
        files = sorted(Path(settings.plan_picture_dir).glob("*.webp"), key=lambda p: p.stat().st_mtime)
        for old in files[:-MAX_FILES]:
            old.unlink(missing_ok=True)
    except OSError:
        pass
