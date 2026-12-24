# Fuel Route 2.2 verification

Checked on 25 December 2026 (IST). The services ran directly on Linux with Python 3.12.16, Django 6.1.4, DRF 3.18.3, Gunicorn 27.0.1, PostgreSQL 16.2 and Redis 6.2.14.

## What changed in the refactor?

The route view delegates to `planning.plan_trip`. Redis operations live in `trip_cache.py` and NumPy calculations in `geometry.py`. The two optimizers use the same decisions as version 2.1. The Swagger contract moved into `planner/openapi.json` and identifies version 2.2.0. The CSV, geographic lookups, database schema, Docker configuration, dependency versions, browser templates and Postman requests remain unchanged.

## Did the responses change?

I ran both versions against the same PostgreSQL price snapshot with isolated Redis prefixes, matching price-version identifiers and recorded OSRM responses. All 18 cases produced identical status codes, JSON after excluding `metadata.time_ms`, SQL counts and outbound call counts. The 13 successful cases also produced identical map HTML. Each map GET used zero SQL queries.

The cases included a new road, its repeat, a mode switch, custom vehicle and budget, an infeasible gap, zero premium, fractional mpg, alternate spelling, coordinate input, Fairfield to Chicago, an estimated LA origin, two zero-distance requests, a typo, non-US input, an unknown field, invalid range and a new price version.

## Live route and cache

These results came from three consecutive HTTP POSTs to two local Gunicorn workers. The first request used the public OSRM server. Each returned map opened successfully.

| Chicago, IL to Los Angeles, CA | Client elapsed | View elapsed | OSRM calls | Purchases | Cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| First request | 6,600.85 ms | 6,588.57 ms | 1 | 19 | $612.26 |
| Identical repeat | 3.93 ms | 1.09 ms | 0 | 19 | $612.26 |
| Switch to Balanced | 5.53 ms | 2.01 ms | 0 | 8 | $615.14 |

One road covered 2,018.628149 miles and used 201.8628149 gallons. View time excludes final rendering and network transfer. Public-server latency varies.

## Local performance comparison

To isolate the application, I replayed the same Chicago OSRM response via the Django test client. Both versions used PostgreSQL and Redis. Each version ran in eight processes, alternating the order of versions across pairs. Each process discarded one warm-up round, then measured six rounds of a cold road and plan followed by five cached POSTs. The cold measurements include parsing the recorded response and computing both modes. They exclude the public network.

| Median client time | Samples per version | V2.1 | V2.2 |
| --- | ---: | ---: | ---: |
| Cold road and plan | 48 | 85.79 ms | 79.96 ms |
| Finished plan hit | 240 | 2.11 ms | 1.98 ms |

In an earlier, smaller trial before moving a repeated subtraction outside the inner DP loop, the cold medians were 77.70 ms and 81.35 ms respectively. The order changed across runs. These results show comparable performance in this environment. They do not establish a speedup or predict production throughput.

## Other checks

- **84 pytest tests passed**, including all 77 original tests. The independent solvers compare 5,000 greedy and 2,000 balanced cases. The seven new [walkthrough tests](tests/test_walkthrough.py) cover parsing, transaction rollback, duplicate workers, lock cleanup, tied prices, DP pruning and positive purchases.
- All **11 Postman requests and 35 assertions** passed through Newman against the running API. The desktop Postman GUI was not used.
- Chromium checks at desktop and phone widths covered the form, typo suggestions, map grouping, switching plans, stop popups, fit control, a virtual origin, a zero trip and a Swagger request. The route overlays and itinerary also worked with external tiles blocked.
- Imported 6,626 stations from 8,151 rows with 620 non-US rows excluded, 905 duplicates removed and zero unmatched IDs. The study guide's PostgreSQL example used a bitmap index scan on `station_bbox_idx` and returned 97 rows. A wide route may use another plan.
- Validated the OpenAPI document with Swagger Parser, ran Ruff checks, checked Django migrations and validated the Compose configuration. The archive check covers clean extraction, Git integrity, bootstrap on a new database, repeat startup and pytest.

## Limits

Docker and its daemon were unavailable here. The container build, Compose networking, Redis 7 image and GitHub Actions run remain unverified. No GitHub push or Loom recording was performed.

Station positions are city estimates and the CSV is a price snapshot. Detours, reserve fuel and time per stop are excluded. Balanced checks both the raw and rounded premium. Per-receipt rounding can still change the ranking of near-tied plans.
