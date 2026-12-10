"""A path is not an identity: a note another writer moved or renamed must
still receive the edit a device made to it.

2026-12-09: a new list was written to Inbox/, the daybook filed it into
Notes/, and a phone still holding the Inbox/ path saved an edit. The save
404'd, the retry made a second note, and the list existed twice -- one copy
with the new line, one without.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from notes import store
from notes.app import create_app
from notes.config import Settings

LIST = "\n".join(f"- [ ] item {i}" for i in range(1, 13))


def _client(tmp_path: Path) -> TestClient:
    for d in ("Notes", "Inbox", "Keep"):
        (tmp_path / d).mkdir()
    return TestClient(create_app(Settings(space_dir=str(tmp_path))))


def _files(space: Path) -> set[str]:
    return {p.relative_to(space).as_posix() for p in space.rglob("*.md")}


def _move(space: Path, src: str, dst: str) -> None:
    (space / dst).parent.mkdir(parents=True, exist_ok=True)
    shutil.move(space / src, space / dst)


# ---- where new notes go, and the ids they carry ----

def test_a_new_note_is_made_in_notes_with_an_id(tmp_path: Path) -> None:
    c = _client(tmp_path)
    out = c.post("/api/notes", json={"title": "Errands", "body": LIST}).json()
    assert out["id"].startswith("Notes/")
    assert out["uid"] and len(out["uid"]) == 16
    assert f"id: {out['uid']}" in (tmp_path / out["id"]).read_text()


def test_a_keep_note_uses_its_keep_id(tmp_path: Path) -> None:
    (tmp_path / "Keep").mkdir()
    (tmp_path / "Keep" / "k.md").write_text("---\nkeep_id: 1700000000000000\n---\n\nbody\n")
    assert store.read(tmp_path, "Keep/k.md").uid == "1700000000000000"


# ---- a save to a moved note ----

def test_a_save_to_a_moved_note_lands_in_the_moved_file(tmp_path: Path) -> None:
    c = _client(tmp_path)
    n = c.post("/api/notes", json={"title": "Errands", "body": LIST}).json()
    _move(tmp_path, n["id"], "Notes/Filed errands.md")
    before = _files(tmp_path)
    out = c.put("/api/notes", json={"id": n["id"], "uid": n["uid"], "title": "Errands",
                                    "body": LIST + "\n- [ ] item 13", "base": LIST}).json()
    assert out["id"] == "Notes/Filed errands.md"
    assert out["moved_from"] == n["id"]
    assert "item 13" in (tmp_path / "Notes/Filed errands.md").read_text()
    assert _files(tmp_path) == before               # no second copy


def test_the_daybook_move_from_inbox(tmp_path: Path) -> None:
    """The incident's exact shape: Inbox/<date> X.md filed verbatim to Notes/."""
    c = _client(tmp_path)
    uid = store.new_uid()
    (tmp_path / "Inbox" / "2026-01-02 Films.md").write_text(f"---\nid: {uid}\n---\n\n# Films\n\n{LIST}\n")
    _move(tmp_path, "Inbox/2026-01-02 Films.md", "Notes/2026-01-02 Films.md")
    out = c.put("/api/notes", json={"id": "Inbox/2026-01-02 Films.md", "uid": uid, "title": "Films",
                                    "body": LIST + "\n- [ ] added", "base": LIST}).json()
    assert out["id"] == "Notes/2026-01-02 Films.md" and not out.get("orphan_copy")
    assert _files(tmp_path) == {"Notes/2026-01-02 Films.md"}


def test_a_save_to_a_renamed_note_lands_in_the_renamed_file(tmp_path: Path) -> None:
    c = _client(tmp_path)
    n = c.post("/api/notes", json={"title": "Errands", "body": LIST}).json()
    _move(tmp_path, n["id"], "Notes/Saturday errands.md")
    out = c.put("/api/notes", json={"id": n["id"], "uid": n["uid"],
                                    "body": LIST.replace("[ ] item 3", "[x] item 3"), "base": LIST}).json()
    assert out["id"] == "Notes/Saturday errands.md"
    assert "[x] item 3" in (tmp_path / "Notes/Saturday errands.md").read_text()
    assert len(_files(tmp_path)) == 1


def test_a_moved_note_merges_with_edits_made_since(tmp_path: Path) -> None:
    """Found at its new path, the save still merges against what is there."""
    c = _client(tmp_path)
    n = c.post("/api/notes", json={"title": "Errands", "body": LIST}).json()
    _move(tmp_path, n["id"], "Notes/Moved.md")
    c.put("/api/notes", json={"id": "Notes/Moved.md", "body": LIST + "\n- [ ] theirs", "base": LIST})
    c.put("/api/notes", json={"id": n["id"], "uid": n["uid"], "body": LIST + "\n- [ ] mine", "base": LIST})
    body = store.read(tmp_path, "Notes/Moved.md").body
    assert "theirs" in body and "mine" in body


def test_a_pin_follows_a_moved_note_too(tmp_path: Path) -> None:
    c = _client(tmp_path)
    n = c.post("/api/notes", json={"title": "Errands", "body": LIST}).json()
    _move(tmp_path, n["id"], "Notes/Moved.md")
    assert c.put("/api/notes", json={"id": n["id"], "uid": n["uid"], "pinned": True}).json()["id"] == "Notes/Moved.md"
    # With nothing to go on, a pin is still a 404 -- there is no text to keep.
    assert c.put("/api/notes", json={"id": "Notes/Nope.md", "pinned": True}).status_code == 404


def test_opening_a_moved_note_finds_it(tmp_path: Path) -> None:
    c = _client(tmp_path)
    n = c.post("/api/notes", json={"title": "Errands", "body": LIST}).json()
    _move(tmp_path, n["id"], "Notes/Moved.md")
    assert c.get("/api/note", params={"id": n["id"]}).status_code == 404
    out = c.get("/api/note", params={"id": n["id"], "uid": n["uid"]}).json()
    assert out["id"] == "Notes/Moved.md" and out["moved_from"] == n["id"]


def test_a_path_taken_by_a_different_note_is_not_written(tmp_path: Path) -> None:
    """A move frees a path, and a NEW note can take it. The id says which is
    which, so the edit goes to the note it was made to."""
    c = _client(tmp_path)
    n = c.post("/api/notes", json={"title": "Errands", "body": LIST}).json()
    _move(tmp_path, n["id"], "Notes/Moved.md")
    other = store.new_uid()
    (tmp_path / n["id"]).write_text(f"---\nid: {other}\n---\n\nsomething else entirely\n")
    out = c.put("/api/notes", json={"id": n["id"], "uid": n["uid"],
                                    "body": LIST + "\n- [ ] x", "base": LIST}).json()
    assert out["id"] == "Notes/Moved.md"
    assert (tmp_path / n["id"]).read_text().endswith("something else entirely\n")


# ---- notes with no id: found by content, the way git finds a rename ----

def test_a_note_without_an_id_is_found_by_its_content(tmp_path: Path) -> None:
    c = _client(tmp_path)
    (tmp_path / "Notes" / "Moved.md").write_text(f"# Errands\n\n{LIST}\n")
    out = c.put("/api/notes", json={"id": "Inbox/Gone.md", "title": "Errands",
                                    "body": LIST + "\n- [ ] item 13", "base": LIST}).json()
    assert out["id"] == "Notes/Moved.md" and out["moved_from"] == "Inbox/Gone.md"
    assert "item 13" in (tmp_path / "Notes/Moved.md").read_text()
    assert len(_files(tmp_path)) == 1


def test_two_close_matches_are_not_guessed_between(tmp_path: Path) -> None:
    """Ambiguous: the save becomes a MARKED copy, and neither note is touched."""
    c = _client(tmp_path)
    (tmp_path / "Notes" / "A.md").write_text(LIST + "\n- [ ] only in a\n")
    (tmp_path / "Notes" / "B.md").write_text(LIST + "\n- [ ] only in b\n")
    before = {f: (tmp_path / f).read_text() for f in ("Notes/A.md", "Notes/B.md")}
    out = c.put("/api/notes", json={"id": "Inbox/Gone.md", "title": "Errands",
                                    "body": LIST + "\n- [ ] new", "base": LIST}).json()
    assert out["orphan_copy"] is True
    assert out["orphan_of"] == "Inbox/Gone.md"
    assert "recovered copy" in out["title"]
    assert {f: (tmp_path / f).read_text() for f in before} == before
    assert "- [ ] new" in store.read(tmp_path, out["id"]).body


def test_a_deleted_note_keeps_the_edit_as_a_marked_copy(tmp_path: Path) -> None:
    c = _client(tmp_path)
    out = c.put("/api/notes", json={"id": "Notes/Gone.md", "uid": store.new_uid(), "title": "Errands",
                                    "body": "the words", "base": "old words"}).json()
    assert out["orphan_copy"] is True and out["orphan_of"] == "Notes/Gone.md"
    assert out["id"].startswith("Notes/") and "recovered copy" in out["title"]
    # Kept: the mark comes off, the note stays.
    kept = c.put("/api/notes", json={"id": out["id"], "unmark": True}).json()
    assert kept["orphan_of"] == "" and store.read(tmp_path, out["id"]).body == "the words"


def test_a_short_note_is_not_matched_by_content(tmp_path: Path) -> None:
    """Two lines alike say nothing: "milk" is identical to any other "milk"."""
    c = _client(tmp_path)
    (tmp_path / "Notes" / "Other.md").write_text("milk\neggs\n")
    out = c.put("/api/notes", json={"id": "Notes/Gone.md", "body": "milk\neggs\nbread",
                                    "base": "milk\neggs"}).json()
    assert out["orphan_copy"] is True
    assert (tmp_path / "Notes/Other.md").read_text() == "milk\neggs\n"


def test_a_lookalike_with_a_different_id_is_a_different_note(tmp_path: Path) -> None:
    c = _client(tmp_path)
    (tmp_path / "Notes" / "Twin.md").write_text(f"---\nid: {store.new_uid()}\n---\n\n{LIST}\n")
    out = c.put("/api/notes", json={"id": "Notes/Gone.md", "uid": store.new_uid(),
                                    "body": LIST + "\n- [ ] x", "base": LIST}).json()
    assert out["orphan_copy"] is True
    assert "- [ ] x" not in (tmp_path / "Notes/Twin.md").read_text()


# ---- the one-time backfill ----

def test_backfill_adds_one_line_and_changes_nothing_else(tmp_path: Path) -> None:
    files = {
        "Notes/plain.md": "# Plain\n\nno frontmatter\n\n\n",
        "Notes/fm.md": "---\ndate: 2026-01-02\ntags: 'quoted, style'\n---\n\nbody\n",
        "Notes/empty-fm.md": "---\n---\nbody under an empty block",
        "Keep/k.md": "---\nkeep_id: 1700000000000001\n---\n\nkeep body\n",
        "Notes/has.md": "---\nid: abc\n---\nx\n",
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    before = {rel: store.read(tmp_path, rel) for rel in files}
    done = dict(store.backfill_ids(tmp_path))
    assert set(done) == {"Notes/plain.md", "Notes/fm.md", "Notes/empty-fm.md"}
    for rel, text in files.items():
        now = (tmp_path / rel).read_text()
        if rel not in done:
            assert now == text
            continue
        # Exactly one line more, and it is the id.
        added = [l for l in now.split("\n") if l not in text.split("\n")]
        assert added == [f"id: {done[rel]}"] or (rel != "Notes/fm.md" and set(added) <= {f"id: {done[rel]}", "---"})
        after = store.read(tmp_path, rel)
        assert (after.title, after.body, after.date[:4]) == (before[rel].title, before[rel].body, before[rel].date[:4])
        assert after.uid == done[rel]
    assert (tmp_path / "Notes/fm.md").read_text() == \
        f"---\ndate: 2026-01-02\ntags: 'quoted, style'\nid: {done['Notes/fm.md']}\n---\n\nbody\n"
    assert (tmp_path / "Notes/plain.md").read_text() == \
        f"---\nid: {done['Notes/plain.md']}\n---\n# Plain\n\nno frontmatter\n\n\n"
    assert store.backfill_ids(tmp_path) == []        # once is enough


def test_backfill_keeps_the_date_of_a_note_dated_by_its_file(tmp_path: Path) -> None:
    import os
    p = tmp_path / "Notes" / "old.md"
    p.parent.mkdir(parents=True)
    p.write_text("an old note with no date key\n")
    os.utime(p, (1_600_000_000, 1_600_000_000))
    before = store.read(tmp_path, "Notes/old.md").date
    store.backfill_ids(tmp_path)
    assert store.read(tmp_path, "Notes/old.md").date == before == "2020-09-13"
