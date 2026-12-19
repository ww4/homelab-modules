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
| `config.toml` | Title, centre ZIP + radius, HiBid category ids, politeness. Created from `data/config.example.toml`. |
| `rules.toml` | Keep brands/keywords, junk brands/sellers/keywords. Created from `data/rules.example.toml`. |
| `auction-watch.db` | SQLite: `lots`, `votes` (thumbs), `runs` (the per-night report). |
| `www/index.html`, `www/photos/` | The page and every photo. nginx serves this directory. |

## Rules

Case-insensitive whole-word matches:

1. junk seller → **Skip**
2. junk brand in the title → **Skip**
3. serious brand or keep keyword in the title → **Keep**
4. junk keyword in title or description → **Skip**
5. otherwise **Maybe** (with "brand in description only" when that's why)

A serious brand beats a junk keyword, so "New Holland" isn't caught by a
"new" rule. Bare brand words that are ordinary English (Case, White,
Miller) are left out of the example list on purpose.

After editing `rules.toml`: `auction-watch reclassify` re-applies it to every
stored lot and re-renders, with no network.

Phase 2 hook: `rules.classify` returns `maybe` for everything the lists don't
decide, and `lots.verdict_source` records who decided. An AI scorer for the
Maybe pile writes `verdict`/`verdict_reason` with its own source.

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
