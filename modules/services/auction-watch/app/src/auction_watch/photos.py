"""Download each lot's thumbnail and full photo once, so the page never waits on a CDN."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import httpx

from .sources.base import Pacer, check_blocked

log = logging.getLogger(__name__)

EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}


def sniff(b: bytes) -> str | None:
    """Some image services answer application/octet-stream; trust the bytes."""
    if b[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return ".webp"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    return None


def stem(site: str, lot_id: str, kind: str) -> str:
    """Relative path without extension; the extension follows the content type."""
    safe = hashlib.sha1(f"{site}:{lot_id}".encode()).hexdigest()[:16]
    return f"{site}/{safe[:2]}/{safe}-{kind}"


async def fetch(http: httpx.AsyncClient, root: Path, pacer: Pacer, url: str, rel_stem: str) -> tuple[str, int]:
    """Fetch url once. Returns (path relative to root, bytes written; 0 when already on disk)."""
    base = root / rel_stem
    for existing in base.parent.glob(base.name + ".*"):
        if existing.suffix != ".part" and existing.stat().st_size > 0:
            return str(existing.relative_to(root)), 0
    await pacer.wait()
    r = await http.get(url)
    check_blocked(r)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "").split(";")[0].strip()
    ext = EXT.get(ctype) or sniff(r.content)
    if ext is None:
        raise RuntimeError(f"not an image ({ctype}): {url}")
    dest = base.with_name(base.name + ext)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = base.with_name(base.name + ".part")
    tmp.write_bytes(r.content)
    tmp.replace(dest)
    return str(dest.relative_to(root)), len(r.content)
