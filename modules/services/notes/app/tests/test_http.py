"""HTTP-level behaviour the front end depends on to work offline."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from notes.app import create_app
from notes.config import Settings


def _client(tmp_path: Path) -> TestClient:
    (tmp_path / "Notes").mkdir()
    (tmp_path / "Notes" / "Med.md").write_text("# Med schedule\n\nPrednisone 10pm\n")
    return TestClient(create_app(Settings(space_dir=str(tmp_path))))


def test_api_answers_are_never_http_cached(tmp_path: Path) -> None:
    """A cached /api/note is the note minus everything saved since it was
    last opened. Offline, the browser hands that back as if it were real
    (2026-12-07), and the page's own up-to-date copy is never consulted."""
    c = _client(tmp_path)
    for url in ("/api/notes", "/api/note?id=Notes/Med.md"):
        r = c.get(url)
        assert r.status_code == 200, url
        assert r.headers.get("cache-control") == "no-store", url


def test_the_app_shell_is_still_cacheable(tmp_path: Path) -> None:
    """Only the API is no-store: the page itself must keep loading offline."""
    r = _client(tmp_path).get("/")
    assert r.status_code == 200
    assert "no-store" not in (r.headers.get("cache-control") or "")
