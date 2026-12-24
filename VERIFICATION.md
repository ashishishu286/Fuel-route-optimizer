# Version 2.1 verification

**77 tests passed** with real PostgreSQL and Redis. The three new tests cover the Williams location, independent client quotas including cache hits and forwarded headers, and the 503 response if Redis fails before the view. The rebuilt lookup differs from v2 only for Williams, AZ. Both station IDs 69426 and 72044 use that center. A broader automatic rule was rejected after it moved Pleasant Hill, NC to a different locality.

Replaying recorded OSRM responses gave 19 purchases for $612.26 and 8 for $615.14 on Chicago to Los Angeles, $84.95 on Fairfield to Chicago, and an explicit $57.44 state estimate on Los Angeles to San Diego. Equal endpoints still returned zero. The prior live HTTP, browser and Postman measurements below belong to v2. They were not newly measured for v2.1.

## Version 2 baseline

The app ran on localhost with two Gunicorn workers, PostgreSQL 16.2 and Redis 6.2.14. The Python environment used Python 3.12.16, Django 6.1.4, Django REST Framework 3.18.3 and Gunicorn 27.0.1.

### Live Chicago to Los Angeles request

The following measurements came from three HTTP POSTs on 24 December 2026. The first started with an empty Redis cache. The second repeated the request. The third selected Balanced with the same $3 budget. A GET of each returned map link also succeeded.

| Request | Client time | Django view | Plan hit | OSRM calls | Purchases | Cost |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| Cheapest | 5,092.41 ms | 5,081.65 ms | No | 1 | 19 | $612.26 |
| Cheapest again | 7.53 ms | 2.79 ms | Yes | 0 | 19 | $612.26 |
| Balanced | 10.08 ms | 4.06 ms | Yes | 0 | 8 | $615.14 |

OSRM returned a route of 2,018.628149 miles and a driving time of 35.356 hours. Both plans used 201.8628149 gallons. The response contained 765 display points. The first JSON body measured 28,399 bytes. The Balanced response measured 23,045 bytes. Client time includes local transfer and parsing up to receiving the HTTP response. View time excludes final rendering. These are sample observations, and public routing latency varies.

### Checks performed on v2

- Checked the Git archive, dependency consistency, Compose configuration, Django system checks and migration status. Tested startup against an empty database and repeated startup. A regression test corrects a deliberately wrong Fairfield record while preserving its custom price.
- Loaded 6,626 unique US station IDs across 48 states from 8,151 CSV rows. Excluded 620 non-US rows and 905 duplicate US rows. Zero unmatched station IDs. Rebuilding the two offline files from the same sources produced identical bytes.
- Checked every retained city center against the corresponding state polygon and 22 named localities against approximate expected coordinates. The corrected Fairfield, IL is at 38.37894, −88.35977. Its recorded road route to Chicago measured 268.72 miles. These checks establish the selected city, with no claim of pump-level accuracy.
- **74 pytest tests passed** with real PostgreSQL and Redis. The independent solvers compare 5,000 small trips against the greedy algorithm and 2,000 against the Balanced search. Tests check gaps, budget boundaries, tank levels, zero-distance trips, price fallbacks, US validation, errors, cache invalidation, map escaping and the HTTP contract.
- Tests replace the OSRM network boundary and assert exactly one outbound call across a new POST, its repeat and the map. Candidate lookup normally needs one SQL query. Estimating an absent starting price adds one aggregate query. A plan hit and map GET require zero station queries.
- On the bounding box in `LEARN.md`, PostgreSQL used `station_bbox_idx` and returned 97 rows in 0.127 ms in one `EXPLAIN ANALYZE` run. Plans and timings vary by area and database state.
- All **11 Postman requests and 35 assertions** passed in Newman against Gunicorn, including the short trip from coordinates, Fairfield to Chicago and a different vehicle. The desktop Postman application was not used.
- Checked Chromium at 1390 × 850 and 390 × 850. Submitted the trip form, checked a typo suggestion, switched plans, expanded a marker group, opened a purchase and restored the overview. The test also checked zero trips, estimated origins, external tile loading and behavior with tiles blocked. Swagger's Try it out sent a successful POST.
- Validated the OpenAPI document with Swagger Parser. Ran Ruff lint and formatting checks. After tightening the city-boundary filter, repeated the suite and replayed recorded OSRM responses to check Chicago, Fairfield, Los Angeles and a zero trip.

## Limits

Docker was unavailable in the verification environment. Compose configuration was validated, but the v2 image build, container networking, Redis 7 image and GitHub Actions workflow have yet to run there. The services ran directly on Linux. No public repository was created, no Loom was recorded and no production load test was performed.

The main uncertainties are historical prices, city-level positions, incomplete station coverage and ignored detours. Balanced respects the configured extra budget, but per-receipt cent rounding can affect ties. Public OSRM and OpenStreetMap availability are outside the application's control.
