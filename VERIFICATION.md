# Test results

| Check | Recorded result |
| --- | --- |
| [pytest](tests/) with PostgreSQL 16, Redis 7 and fixed routing responses | **117 passed** |
| [Live Postman collection](postman/Fuel-Route.postman_collection.json) with Newman 6.2.3 | **11 requests, 35 assertions, 0 failures** |
| First import of the bundled CSV | 6,626 stations loaded, 620 non-US rows excluded, 905 duplicate US rows resolved, 0 unmatched stations |
| Repeat bootstrap on the same data | 0 coordinates changed, prices preserved |
| Alembic schema check | No pending changes |
| HTTP smoke tests on Linux | Gunicorn ASGI and Uvicorn both served the planner, docs, schema, health check, maps and 14 static assets |

## Reproduce the checks

Start the [local stack](README.md#quick-start). Run the following from the repository root in a second terminal.

```sh
docker compose exec web python -m pytest -q
docker compose exec web alembic check
curl -fsS http://127.0.0.1:8000/api/health/
```

For a native installation, use `python -m pytest -q` and `alembic check` in the active environment. The test login must be able to connect to `postgres` and create a temporary database. Tests use isolated Redis key prefixes. The [CI workflow](.github/workflows/test.yml) also checks the generated schema and opens a zero-distance map without calling OSRM.

### What the 117 tests cover

| Cases | Coverage |
| ---: | --- |
| 45 | [HTTP API](tests/test_api.py) including cache hits, missing routes, price estimates, throttling, dependency failures and map escaping |
| 20 | [Place resolution](tests/test_places.py) including US boundaries, aliases and locality checks |
| 6 | [Cheapest](tests/test_optimizer.py) and [balanced](tests/test_balanced.py) plans, including comparisons with exhaustive solvers on 5,000 trips and 2,000 budgets |
| 6 | [CSV import](tests/test_import.py) and [station matching](tests/test_stations.py), including query counts and segment projection |
| 7 | [Focused examples](tests/test_walkthrough.py) covering validation, transaction rollback, locking, tie-breaking and dynamic programming |
| 27 | [API regression tests](tests/test_golden.py) comprising 24 groups, one schema check and two long-query cases |
| 6 | [Web behavior](tests/test_web.py) covering content negotiation, long queries, static files and range requests |

## Numerical checks

The 24 replay groups contain 202 requests, including 61 successful fuel plans. They use [fixed OSRM responses](tests/golden/osrm.json) so road changes cannot affect the result. The tests compare status codes, decoded JSON values, purchase order, map links, SQL counts, cache versions and routing arguments. Elapsed time is checked separately. Numeric comparisons use no tolerance in the replay.

For example, the [fixed cross-country fixture](tests/golden/responses/02_supplied_snapshot.json) yields 11 purchases for $600.63 in cheapest mode and 7 for $601.47 in balanced mode. The [live example](docs/live-route.json) uses a different road geometry. Its totals are specific to that response.

<details>
<summary>Five reference cases with explicit expectations</summary>

All 27 files in [the reference set](tests/golden/) are preserved. The tests check these cases explicitly.

| Fixture | Expectation and reason |
| --- | --- |
| `responses/19_media_and_json.json` → `pretty_json` | HTTP 200. The JSON values match. The renderer ignores the `indent` media parameter. |
| `responses/19_media_and_json.json` → `query_too_many` | HTTP 400. An empty object returns missing-field errors regardless of the number of query parameters. |
| `responses/20_routes_and_maps.json` → `schema` | HTTP 200. The Pydantic-generated OpenAPI 3.1 document is checked against the reference paths, field sets, required fields and numeric limits. |
| `transport.json` → index 0 | HTTP 400 with missing-field JSON for `{}` and 1,001 query fields. |
| `transport.json` → index 1 | HTTP 400 for the same request with UTF-8 declared. An explicit charset does not change body validation. |

</details>

## Live routing

With the server running on port 8000 and Node.js available, run

```sh
npx --yes newman@6.2.3 run postman/Fuel-Route.postman_collection.json --delay-request 1200 --timeout-request 36000
```

In Postman, set `base_url` to `http://127.0.0.1:8000` and run the collection in order with a 1,200 ms delay. Request 03 opens the map saved by request 02. The collection checks fuel balances, receipts, range, cache reuse, the balanced budget, invalid inputs and readiness. This run depends on OSRM availability. A successful health check only confirms the station table and Redis.
