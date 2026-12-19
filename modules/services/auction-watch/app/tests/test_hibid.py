from auction_watch.config import HiBidSearch
from auction_watch.sources.hibid import to_lot

ROW = {
    "id": 336372149, "lead": "2018 John Deere 9620RX Tractor", "description": "<p>2,345 hrs&nbsp;</p>",
    "lotNumber": "2", "pictureCount": 48,
    "featuredPicture": {"fullSizeLocation": "https://cdn.hibid.com/img.axd?id=1&sz=MAX", "thumbnailLocation": None},
    "lotState": {"highBid": 150000.0, "bidCount": 12, "isClosed": False},
    "auction": {"id": 801432, "eventName": "Farm sale", "eventCity": "Markleville", "eventState": "IN",
                "eventZip": "46056", "bidCloseDateTime": "2026-12-20T19:00:00", "distanceMiles": 120.5,
                "auctioneer": {"name": "Some Auctions"}},
}


def test_to_lot():
    lot = to_lot(ROW, HiBidSearch(category=1100, label="Tractors"), ["John Deere"])
    assert lot.lot_id == "336372149"
    assert lot.url == "https://hibid.com/lot/336372149/2018-john-deere-9620rx-tractor"
    assert lot.make == "John Deere" and lot.year == 2018 and lot.hours == 2345
    assert lot.thumb_url.endswith("&h=350&w=350")
    assert lot.seller == "Some Auctions" and lot.closes_at == "2026-12-20T19:00:00"
    assert lot.description == "2,345 hrs"
