"""Render the static viewer: one HTML file with every visible lot embedded."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta
from importlib import resources
from pathlib import Path

from . import db
from .config import Paths


def report_text(con, paths: Paths) -> str:
    rows = con.execute(
        "SELECT r.* FROM runs r JOIN (SELECT site, MAX(id) id FROM runs GROUP BY site) m ON r.id = m.id ORDER BY r.site"
    ).fetchall()
    parts = []
    for r in rows:
        dur = ""
        if r["finished"]:
            secs = (datetime.fromisoformat(r["finished"]) - datetime.fromisoformat(r["started"])).total_seconds()
            dur = f" in {int(secs // 60)} min"
        status = " BLOCKED" if r["blocked"] else (f" ERROR: {r['error']}" if r["error"] else "")
        local = datetime.fromisoformat(r["started"]).astimezone().strftime("%b %d %-I:%M %p")
        parts.append(f"{r['site']}: {r['lots_seen']} lots ({r['lots_new']} new){dur}, last run {local}{status}")
    du = sum(f.stat().st_size for f in paths.photos.rglob("*.*")) if paths.photos.exists() else 0
    parts.append(f"photos on disk {du / 1e6:.0f} MB")
    return " · ".join(parts)


def render(paths: Paths, title: str = "Auction Watch", keep_closed_days: int = 2) -> int:
    con = db.connect(paths.db)
    cutoff = (datetime.now() - timedelta(days=keep_closed_days)).isoformat(timespec="seconds")
    rows = con.execute(
        "SELECT l.*, v.vote FROM lots l LEFT JOIN votes v ON v.site = l.site AND v.lot_id = l.lot_id "
        "WHERE l.closes_at IS NULL OR l.closes_at >= ?",
        (cutoff,),
    ).fetchall()
    lots = [
        {
            "site": r["site"], "id": r["lot_id"], "title": r["title"], "make": r["make"], "model": r["model"],
            "year": r["year"], "hours": r["hours"], "city": r["city"], "state": r["state"],
            "dist": r["distance_miles"], "closes": r["closes_at"], "bid": r["current_bid"],
            "url": r["url"], "t": r["thumb_file"], "f": r["photo_file"], "tu": r["thumb_url"], "fu": r["photo_url"], "v": r["verdict"] or "maybe",
            "r": r["verdict_reason"] or "", "cat": r["category"], "seller": r["seller"],
            "auction": r["auction_name"], "pics": r["picture_count"], "vote": r["vote"] or 0,
            "first": r["first_seen"], "ty": r["equip_type"] or "Other",
        }
        for r in rows
    ]
    data = {"lots": lots, "report": report_text(con, paths)}
    con.close()
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    tpl = (resources.files("auction_watch") / "data" / "page.html").read_text()
    html = tpl.replace("/*__DATA__*/null", blob).replace("__TITLE__", title)
    paths.www.mkdir(parents=True, exist_ok=True)
    tmp = paths.page.with_suffix(".tmp")
    tmp.write_text(html)
    tmp.replace(paths.page)
    return len(lots)
