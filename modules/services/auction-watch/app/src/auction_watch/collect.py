"""One nightly run: every enabled source → DB → rules → photos → page."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field

import httpx

from . import db, geo, photos
from .config import Config, Paths
from .rules import Rules, classify, equip_type
from .sources.base import Blocked, Pacer, client
from .sources.govdeals import GovDeals
from .sources.hibid import HiBid

log = logging.getLogger(__name__)


@dataclass
class SourceResult:
    site: str
    requests: int = 0
    lots_seen: int = 0
    lots_new: int = 0
    photos_fetched: int = 0
    photo_bytes: int = 0
    blocked: str | None = None
    error: str | None = None
    verdicts: dict[str, int] = field(default_factory=lambda: {"keep": 0, "maybe": 0, "skip": 0})


async def _photos_for(con: sqlite3.Connection, paths: Paths, http: httpx.AsyncClient, pacer: Pacer,
                      res: SourceResult, lot) -> None:
    for kind, url, col in (("t", lot.thumb_url, "thumb_file"), ("f", lot.photo_url, "photo_file")):
        if not url:
            continue
        try:
            rel, n = await photos.fetch(http, paths.photos, pacer, url, photos.stem(lot.site, lot.lot_id, kind))
        except Blocked:
            raise
        except (httpx.HTTPError, RuntimeError) as e:
            log.warning("photo %s %s: %s", lot.site, lot.lot_id, e)
            continue
        if n:
            res.photos_fetched += 1
            res.photo_bytes += n
        con.execute(f"UPDATE lots SET {col}=? WHERE site=? AND lot_id=?", (rel, lot.site, lot.lot_id))


async def run(cfg: Config, paths: Paths, rules: Rules, proxy: str | None) -> list[SourceResult]:
    con = db.connect(paths.db)
    results: list[SourceResult] = []
    async with client(cfg.politeness, proxy) as http:
        sources = []
        if cfg.hibid.enabled:
            sources.append(HiBid(cfg.hibid, http, Pacer(cfg.politeness.request_delay_s), rules.all_brands()))
        if cfg.govdeals.enabled:
            sources.append(GovDeals(cfg.govdeals, http, Pacer(cfg.politeness.request_delay_s), rules.all_brands()))
        photo_pacer = Pacer(cfg.politeness.photo_delay_s)

        for src in sources:
            res = SourceResult(src.name)
            run_id = con.execute("INSERT INTO runs (site, started) VALUES (?, ?)", (src.name, db.now())).lastrowid
            con.commit()
            try:
                async for lot in src.lots():
                    res.lots_seen += 1
                    if cfg.home.origin():
                        lot.distance_miles = geo.miles(cfg.home.origin(), lot.zip) or lot.distance_miles
                    if db.upsert_lot(con, lot):
                        res.lots_new += 1
                    v = classify(lot, rules)
                    db.set_verdict(con, lot.site, lot.lot_id, v.label, v.reason, v.source, equip_type(lot.title, rules))
                    res.verdicts[v.label] += 1
                    # Skip is hidden by default: don't spend a night's
                    # photo budget on it. "Show all" falls back to the
                    # site's own image for those (see page.py).
                    if v.label != "skip":
                        await _photos_for(con, paths, http, photo_pacer, res, lot)
                    if res.lots_seen % 50 == 0:
                        con.commit()
            except Blocked as e:
                res.blocked = str(e)
                log.error("%s BLOCKED, stopping this source: %s", src.name, e)
            except Exception as e:  # report, don't take the other sources down
                res.error = f"{type(e).__name__}: {e}"
                log.exception("%s failed", src.name)
            res.requests = src.requests
            con.execute(
                "UPDATE runs SET finished=?, requests=?, lots_seen=?, lots_new=?, photos_fetched=?, "
                "photo_bytes=?, blocked=?, error=? WHERE id=?",
                (db.now(), res.requests, res.lots_seen, res.lots_new, res.photos_fetched, res.photo_bytes,
                 1 if res.blocked else 0, res.blocked or res.error, run_id),
            )
            con.commit()
            results.append(res)
    con.close()
    return results


def reclassify(cfg: Config, paths: Paths, rules: Rules) -> dict[str, int]:
    """Re-run the rules over every stored lot (after editing rules.toml), no network."""
    from .models import Lot

    con = db.connect(paths.db)
    counts = {"keep": 0, "maybe": 0, "skip": 0}
    for row in con.execute("SELECT * FROM lots").fetchall():
        lot = Lot.model_validate({k: row[k] for k in Lot.model_fields})
        if cfg.home.origin():
            lot.distance_miles = geo.miles(cfg.home.origin(), lot.zip) or lot.distance_miles
            con.execute("UPDATE lots SET distance_miles=? WHERE site=? AND lot_id=?",
                        (lot.distance_miles, lot.site, lot.lot_id))
        v = classify(lot, rules)
        db.set_verdict(con, lot.site, lot.lot_id, v.label, v.reason, v.source, equip_type(lot.title, rules))
        counts[v.label] += 1
    con.commit()
    con.close()
    return counts
