from pathlib import Path

from auction_watch import extract
from auction_watch.models import Lot
from auction_watch.rules import Rules, classify

RULES = Rules.load(Path(__file__).parent.parent / "src/auction_watch/data/rules.example.toml")


def lot(title, desc=None, seller=None):
    return Lot(site="hibid", lot_id="1", title=title, description=desc, seller=seller, url="https://x")


def test_serious_brand_is_keep():
    assert classify(lot("2018 John Deere 9620RX Tractor"), RULES).label == "keep"


def test_new_holland_is_not_caught_by_new():
    v = classify(lot("New Holland T7.270 tractor"), RULES)
    assert v.label == "keep", v


def test_unused_deere_stays_keep():
    assert classify(lot("Unused John Deere 3 pt hitch"), RULES).label == "keep"


def test_junk_brand_beats_everything():
    assert classify(lot("AGT Industrial QK16R mini excavator"), RULES).label == "skip"


def test_junk_keyword_skips_unbranded():
    assert classify(lot("New/Unused 72in skid steer grapple"), RULES).label == "skip"


def test_carrying_case_is_not_case_ih():
    assert classify(lot("Tool set in carrying case"), RULES).label == "maybe"


def test_brand_only_in_description_is_maybe():
    v = classify(lot("Hay rake", desc="fits John Deere"), RULES)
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
    assert classify(lot("New Holland 467 haybine"), RULES).label == "keep"
    assert classify(lot("New Idea 12A manure spreader"), RULES).label == "keep"
