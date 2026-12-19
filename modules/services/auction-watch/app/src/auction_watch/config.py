"""Settings: where state lives (environment) and what to collect (config.toml)."""

from __future__ import annotations

import os
import shutil
import tomllib
from importlib import resources
from pathlib import Path

from pydantic import BaseModel, Field


class HiBidSearch(BaseModel):
    """One HiBid lot search: a category id, optionally limited to a radius."""

    category: int
    label: str = ""
    zip: str | None = None
    miles: int | None = None


class HiBidConfig(BaseModel):
    enabled: bool = True
    searches: list[HiBidSearch] = Field(default_factory=list)
    page_length: int = 100
    max_pages: int = 30


class GovDealsConfig(BaseModel):
    enabled: bool = True
    # GovDeals category ids (its category menu's menuId). A parent id alone
    # does not include its children: list them, as the site itself does.
    categories: list[str] = Field(default_factory=lambda: [
        "231", "05", "511", "512", "40", "100", "651",
        "36", "36H", "36E", "36P", "36I", "36G", "152", "36D", "36B", "46B", "388", "36R", "36C",
        "36S", "36T", "36F", "36J", "36A", "36X", "36Y", "36Z", "46A",
    ])
    # Optional US state filter (two-letter codes). The search API's ZIP radius
    # returned nothing in testing, and nationwide is a few hundred lots.
    states: list[str] = Field(default_factory=list)
    page_size: int = 100
    max_pages: int = 30


class Region(BaseModel):
    """Default centre and radius, applied to any search that does not set its own."""

    zip: str | None = None
    miles: int | None = None


class Home(BaseModel):
    """Where the buyer is. Every lot gets a distance from here, which the
    rules use: far away and not high value is Skip."""

    zip: str | None = None
    # Exact coordinates beat the ZIP's centroid (which can sit 40+ miles
    # from a rural address). Either is enough.
    lat: float | None = None
    lon: float | None = None

    def origin(self) -> str | tuple[float, float] | None:
        if self.lat is not None and self.lon is not None:
            return (self.lat, self.lon)
        return self.zip


class Politeness(BaseModel):
    # robots.txt on both phase-1 sites asks for Crawl-delay: 5.
    request_delay_s: float = 5.0
    photo_delay_s: float = 0.5
    timeout_s: float = 30.0
    user_agent: str = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0 Safari/537.36"
    )


class Config(BaseModel):
    title: str = "Auction Watch"
    home: Home = Field(default_factory=Home)
    region: Region = Field(default_factory=Region)
    politeness: Politeness = Field(default_factory=Politeness)
    hibid: HiBidConfig = Field(default_factory=HiBidConfig)
    govdeals: GovDealsConfig = Field(default_factory=GovDealsConfig)
    # Lots whose close time passed more than this many days ago leave the page.
    keep_closed_days: int = 2


class Paths:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.config = home / "config.toml"
        self.rules = home / "rules.toml"
        self.db = home / "auction-watch.db"
        self.www = home / "www"
        self.photos = self.www / "photos"
        self.page = self.www / "index.html"

    def ensure(self) -> None:
        self.photos.mkdir(parents=True, exist_ok=True)
        for target, example in ((self.config, "config.example.toml"), (self.rules, "rules.example.toml")):
            if not target.exists():
                src = resources.files("auction_watch") / "data" / example
                with resources.as_file(src) as p:
                    shutil.copyfile(p, target)


def paths_from_env() -> Paths:
    home = os.environ.get("AUCTION_WATCH_HOME")
    if not home:
        raise SystemExit("AUCTION_WATCH_HOME is not set")
    return Paths(Path(home))


def proxy_from_env() -> str | None:
    return os.environ.get("AUCTION_WATCH_PROXY") or None


def load_config(path: Path) -> Config:
    with path.open("rb") as f:
        cfg = Config.model_validate(tomllib.load(f))
    for s in cfg.hibid.searches:
        if s.zip is None:
            s.zip = cfg.region.zip
        if s.miles is None:
            s.miles = cfg.region.miles
    return cfg
