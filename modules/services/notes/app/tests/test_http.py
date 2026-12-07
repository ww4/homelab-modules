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


def test_the_page_is_always_revalidated(tmp_path: Path) -> None:
    """The page was served with Last-Modified: 1970 (a Nix store mtime), which
    browsers took as "fresh for years": installed apps never got a new
    version, however often they were reopened (2026-12-07). It must be
    no-cache (ask first) — not no-store, or the worker could not keep it for
    offline use."""
    c = _client(tmp_path)
    for url in ("/", "/manifest.webmanifest"):
        r = c.get(url)
        assert r.status_code == 200, url
        assert r.headers.get("cache-control") == "no-cache", url


def test_listing_and_note_carry_the_same_rev(tmp_path: Path) -> None:
    """The device compares revs to know which of its copies are stale."""
    c = _client(tmp_path)
    listed = {n["id"]: n for n in c.get("/api/notes").json()["notes"]}
    one = c.get("/api/note?id=Notes/Med.md").json()
    assert listed["Notes/Med.md"]["rev"] == one["rev"]
    saved = c.put("/api/notes", json={"id": "Notes/Med.md", "body": one["body"] + "\nRob 12am",
                                      "base": one["body"]}).json()
    assert saved["rev"] != one["rev"]
    assert c.get("/api/note?id=Notes/Med.md").json()["rev"] == saved["rev"]


def test_bodies_in_bulk_skip_what_is_gone_or_out_of_scope(tmp_path: Path) -> None:
    c = _client(tmp_path)
    got = c.post("/api/bodies", json={"ids": ["Notes/Med.md", "Notes/Nope.md", "../etc/passwd"]}).json()
    assert list(got["bodies"]) == ["Notes/Med.md"]
    assert got["bodies"]["Notes/Med.md"]["body"].startswith("Prednisone")


def test_the_page_is_stamped_with_the_build_the_server_reports(tmp_path: Path) -> None:
    """An open tab compares its stamp with /api/version to know it is old."""
    c = _client(tmp_path)
    build = c.get("/api/version").json()["build"]
    page = c.get("/").text
    assert "__NOTES_BUILD__" not in page
    assert f'var BUILD = "{build}"' in page


def test_a_stale_overwrite_becomes_a_conflicting_copy(tmp_path: Path) -> None:
    """Nothing refused, nothing overwritten: the original stays, the incoming
    text is kept as its own note, linked back for a person to reconcile."""
    c = _client(tmp_path)
    before = c.get("/api/note?id=Notes/Med.md").json()["body"]
    r = c.put("/api/notes", json={"id": "Notes/Med.md", "title": "Med schedule", "body": "stale copy"})
    assert r.status_code == 200
    out = r.json()
    assert out["conflict_copy"] is True and out["id"] != "Notes/Med.md"
    assert out["conflict_of"] == "Notes/Med.md"
    assert c.get("/api/note?id=Notes/Med.md").json()["body"] == before
    copy = c.get("/api/note?id=" + out["id"]).json()
    assert copy["body"] == "stale copy" and "conflicting copy" in copy["title"]
    # The out-of-date page adopts the copy's id, so its next save goes there.
    assert c.put("/api/notes", json={"id": out["id"], "body": "stale copy\nmore"}).status_code == 200
    assert c.get("/api/note?id=Notes/Med.md").json()["body"] == before


def test_colliding_edits_keep_the_original_and_copy_the_save(tmp_path: Path) -> None:
    c = _client(tmp_path)
    base = c.get("/api/note?id=Notes/Med.md").json()["body"]
    c.put("/api/notes", json={"id": "Notes/Med.md", "body": base.replace("10pm", "11pm"), "base": base})
    out = c.put("/api/notes", json={"id": "Notes/Med.md", "body": base.replace("10pm", "9pm"),
                                    "base": base}).json()
    assert out["conflict_copy"] is True
    assert "11pm" in c.get("/api/note?id=Notes/Med.md").json()["body"]
    assert "9pm" in c.get("/api/note?id=" + out["id"]).json()["body"]


def test_two_additions_still_merge_in_place(tmp_path: Path) -> None:
    c = _client(tmp_path)
    base = c.get("/api/note?id=Notes/Med.md").json()["body"]
    c.put("/api/notes", json={"id": "Notes/Med.md", "body": base + "\nRob 12am", "base": base})
    out = c.put("/api/notes", json={"id": "Notes/Med.md", "body": base + "\nPred 7am", "base": base}).json()
    assert not out.get("conflict_copy") and out["merged"] is True
    body = c.get("/api/note?id=Notes/Med.md").json()["body"]
    assert "Rob 12am" in body and "Pred 7am" in body
