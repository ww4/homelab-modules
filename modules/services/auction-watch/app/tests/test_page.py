import re
import shutil
import subprocess

import pytest

from auction_watch import db, page
from auction_watch.config import Paths
from auction_watch.models import Lot


def test_page_renders_and_script_parses(tmp_path):
    paths = Paths(tmp_path)
    paths.ensure()
    con = db.connect(paths.db)
    db.upsert_lot(con, Lot(site="hibid", lot_id="1", title='Deere "</script><b>" 4020', url="https://x",
                           closes_at="2099-01-01T00:00:00"))
    db.set_verdict(con, "hibid", "1", "keep", "brand: Deere", "rules")
    con.commit()
    assert db.record_vote(con, "hibid", "1", 1)
    assert not db.record_vote(con, "hibid", "nope", 1)
    con.close()
    assert page.render(paths, "T", 2) == 1
    html = paths.page.read_text()
    assert html.count("</script>") == 1  # the title's </script> was escaped
    script = re.search(r"<script>(.*)</script>", html, re.S).group(1)
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    js = tmp_path / "page.js"
    js.write_text(script)
    subprocess.run([node, "--check", str(js)], check=True)


def test_sniff():
    from auction_watch.photos import sniff
    assert sniff(b"\xff\xd8\xff\xe0rest") == ".jpg"
    assert sniff(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == ".webp"
    assert sniff(b"<html>") is None
