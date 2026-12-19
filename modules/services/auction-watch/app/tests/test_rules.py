from pathlib import Path

from auction_watch import extract
from auction_watch.models import Lot
from auction_watch.rules import Rules, classify

RULES = Rules.load(Path(__file__).parent.parent / "src/auction_watch/data/rules.example.toml")


def lot(title, desc=None, seller=None, bid=None, dist=None, year=None):
    return Lot(site="hibid", lot_id="1", title=title, description=desc, seller=seller, url="https://x",
               current_bid=bid, distance_miles=dist, year=year)


def test_serious_brand_is_keep():
    assert classify(lot("2018 John Deere 9620RX Tractor"), RULES).label == "keep"


def test_new_holland_is_not_caught_by_new():
    v = classify(lot("New Holland T7.270 tractor"), RULES)
    assert v.label == "keep", v


def test_unused_deere_is_not_junk():
    assert classify(lot("Unused John Deere 3 pt hitch"), RULES).label == "maybe"


def test_junk_brand_beats_everything():
    assert classify(lot("AGT Industrial QK16R mini excavator"), RULES).label == "skip"


def test_junk_keyword_skips_unbranded():
    assert classify(lot("New/Unused 72in skid steer grapple"), RULES).label == "skip"


def test_carrying_case_is_not_case_ih():
    v = classify(lot("Tool set in carrying case"), RULES)
    assert v.label == "skip" and "small item" in v.reason


def test_brand_only_in_description_is_maybe():
    v = classify(lot("Hydraulic thing", desc="came off a John Deere", bid=0), RULES)
    assert v.label == "maybe" and "description" in v.reason


def test_junk_brand_in_description_does_not_skip():
    assert classify(lot("Rotary cutter", desc="compare to Landhonor"), RULES).label == "maybe"


def test_extract():
    assert extract.year("2011 John Deere 350 D LC Excavator") == 2011
    assert extract.hours("Kubota M7060, 1,234 hrs, cab") == 1234
    assert extract.hours("Hours: 5600") == 5600
    assert extract.make_model("2018 John Deere 9620RX Tractor", RULES.all_brands()) == ("John Deere", "9620RX Tractor")
    assert extract.make_model("Ferguson 35 Diesel Tractor", RULES.all_brands()) == ("Ferguson", "35 Diesel")
    assert extract.make_model("Hay rake", RULES.all_brands()) == (None, None)


def test_new_prefix_is_junk_but_new_holland_and_new_idea_are_not():
    assert classify(lot("New SSSCR72 Skid Steer Soil Conditioner"), RULES).label == "skip"
    assert classify(lot("New Holland 467 haybine"), RULES).label != "skip"
    assert classify(lot("New Idea 12A manure spreader"), RULES).label != "skip"


# The dealer's own examples (2026-12-18): high value from anywhere, small
# and tired things only nearby.
def test_mulch_in_oregon_is_skip():
    assert classify(lot("Hemlock Bark/Mulch", bid=7, dist=2100), RULES).label == "skip"


def test_worn_bush_hog_nearby_is_maybe_far_is_skip():
    assert classify(lot("5 Foot Bush Hog", bid=30, dist=200), RULES).label == "maybe"
    assert classify(lot("5 Foot Bush Hog", bid=30, dist=900), RULES).label == "skip"


def test_recent_tractor_far_away_is_keep():
    v = classify(lot("2015 John Deere 6150R Tractor", year=2015, dist=1500), RULES)
    assert v.label == "keep" and "high value" in v.reason


def test_old_branded_tractor_far_is_maybe_near_is_keep():
    assert classify(lot("Ferguson 35 Diesel Tractor", bid=400, dist=900), RULES).label == "maybe"
    assert classify(lot("Ferguson 35 Diesel Tractor", bid=400, dist=200), RULES).label == "keep"


def test_high_bid_oddball_anywhere_is_keep():
    assert classify(lot("Vintage steam engine", bid=25000, dist=1800), RULES).label == "keep"


def test_brand_parts_are_skip():
    assert classify(lot("Caterpillar fuel filter 9L9100", bid=20, dist=100), RULES).label == "skip"


def test_small_item_nearby_is_skip():
    assert classify(lot("WATERERS", bid=8, dist=150), RULES).label == "skip"


def test_good_brand_implement_bid_up_is_keep():
    assert classify(lot("Kinze 3600 16 row planter", bid=30000, dist=200), RULES).label == "keep"
    assert classify(lot("Kinze 3600 16 row planter", bid=3000, dist=200), RULES).label == "keep"
    assert classify(lot("Kinze 3600 16 row planter", bid=100, dist=200), RULES).label == "maybe"


def test_unknown_distance_counts_as_near():
    assert classify(lot("Ferguson 35 Diesel Tractor"), RULES).label == "keep"


def test_geo():
    from auction_watch import geo
    d = geo.miles("10001", "19103")  # New York → Philadelphia, about 80 mi
    assert d is not None and 50 < d < 110
    assert geo.miles("10001", "97759") > 2000  # → central Oregon
    assert geo.miles("10001", None) is None and geo.miles("10001", "xx") is None
    assert geo.miles("2108", "02108") == 0  # a ZIP that lost its leading zero


def test_first_live_data_misses():
    # '10 JD 1770NT planter: abbreviated brand and year.
    v = classify(lot("'10 JD 1770NT 24x30, hyd down pressure, high speed", bid=0, dist=210), RULES)
    assert v.label != "skip", v
    assert extract.year("'10 JD 1770NT 24x30") == 2010
    # An excavator bucket is an attachment, not an excavator.
    v = classify(lot("Backhoe Bucket Attachment", bid=2, dist=253), RULES)
    assert "machine" not in v.reason
    # An import mini excavator with a Kubota engine is junk.
    assert classify(lot("SDEE 22 Mini Excavator (Kubota Diesel Engine)", bid=1, dist=199), RULES).label == "skip"
    # Toys and twine.
    assert classify(lot("Speccast International Harvester 450 Farmall", bid=10, dist=235), RULES).label == "skip"
    assert classify(lot("baler twine,", bid=2, dist=253), RULES).label == "skip"
    # A real Kubota mini excavator is not junk.
    assert classify(lot("2019 Kubota KX040-4 mini excavator", year=2019, dist=200), RULES).label == "keep"


def test_exact_home_point():
    from auction_watch import geo
    from auction_watch.config import Home
    h = Home(zip="10001", lat=40.75, lon=-73.99)
    assert h.origin() == (40.75, -73.99)
    assert Home(zip="10001").origin() == "10001"
    assert geo.miles(h.origin(), "19103") is not None


def test_dealer_stock_shapes():
    # Taken from the dealer's own inventory page (2026-12-18).
    assert classify(lot("2020 Alamo Mantis 4142 boom mower", year=2020, dist=600), RULES).label == "keep"
    assert classify(lot("2017 McHale V660 baler", year=2017, dist=150), RULES).label == "keep"
    assert classify(lot("2012 Gradall XL3100-IV", year=2012, dist=400), RULES).label == "keep"
    assert classify(lot("2016 Genie GTH636 telehandler", year=2016, dist=900), RULES).label == "keep"
    assert classify(lot("2022 Diamond C 20ft trailer", bid=4000, dist=100), RULES).label == "keep"


def test_types():
    from auction_watch.rules import equip_type
    t = lambda s: equip_type(s, RULES)
    assert t("2018 John Deere 9620RX Tractor") == "Tractors"
    assert t("Backhoe Bucket Attachment") == "Attachments"
    assert t("2024 John Deere 320P-Tier 4WD Backhoe Loader") == "Backhoes"
    assert t("2012 Caterpillar D8 T Dozer") == "Dozers"
    assert t("2023 HYUNDAI HX140LC EXCAVATOR WITH THUMB") == "Excavators"
    assert t("Cat D6N dozer w/ 6-way blade") == "Dozers"
    assert t("2024 Komatsu PC490LC-11 Hydraulic Excavator") == "Excavators"
    assert t("Freightliner M2 106 w/Gradall D152") in ("Trucks", "Excavators")
    assert t("2017 McHale V660 baler") == "Hay & forage"
    assert t("Mack truck tractor") == "Trucks"
    assert t("Vintage steam engine") == "Other"


def test_too_big_to_haul():
    v = classify(lot("2024 Komatsu PC490LC-11 Hydraulic Excavator", bid=75000, dist=300, year=2024), RULES)
    assert v.label == "skip" and "too big" in v.reason
    assert classify(lot("2023 John Deere 245 P (Premium) Excavator", bid=71000, dist=300, year=2023), RULES).label == "skip"
    assert classify(lot("2012 Caterpillar D8 T Dozer", bid=116000, dist=300, year=2012), RULES).label == "skip"
    # Compact and mid-size stay.
    assert classify(lot("2021 Caterpillar 305E2 CR Compact Excavator", bid=16000, dist=300, year=2021), RULES).label == "keep"
    assert classify(lot("2013 Caterpillar M313D wheel excavator", year=2013, dist=200), RULES).label == "keep"
    assert classify(lot("2008 Caterpillar D6N LGP dozer", year=2008, dist=200), RULES).label == "keep"
    assert classify(lot("2019 Kubota KX040-4 mini excavator", year=2019, dist=200), RULES).label == "keep"
    # Unknown size is left alone.
    assert classify(lot("2015 excavator, runs", year=2015, dist=200), RULES).label != "skip"


def test_haul_sizes():
    from auction_watch import haul
    assert haul.tonnes("Excavators", "2023 CATERPILLAR 336 excavator") == 36
    assert haul.tonnes("Excavators", "John Deere 35G mini excavator") == 3.5
    assert haul.tonnes("Excavators", "2023 John Deere 245 P (Premium) Excavator") == 24
    assert haul.tonnes("Excavators", "Komatsu PC210LC") == 21
    assert haul.tonnes("Excavators", "Hyundai HX140LC") == 14
    assert haul.tonnes("Dozers", "Cat D6N") == 20
    assert haul.tonnes("Tractors", "John Deere 6430") is None


def test_canada_counts_as_far():
    l = Lot(site="hibid", lot_id="1", title="2023 John Deere 6R130 4WD Tractor", url="https://x",
            year=2023, state="ON", current_bid=106000)
    v = classify(l, RULES)
    assert v.label == "keep" and "cross-border" in v.reason
    l2 = Lot(site="hibid", lot_id="2", title="5 Foot Bush Hog", url="https://x", state="ON", current_bid=30)
    assert classify(l2, RULES).label == "skip"


def test_haul_more_brands():
    from auction_watch import haul
    assert haul.tonnes("Excavators", "2021 Link-Belt 350X 4EX Hydraulic Excavator") == 35
    assert haul.tonnes("Excavators", "2001 Volvo EW170 Excavator") == 17
    assert haul.tonnes("Excavators", "2022 kubota kx57-5 excavator") < 10
