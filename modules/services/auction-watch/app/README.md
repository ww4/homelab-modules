# auction-watch

Collects open equipment-auction lots every night, sorts each one Keep /
Maybe / Skip with an editable rules file, downloads its photos, and renders
one dense photo-grid page. Scrolling never waits on a remote image server,
and the import-junk pile is hidden until you ask for it.

Bidding always happens on the original site: every card links there.

## Sources

| Site | Status | How |
|---|---|---|
| HiBid | ✅ | The public GraphQL lot search the hibid.com pages call (`/graphql`, `lotSearch`), filtered by category and by ZIP + radius. `countAsView: false`, so collection doesn't inflate lot view counts. No login. |
| GovDeals | ✅ | The search API the govdeals.com pages call (`<maestroUrl>/search/list`), with the API key the home page publishes in its own config, read fresh each run (operator-approved). Agricultural & Forestry + Heavy Equipment categories, nationwide unless `states` is set (its ZIP-radius parameter returned nothing in testing). Photos from its image service as WebP. |
| Proxibid, Equipmentfacts | — | Phase 2. Sandhills (Equipmentfacts) terms forbid scraping. |

Politeness: one request at a time, `request_delay_s` (5 s, the sites'
robots.txt `Crawl-delay`) between searches and `photo_delay_s` between photo
downloads. A 401/403/429 or a challenge page stops that source for the night
and is reported; nothing retries harder. Only `/graphql` and lot pages are
touched, none of the robots.txt `Disallow` paths.

## Files under `$AUCTION_WATCH_HOME`

| | |
|---|---|
| `config.toml` | Title, `[home]` ZIP, optional search radius, HiBid category ids, politeness. Created from `data/config.example.toml`. |
| `rules.toml` | Keep brands/keywords, junk brands/sellers/keywords. Created from `data/rules.example.toml`. |
| `auction-watch.db` | SQLite: `lots`, `votes` (thumbs), `runs` (the per-night report). |
| `www/index.html`, `www/photos/` | The page and every photo. nginx serves this directory. |

## Rules

Written for a used-equipment dealer: high-value machines from anywhere in
the country, smaller things only nearby. Every verdict carries a one-line
reason. In order:

1. **Junk, whatever the price**: junk seller, junk brand in the title,
   `skip.always` phrases ("w/ Kubota engine" imports), then, unless a serious
   brand is in the title, a junk title opening ("New …") or junk keyword.
2. **What is it**: a *machine* (`value.machines`: tractor, combine, loader,
   dozer…), an *implement* (`value.implements`, plus `value.attachments`, so
   an "excavator bucket" is not an excavator), or *other*. *High value* means
   a bid of `high_bid` or more, or a machine from `recent_year` on. Parts and
   consumables (`value.low_value`: mulch, filters, toys…) are Skip unless high.
3. **Far** (beyond `near_miles` of `[home]` in config.toml): high value is
   Keep, a serious-brand machine is Maybe ("check the price"), the rest Skip.
4. **Near**: high value or a serious-brand machine is Keep; a serious-brand
   implement is Keep once recent or bid past `implement_bid`; other machines and
   implements are Maybe; anything else is Skip under `small_bid`.

**Too big to haul** (`[haul]`): excavators over `max_excavator_tonnes` (15)
and dozers over `max_dozer_tonnes` (25) are Skip whatever the price, sized
from the model number (`haul.py`: Cat 336 ≈ 36 t, Deere 245P ≈ 24 t, Komatsu
PC490 ≈ 49 t, Cat D8 ≈ 38 t). An unknown size is never Skipped for size.

**Equipment type** (`[[types]]`, first match wins): every lot gets one, and
the page shows a button per type with counts. Attachment words only count
before "with"/"w/", so "excavator with thumb" is an excavator.

Lots in `far_states` (Canadian provinces by default) count as far.
A lot with no usable location counts as near, so a missing ZIP never hides
anything. Distances come from `data/zip3.json`: the centroid of each 3-digit
ZIP prefix, derived from the US Census Bureau 2023 ZCTA Gazetteer (public
domain), good to a few tens of miles.

After editing `rules.toml`: `auction-watch reclassify` re-applies it to every
stored lot (recomputing distances) and re-renders, with no network.

Photos are fetched only for lots that aren't Skip; a Skip lot shown with
"Skip" toggled on uses the site's own image.

Phase 2 hook: `lots.verdict_source` records who decided. An AI scorer for
the Maybe pile writes `verdict`/`verdict_reason` with its own source.

## Thumbs

👍/👎 on a card POSTs to `/api/vote`; the `votes` table keeps the vote plus
the rules' verdict at the time, which is the material for tuning the lists:

```sql
SELECT verdict, vote, title FROM votes WHERE vote != 0 ORDER BY at DESC;
```

## Commands

```
auction-watch collect      # the nightly run; exit 1 if a source is blocked, failed, or returned 0 lots
auction-watch page         # re-render from the database
auction-watch reclassify   # re-apply rules.toml, re-render
auction-watch report       # last run per site, photos on disk
auction-watch serve --port 3342 [--static]   # vote endpoint on loopback (--static also serves www/)
```

Finding HiBid category ids:

```
curl -s https://hibid.com/graphql -H 'content-type: application/json' \
  -d '{"query":"{ categoryTree(input:{allCategories:true, flatCategories:true}) { id fullCategory } }"}' \
  | jq -r '.data.categoryTree[] | "\(.id)\t\(.fullCategory)"' | grep -i farm
```
