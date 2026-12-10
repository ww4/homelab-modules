"""HTTP API + the single-page front end.

Unauthenticated by design, exactly like the SilverBullet vhost it sits beside:
the perimeter is whatever gates the vhost in front of it (see the README),
and adding a login here would reintroduce the friction that made the notes
app go unused in the first place (decided 2026-07-09).

There are no accounts and there will not be. This app has no per-note
permissions to express, so access is all-or-nothing — and a reverse proxy
does all-or-nothing better than we could, before a request reaches Python.
What it does support is BELIEVING a proxy that has already authenticated
someone (``trust_proxy_auth``): that name then becomes the identity that
archives and pins notes, so authentication and attribution are one thing
instead of two stacked on each other.

Note ids travel in the request BODY rather than the URL path. An id is a
space-relative path like ``Keep/2017-03-04 Camping kit.md`` — spaces,
unicode and slashes in a path segment make URL-encoded ids a source of
mismatched-decoding bugs, and nothing here needs REST-shaped URLs.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from . import keep, merge, paths, store, users
from .config import Settings

log = logging.getLogger("notes")

# Who is using this browser. Not authentication -- there is nothing here to
# protect, and the owner explicitly did not want accounts. It replaces Google
# Keep's "add collaborator", which is annoying to live with for years: the point
# is attribution between two people who already trust each other, so a cookie
# the browser sets for itself is the right weight. An unknown device stays
# unlabelled, which reads as the owner and preserves the 545 notes predating this.
WHO_COOKIE = "notes_who"
WHO_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


def normalize_who(raw: str | None) -> str | None:
    """Any sign-in string reduced to a candidate user id. A SUGGESTION only."""
    return users.make_username(raw)


def raw_identity(request: Request, cfg: Settings) -> str | None:
    """The sign-in string as it arrived, before any account is matched.

    Either what a trusted proxy says, or what this browser has previously
    said it is. Not an account on its own: ``users.People.resolve`` decides
    whether anybody claims it.
    """
    return (proxy_raw(request, cfg) or (request.cookies.get(WHO_COOKIE) or "").strip()) or None


def proxy_raw(request: Request, cfg: Settings) -> str | None:
    """The sign-in an upstream proxy says this is — only when told to believe it.

    ⚠️ This header is trustworthy ONLY because nothing can reach the port
    except the proxy. If the app is directly reachable, anyone can send it.
    ``trust_proxy_auth`` is therefore opt-in, and ``main()`` refuses to bind a
    public address without either it or an explicit override.
    """
    if not cfg.trust_proxy_auth:
        return None
    return (request.headers.get(cfg.auth_user_header) or "").strip() or None


def proxy_name(request: Request, cfg: Settings) -> str | None:
    """A human-readable name the proxy offers, if it sends one."""
    if not cfg.trust_proxy_auth:
        return None
    return (request.headers.get(cfg.auth_name_header) or "").strip() or None


def who(request: Request, cfg: Settings, ppl: users.People | None = None) -> str | None:
    """The user id this request belongs to, or None when nobody claims it.

    The proxy's word outranks the cookie: a cookie is a claim the browser
    makes about itself, which is the right weight when there is nothing to
    protect, but once something has actually authenticated the person that
    answer wins.
    """
    raw = raw_identity(request, cfg)
    if ppl is not None:
        u = ppl.resolve(raw)
        return u.username if u else None
    return normalize_who(raw)


def viewer_for(request: Request, cfg: Settings, me: str | None,
               ppl: users.People | None = None) -> str:
    """Whose feed the listing is built for.

    ``?me=`` exists so one browser can preview another person's wall, and so
    the service worker's cache entry is keyed per person rather than shared.
    It is a QUERY PARAMETER, so it must never outrank an authenticated
    sign-in — otherwise proxy auth would be bypassable with a URL.
    """
    if proxy_raw(request, cfg):
        return who(request, cfg, ppl) or store.HUMAN
    if me and WHO_RE.match(me):
        return me
    return who(request, cfg, ppl) or store.HUMAN


STATIC = Path(__file__).parent / "static"


class NoteRef(BaseModel):
    id: str = Field(min_length=1, max_length=1024)


class NoteWrite(NoteRef):
    title: str | None = Field(default=None, max_length=500)
    body: str | None = Field(default=None, max_length=1_000_000)
    pinned: bool | None = None
    archived: bool | None = None
    shared: bool | None = None
    order: int | None = Field(default=None, ge=-1, le=100000)
    category: str | None = Field(default=None, max_length=60)
    author: str | None = Field(default=None, max_length=40)
    # The body this edit started from. Present, it makes a save a MERGE when
    # someone else wrote in between, instead of overwriting them.
    base: str | None = Field(default=None, max_length=1_000_000)
    # The note's persistent id. The path in `id` is only where the device
    # last saw the note; this is how it is found after a move or rename.
    uid: str | None = Field(default=None, max_length=64)
    # Clears the "recovered copy" mark: the person has decided to keep it.
    unmark: bool | None = None


class BodiesReq(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=200)


class NoteNew(BaseModel):
    title: str = Field(default="", max_length=500)
    body: str = Field(default="", max_length=1_000_000)


class KeepApply(BaseModel):
    token: str = Field(min_length=8, max_length=64)
    archive_all: bool = False
    # Per conflict, keyed by keep id: "here" keeps this copy, "keep" takes
    # Keep's, "both" keeps both. Anything not named takes `default`.
    choices: dict[str, str] = Field(default_factory=dict, max_length=5000)
    default: str = "here"


class UserNew(BaseModel):
    username: str | None = Field(default=None, max_length=32)
    name: str = Field(default="", max_length=60)        # display name, optional
    emails: list[str] | None = Field(default=None, max_length=10)
    claim_sign_in: bool = True


class UserWrite(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    name: str | None = Field(default=None, max_length=60)
    add_emails: list[str] | None = Field(default=None, max_length=10)
    remove_emails: list[str] | None = Field(default=None, max_length=10)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    space = Path(cfg.space_dir)
    # One module-level default rather than threading it through every call:
    # it is read in a dozen places and never changes after start-up.
    store.HUMAN = users.make_username(cfg.default_author) or store.HUMAN
    app = FastAPI(title="Notes", docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def _api_no_store(request: Request, call_next):
        """Never let a browser's HTTP cache answer for the API.

        Offline, a cached GET /api/note is the note as it was when last
        OPENED, minus everything saved since, and it arrives looking like a
        real answer, so the page never falls back to its own up-to-date copy
        (Firefox's offline mode does exactly this). The service worker keeps
        the listing through the Cache API, which this header does not affect.
        """
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(paths.PathError)
    async def _path_error(_request, exc: paths.PathError):
        # Deliberately terse: the client never needs to learn which of the
        # three scope conditions it tripped. Without this an out-of-scope id
        # is a 500 with a traceback in the journal — the boundary still holds,
        # but it says so by crashing, which is neither quiet nor useful.
        log.warning("rejected out-of-scope path: %s", exc)
        return JSONResponse({"error": "no such note"}, status_code=404)

    def roster() -> users.People:
        return users.load(space, paths.PEOPLE_FILE)

    def save_roster(ppl: users.People) -> None:
        users.save(space, paths.PEOPLE_FILE, ppl)

    def seed(ppl: users.People) -> bool:
        """Create accounts for people the notes already say exist.

        A space has authorship in it long before it has a user list, so the
        first time anyone looks the list should describe reality rather than
        being empty. Returns whether anything was added.
        """
        added = False
        for name in [store.HUMAN] + list(store.authors_of(store.listing(space))):
            if users.USERNAME_RE.match(name) and ppl.get(name) is None:
                try:
                    ppl.add(name)
                    added = True
                except ValueError:
                    pass
        return added

    @app.get("/api/notes")
    async def list_notes(
        request: Request,
        q: str | None = None,
        scope: str = "all",
        shared: int = 1,
        me: str | None = None,
    ):
        """The wall: summaries only, and the search runs here.

        Sending whole notes was 546 KB for 586 cards. Previews cut that to a
        fraction, but they also mean the client CANNOT do the matching -- a
        hit inside a long note would silently not be found -- so q is handled
        server-side against the full text.
        """
        # ONE walk of the space, not three. This called listing(), census()
        # and authors() separately, and census/authors each walked the whole
        # space AGAIN — 1412 notes read three times per request, which is most
        # of why a fresh load sat blank (decided 2026-11-09).
        #
        # The query param keeps the CACHE key honest: the service worker stores
        # this response, and two people on one box must not share an entry. The
        # cookie stays authoritative for writes, which are never cached.
        ppl = roster()
        viewer = viewer_for(request, cfg, me, ppl)
        notes = store.listing(space, q)
        # The census has to describe the WHOLE space, not the search result, or
        # a category vanishes from the chips the moment you type its name.
        everything = notes if not q else store.listing(space)
        return {
            "notes": [n.summary() for n in notes],
            "cats": store.census_of(
                everything,
                scope=scope if scope in ("mine", "shared", "all") else "all",
                me=viewer,
                show_shared=bool(shared),
            ),
            "authors": store.authors_of(everything),
            # Labels only. The client renders these; what a note RECORDS is
            # always the person slug.
            # Labels only. What a note RECORDS is always the user id.
            "people": labels(ppl, {viewer} | {n.author for n in notes if n.author}),
        }

    @app.get("/api/note")
    async def get_note(id: str, uid: str | None = None):
        """One note, with its real body. The editor calls this on open.

        A device opening a note from its own copy may hold a path the note
        has since moved from; with the note's `uid` it is found where it is
        now, and `moved_from` tells the device to re-key its copy.
        """
        paths.resolve(space, id)                     # out of scope is still an error
        rel, how = store.locate(space, id, uid, None)
        if rel is None:
            raise HTTPException(404, "no such note")
        out = store.read(space, rel).public()
        out["rev"] = store.body_rev(out["body"])
        if rel != id:
            log.info("open %s: moved to %s (found by %s)", id, rel, how)
            out["moved_from"] = id
        return out

    @app.post("/api/bodies")
    async def bodies(req: BodiesReq):
        """Whole bodies for many notes at once, so a device can keep a copy of
        every note and open any of them offline.

        The wall only carries 500-character previews; this fills in the rest
        for the long ones. An id that is out of scope or gone is left out, not
        an error: the client asks from a listing that may already be stale.
        """
        out: dict[str, dict] = {}
        for nid in req.ids:
            try:
                if not paths.resolve(space, nid).exists():
                    continue
                body = store.read(space, nid).body
            except (paths.PathError, OSError):
                continue
            out[nid] = {"body": body, "rev": store.body_rev(body)}
        return {"bodies": out}

    @app.post("/api/notes")
    async def new_note(req: NoteNew, request: Request):
        if not req.title.strip() and not req.body.strip():
            raise HTTPException(400, "an empty note is not saved")
        # Attribution comes from the DEVICE, not from the client asking nicely:
        # the cookie is read here so a note is stamped the same way whichever
        # code path created it.
        # No invented "Untitled": a Keep note may have only a body, and so
        # may one made here.
        note = store.create(space, req.title, req.body, author=who(request, cfg, roster()))
        log.info("new %s by %s: %d lines", note.id, note.author, len(req.body.splitlines()))
        out = note.summary()
        out["saved_body"] = note.body
        return out

    @app.put("/api/notes")
    async def update_note(req: NoteWrite, request: Request):
        actor = who(request, cfg, roster()) or store.HUMAN
        # The path a device names is where the note WAS when it last looked.
        # Another writer may have moved or renamed it since (2026-12-09: the
        # daybook filed a new list into Notes/, the phone's edit 404'd, and
        # its retry made a second copy). Find it by id, then by content.
        paths.resolve(space, req.id)                 # out of scope is still an error
        moved_from = None
        rel, how = store.locate(space, req.id, req.uid,
                                req.base if req.base is not None else req.body)
        if rel is None:
            if req.body is None:
                raise HTTPException(404, "no such note")
            # Deleted, or moved and changed past recognising. Keep the text,
            # as a note that SAYS what it is -- never a silent second card.
            copy = store.save_orphan_copy(space, req.id, req.body, title=req.title, author=actor)
            log.warning("save for %s by %s: note not found by path, id or content; "
                        "kept as recovered copy %s", req.id, actor, copy.id)
            out = copy.summary()
            out["saved_body"] = copy.body
            out["merged"] = False
            out["orphan_copy"] = True
            return out
        if rel != req.id:
            log.info("save for %s by %s: note moved to %s (found by %s)", req.id, actor, rel, how)
            moved_from = req.id
            req.id = rel
        if req.unmark:
            store.set_fields(space, req.id, orphan_of=None)
        body, merged, clean = req.body, False, True
        if req.body is not None:
            current = store.read(space, req.id).body
            # A body with no base comes from a page older than 2026-11-27,
            # still open somewhere. It has no idea what changed since it last
            # looked, so writing it blindly replaces everyone else's work: on
            # 2026-12-06 an old tab put back a pre-shopping grocery list and
            # unchecked every item. Refuse it; the message tells that device
            # to reload, which gets it the current app.
            if req.base is None and merge._norm(current) != merge._norm(req.body):
                # Don't refuse it either — a refused write is how text gets
                # lost. Keep it as a conflicting copy beside the original and
                # answer with the COPY: the old page adopts that id, so its
                # later saves keep landing there and not on the original.
                copy = store.save_conflict_copy(space, store.read(space, req.id), req.body, title=req.title)
                log.warning("kept a blind overwrite of %s by %s as conflicting copy %s (out-of-date app)",
                            req.id, actor, copy.id)
                out = copy.summary()
                out["saved_body"] = copy.body
                out["merged"] = False
                out["conflict_copy"] = True
                if moved_from:
                    out["moved_from"] = moved_from
                return out
            body, merged, clean = merge.reconcile(req.base, req.body, current)
            if merged and not clean and merge.edits_collide(req.base, req.body, current):
                # Both sides changed the same lines. Interleaving the two
                # versions in one note left a person to spot the doubled lines
                # on their own; keep this save as a conflicting copy instead,
                # with the original untouched, and let them compare the two.
                copy = store.save_conflict_copy(space, store.read(space, req.id), req.body, title=req.title)
                log.warning("kept an overlapping edit of %s by %s as conflicting copy %s",
                            req.id, actor, copy.id)
                out = copy.summary()
                out["saved_body"] = copy.body
                out["merged"] = False
                out["conflict_copy"] = True
                if moved_from:
                    out["moved_from"] = moved_from
                return out
        note = store.write(
            space, req.id,
            title=req.title, body=body,
            pinned=req.pinned, archived=req.archived, shared=req.shared, order=req.order,
            category=req.category, author=req.author,
            actor=actor,
        )
        if req.body is not None:
            # The record a lost edit can be traced through. Before this the
            # service logged nothing at all while running, so "the list
            # vanished" had no evidence on the server side to look at.
            log.info("save %s by %s: %d lines%s", req.id, actor, len(body.splitlines()),
                     "" if not merged else " (merged with another edit%s)"
                     % ("" if clean else ", overlapping: both kept"))
        out = note.summary()
        if req.body is not None:
            # What is now on disk, so the editor can show a merge and base its
            # next save on it.
            out["saved_body"] = note.body
            out["merged"] = merged
        if moved_from:
            # The device re-keys its copy and stash to the new path, so its
            # next save goes straight there.
            out["moved_from"] = moved_from
        return out

    @app.get("/api/trash")
    async def list_trash():
        """What is recoverable. Paired with /api/notes/restore."""
        return {"notes": [n.summary() for n in store.trash_listing(space)]}

    @app.post("/api/notes/trash")
    async def trash_note(req: NoteRef, request: Request):
        log.info("trash %s by %s", req.id, who(request, cfg, roster()) or store.HUMAN)
        return {"trashed": store.trash(space, req.id)}

    @app.post("/api/notes/restore")
    async def restore_note(req: NoteRef):
        return {"restored": store.restore(space, req.id)}

    def labels(ppl: users.People, ids: set[str]) -> dict:
        """id -> what to show for it, for every account AND everyone cited."""
        out = {u.username: u.label for u in ppl.users}
        for i in ids:
            if i and i not in out:
                out[i] = i          # someone the notes name but the list does not
        return out

    @app.get("/api/whoami")
    async def whoami(request: Request):
        """Which account this browser is, and the list to pick from if none.

        ⚠️ Deliberately NOT part of /api/notes. That response is cached by the
        service worker, and identity in a cached body is what made the app
        forget who you were on every reload — two people on one device would
        also share the entry. This endpoint is never cached.
        """
        ppl = roster()
        # Two reasons to write on a read, both once-only: an empty list that
        # the notes can describe, and an old-format table just converted in
        # memory. Leaving the latter unwritten means the file on disk never
        # matches what the app and the README say it looks like.
        if (not ppl.users and seed(ppl)) or ppl.migrated:
            try:
                save_roster(ppl)
            except OSError as e:
                log.warning("could not write the user list: %s", e)
        raw = raw_identity(request, cfg)
        u = ppl.resolve(raw)
        return {
            "sign_in": raw or "",
            "me": u.username if u else None,
            # Nobody claims this sign-in. The front end asks, once.
            "unknown": bool(raw) and u is None,
            "fixed": cfg.trust_proxy_auth,   # the sign-in is the proxy's, not ours
            "users": [x.as_dict() for x in sorted(ppl.users, key=lambda x: x.username)],
            "suggest_name": proxy_name(request, cfg) or "",
            # Only suggest when there is something to suggest FROM. Filling
            # the box with "user" would hand someone a username they did not
            # choose, for the one field here that can never be changed.
            "suggest_username": (ppl.suggest_username(proxy_name(request, cfg), raw)
                                 if (proxy_name(request, cfg) or raw) else ""),
            "default_author": store.HUMAN,
            "file": paths.PEOPLE_FILE,
        }

    @app.get("/api/users")
    async def list_users(request: Request):
        ppl = roster()
        return {
            "users": [u.as_dict() for u in sorted(ppl.users, key=lambda u: u.username)],
            "me": who(request, cfg, ppl),
            "file": paths.PEOPLE_FILE,
            "fixed": cfg.trust_proxy_auth,
        }

    @app.post("/api/users")
    async def create_user(request: Request, req: UserNew):
        """Make an account. The id is chosen ONCE and never changes.

        Taking an id that exists is refused rather than merged: two people
        called Mary is ordinary, and quietly folding one into the other would
        file their notes under someone else.
        """
        ppl = roster()
        uid = (req.username or "").strip().lower() or ppl.suggest_username(req.name)
        try:
            u = ppl.add(uid, req.name)
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))
        # Whoever is asking is presumably this person; attach the sign-in if
        # it is an email, so they are recognised next time without a step.
        if req.claim_sign_in:
            ppl.attach_email(u, raw_identity(request, cfg))
        for e in req.emails or []:
            ppl.attach_email(u, e)
        save_roster(ppl)
        return {"ok": True, "user": u.as_dict()}

    @app.put("/api/users")
    async def update_user(req: UserWrite):
        """Rename, or add and remove emails. The id is not editable."""
        ppl = roster()
        u = ppl.get(req.username)
        if u is None:
            raise HTTPException(status_code=404, detail="no such user")
        if req.name is not None:
            u.name = users.clean_name(req.name)
        for e in req.add_emails or []:
            ppl.attach_email(u, e)
        for e in req.remove_emails or []:
            ppl.detach_email(u, e)
        save_roster(ppl)
        return {"ok": True, "user": u.as_dict()}

    # ---- importing a Google Keep Takeout ------------------------------------
    # Upload one zip at a time (a Takeout is often several), see what WOULD
    # happen, then apply. Nothing is written before the person has seen the
    # counts. Staged uploads live in memory only — parsed notes, not the zips
    # — and expire, because an abandoned preview must not linger.
    STAGED: dict[str, dict] = {}
    STAGE_TTL = 30 * 60
    MAX_UPLOAD = 300 * 1024 * 1024

    def _sweep() -> None:
        now = time.monotonic()
        for t in [t for t, v in STAGED.items() if v["expires"] < now]:
            STAGED.pop(t, None)

    @app.post("/api/import/keep")
    async def import_keep_upload(request: Request, name: str = "upload.zip",
                                 token: str | None = None):
        """Stage one Takeout zip, sent as the raw request body; return the plan."""
        _sweep()
        ppl = roster()
        importer = who(request, cfg, ppl)
        if not importer:
            raise HTTPException(status_code=409,
                                detail="choose who you are first — imported notes are recorded as yours")
        declared = int(request.headers.get("content-length") or 0)
        if declared > MAX_UPLOAD:
            raise HTTPException(status_code=413, detail="that file is larger than a Keep export should be")
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_UPLOAD:
                raise HTTPException(status_code=413, detail="that file is larger than a Keep export should be")
            chunks.append(chunk)
        label = (name or "upload.zip")[:120]
        try:
            notes = keep.read_zip(b"".join(chunks), label)
        except keep.ImportError_ as e:
            raise HTTPException(status_code=400, detail=str(e))

        st = STAGED.get(token or "")
        if not st or st["importer"] != importer:
            if len(STAGED) > 20:
                raise HTTPException(status_code=429, detail="too many imports in progress")
            token = secrets.token_urlsafe(16)
            st = STAGED[token] = {"importer": importer, "batches": []}
        if len(st["batches"]) >= 10:
            raise HTTPException(status_code=400, detail="that is more files than one Takeout has")
        st["batches"].append((label, notes))
        st["expires"] = time.monotonic() + STAGE_TTL
        pl = keep.plan(space, importer, st["batches"])
        return {"token": token, **pl.summary()}

    @app.post("/api/import/keep/apply")
    async def import_keep_apply(request: Request, req: KeepApply):
        _sweep()
        st = STAGED.get(req.token)
        ppl = roster()
        importer = who(request, cfg, ppl)
        if not st or st["importer"] != importer:
            raise HTTPException(status_code=404, detail="that import expired — upload the file again")
        # Planned again here rather than reused: the space may have changed
        # since the preview, and apply() re-checks every id besides.
        pl = keep.plan(space, importer, st["batches"])
        written = keep.apply(space, pl, ppl, req.archive_all)
        settled = keep.resolve(space, pl, ppl, req.choices,
                               req.default if req.default in keep.CHOICES else "here")
        STAGED.pop(req.token, None)
        log.info("keep import by %s: %d written, conflicts %s", importer, len(written), settled)
        return {"written": len(written), "settled": settled, **pl.summary()}

    @app.get("/healthz")
    async def healthz():
        ok = space.is_dir()
        return JSONResponse({"ok": ok, "space": str(space)}, status_code=200 if ok else 503)

    # Which front end this process serves. A browser tab left open for days
    # keeps running whatever it loaded, so the page asks for this and reloads
    # itself when it changes — an old tab running old save code is one way an
    # edit was lost (2026-12-06).
    shell = (STATIC / "index.html").read_text(encoding="utf-8")
    build = hashlib.sha1(
        (shell + (STATIC / "sw.js").read_text(encoding="utf-8")).encode("utf-8")
    ).hexdigest()[:12]
    shell = shell.replace("__NOTES_BUILD__", build)

    @app.get("/api/version")
    async def version():
        return {"build": build}

    @app.get("/")
    async def index():
        # no-cache = "ask first". FileResponse used to serve this page with
        # Last-Modified: 1970 (Nix store mtimes), which browsers read as
        # "unchanged for 56 years, good for years more" and kept serving the
        # old page from their HTTP cache — so an installed app never updated,
        # however often it was closed and reopened (2026-12-07).
        return HTMLResponse(shell, headers={"Cache-Control": "no-cache"})

    @app.get("/sw.js")
    async def service_worker():
        """The worker must be served from the ROOT to control the whole origin.

        Service-Worker-Allowed is set explicitly rather than relied upon: a
        worker served from a subpath can only control that subpath, and the
        failure mode is a worker that registers fine and then never intercepts
        anything. no-store because a cached worker is how a stale app survives
        a deploy -- this origin already has one dead PWA on it (SilverBullet
        served notes.example.com until 2026-11-09).
        """
        return FileResponse(
            STATIC / "sw.js",
            media_type="application/javascript",
            headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-store"},
        )

    @app.get("/service_worker.js")
    async def silverbullet_worker_killer():
        """Evict SilverBullet's worker, which still owns this origin.

        See static/service_worker.js. This path is not ours; it is the one the
        previous occupant registered, and the only thing a poisoned browser
        still fetches from the network.
        """
        return FileResponse(
            STATIC / "service_worker.js",
            media_type="application/javascript",
            headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-store"},
        )

    @app.get("/manifest.webmanifest")
    async def manifest():
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json",
                            headers={"Cache-Control": "no-cache"})

    @app.get("/icon.svg")
    async def icon_svg():
        return FileResponse(STATIC / "icon.svg", media_type="image/svg+xml")

    @app.get("/icon-192.png")
    async def icon_192():
        return FileResponse(STATIC / "icon-192.png", media_type="image/png")

    @app.get("/icon-512.png")
    async def icon_512():
        return FileResponse(STATIC / "icon-512.png", media_type="image/png")

    return app
