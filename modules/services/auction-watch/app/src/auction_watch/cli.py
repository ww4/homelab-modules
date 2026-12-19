"""auction-watch collect | page | reclassify | report | serve"""

from __future__ import annotations

import argparse
import asyncio
import logging
import subprocess
import sys

from . import collect, page
from .config import load_config, paths_from_env, proxy_from_env
from .rules import Rules


def _summary(results) -> tuple[str, bool]:
    lines, bad = [], False
    for r in results:
        v = r.verdicts
        line = (f"{r.site}: {r.lots_seen} lots ({r.lots_new} new) — keep {v['keep']}, maybe {v['maybe']}, "
                f"skip {v['skip']}; {r.requests} requests, {r.photos_fetched} photos ({r.photo_bytes / 1e6:.1f} MB)")
        if r.blocked:
            line += f" — BLOCKED: {r.blocked}"
            bad = True
        elif r.error:
            line += f" — ERROR: {r.error}"
            bad = True
        elif r.lots_seen == 0:
            line += " — ZERO lots: the source is probably broken, not a quiet market"
            bad = True
        lines.append(line)
    return "\n".join(lines), bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="auction-watch")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="fetch every enabled source, classify, download photos, render the page")
    c.add_argument("--notify-cmd", help="run as <cmd> <title> <body> when a source is blocked, fails or returns nothing")
    p = sub.add_parser("page", help="re-render the page from the database (no network)")
    sub.add_parser("reclassify", help="re-apply rules.toml to every stored lot and re-render (no network)")
    sub.add_parser("report", help="print the last run per site")
    s = sub.add_parser("serve", help="vote endpoint on loopback")
    s.add_argument("--port", type=int, default=3342)
    s.add_argument("--static", action="store_true", help="also serve www/ (for a look without nginx)")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    paths = paths_from_env()
    paths.ensure()
    cfg = load_config(paths.config)

    if a.cmd == "collect":
        rules = Rules.load(paths.rules)
        results = asyncio.run(collect.run(cfg, paths, rules, proxy_from_env()))
        n = page.render(paths, cfg.title, cfg.keep_closed_days)
        text, bad = _summary(results)
        print(text)
        print(f"page: {n} lots → {paths.page}")
        if bad and a.notify_cmd:
            subprocess.run([*a.notify_cmd.split(), "auction-watch: a source needs attention", text], check=False)
        return 1 if bad else 0
    if a.cmd == "page":
        print(page.render(paths, cfg.title, cfg.keep_closed_days), "lots")
        return 0
    if a.cmd == "reclassify":
        print(collect.reclassify(cfg, paths, Rules.load(paths.rules)))
        page.render(paths, cfg.title, cfg.keep_closed_days)
        return 0
    if a.cmd == "report":
        from . import db
        con = db.connect(paths.db)
        print(page.report_text(con, paths))
        return 0
    if a.cmd == "serve":
        from .serve import serve
        serve(paths, a.port, a.static)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
