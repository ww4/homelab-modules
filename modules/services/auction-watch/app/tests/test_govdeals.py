import pytest

from auction_watch.sources.govdeals import SiteChanged, page_settings, to_lot

ROW = {
    "accountId": 5859, "assetId": 10494, "auctionId": 2, "assetShortDescription": "1998 John Deere 6400 tractor 4,100 hrs",
    "makebrand": "", "model": "", "modelYear": "", "categoryDescription": "Tractor - Farm",
    "locationCity": "Sisters", "locationState": "OR", "locationZip": "97759", "currentBid": 7.0,
    "assetAuctionEndDateUtc": "2026-12-19T02:30:00Z", "photo": "5859_10494_abc.png?cb=261203114933",
    "companyName": "State of Oregon", "displayEventId": "GD-Event [NA]",
}


def test_to_lot():
    lot = to_lot(ROW, "https://assets.example/assets", ["John Deere"])
    assert lot.lot_id == "5859-10494"
    assert lot.url == "https://www.govdeals.com/asset/10494/5859"
    assert lot.make == "John Deere" and lot.year == 1998 and lot.hours == 4100
    assert lot.thumb_url == "https://assets.example/assets/photos/5859/5859_10494_abc.png?cb=261203114933&w=350"
    assert lot.closes_at.endswith("Z")


def test_page_settings():
    html = '{"maestroUrl":"https://m.example","maestroApiKey":"k","optimizerServerUrlAssets":"https://a.example"}'
    assert page_settings(html)["maestroApiKey"] == "k"
    with pytest.raises(SiteChanged):
        page_settings("<html></html>")
