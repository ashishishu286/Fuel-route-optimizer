# Fuel Route Optimizer verification

Tests ran on Linux with Python 3.12, PostgreSQL 16 and Redis 7. The suite covers the FastAPI endpoints, CSV imports, geographic matching, fuel calculations, caching and HTML maps.

## Results

| Check | Result |
| --- | --- |
| Core test cases | 84 passed. API 45, import 3, stations 3, walkthrough 7, places 20, optimizer 4, balanced 2 |
| Golden replay | 24 ordered groups containing 202 requests, including 61 successful plans and 36 mocked OSRM calls |
| Contract checks | One generated OpenAPI comparison and two long-query probes |
| New web checks | Six cases covering valid long queries, ignored Accept parameters, long Accept lists and the 14 static assets |
| Combined pytest suite | 117 passed |
| Numerical comparison | No differences in the 61 plans. All stops, costs, fuel values, coordinates, comparisons, origins, map IDs and cache flags were compared |
| Static and schema checks | Ruff check and format passed. The generated 3.1.0 schema passed `openapi-spec-validator` |
| Integration | PostgreSQL schema setup, automatic load, repeat bootstrap, health, maps, Gunicorn ASGI and Uvicorn worked locally |
| Live Postman | Newman 6.2.3 completed 11 requests and 35 assertions with zero failures. [Full console output](docs/postman-output.txt) |
| Docker Compose | Could not start. The environment has no Docker executable or daemon socket. The native checks used the same entry point, separate local service addresses and local servers |
| GitHub Actions | Workflow added. Its YAML was parsed and its HTTP smoke checks were exercised locally. No push or hosted workflow run |
| Other platforms | Native Windows and macOS setup instructions are included. Those systems were unavailable for testing |

The seven core modules contain 50 test functions with 135 explicit assertions. Parameterization brings the case count to 84. The SQL checks count statements executed by SQLAlchemy. The import and failure tests commit or roll back in a temporary PostgreSQL database. Each test has its own Redis key prefix when needed.

## Every changed fixture expectation

All 27 files under `tests/golden/` are byte-identical to the baseline. This includes `inputs.json`, `osrm.json`, `transport.json` and all 24 files under `responses/`. The following five entries explain every deliberate exception or formatting change in the replay. The new expectations live in [test_golden.py](tests/test_golden.py) and [test_web.py](tests/test_web.py).

| Fixture, relative to `tests/golden/` | Recorded result | Current expectation and reason |
| --- | --- | --- |
| `responses/19_media_and_json.json` → `pretty_json` | 200 with `Accept: application/json; indent=3` and indented JSON | 200 with the same parsed JSON. The indent parameter is ignored. A separate test verifies that no pretty printing is requested from the renderer. |
| `responses/19_media_and_json.json` → `query_too_many` | 400 HTML at the query-field limit | 400 JSON for the two missing fields in `{}`. Query count no longer blocks body validation. |
| `responses/20_routes_and_maps.json` → `schema` | 200 with the hand-authored OpenAPI 3.0.3 document | 200 with generated OpenAPI 3.1.0. The test compares the served schema with FastAPI's schema and checks the public paths, model properties, required fields, precision, defaults and route errors against the contract. |
| `transport.json` → index 0, `application/json` | 400 HTML for 1,001 query fields | 400 with the same missing-field JSON as an ordinary empty object. The query guard was removed. |
| `transport.json` → index 1, `application/json; charset=utf-8` | 500 HTML during early request parsing | 400 with missing-field JSON. The application no longer manufactures a server error based on the charset. |

The two long-query probes now return

```json
{"start":["This field is required."],"finish":["This field is required."]}
```

The same two requests with valid trip data return 200. The Accept truncation checks use new test inputs. They place a JSON token after 900 other entries and use a long parameter on a JSON token. No older fixture contained those inputs.

### Comparison rules for all groups

- Assert status for every step. All 202 application statuses still match. The separate UTF-8 transport probe changed from 500 to 400 as requested.
- Compare decoded JSON objects and arrays, including all fields and numerical values, without a tolerance. Validate nonnegative `metadata.time_ms` separately. The fixed host, cache versions and deterministic IDs make it possible to compare the complete map URLs.
- Compare rendered HTML and empty bodies directly, except for the explicitly listed query-limit cases. Check SQL counts, OSRM arguments and cache versions independently.
- Compare `Retry-After` and redirect destinations when expected. Ignore header order, casing, server identity, automatic cache headers, content lengths, JSON whitespace and key order. FastAPI serves the static files directly. Different ETags, last-modified values and cache policies are possible.
- No fixtures were deleted, regenerated from FastAPI, marked as expected failures or skipped. Tests against the live OSRM demo are separate from deterministic replay.

## Schema differences

[Full sorted unified diff](docs/openapi.diff) compares the reference schema with the generated document. JSON object keys were sorted for readability. All three API paths and the field sets and required fields on `Trip`, `Plan` and `Stop` remain the same.

- FastAPI generates OpenAPI 3.1.0 operation IDs, descriptions, property titles, references and JSON Schema null unions. The reference fixture uses OpenAPI 3.0.3.
- Decimal request fields advertise numeric or string input. Numeric limits and `multipleOf: 0.01` are retained. Pydantic serializes the defaults in the schema as `"10.00"` and `"3.00"`. The route still returns numeric MPG and budget values.
- The generated components include typed geometry, metadata, summaries, comparison, health and error responses. Currency, coordinate accuracy and price source are constrained. The route documents 404, 405 and 406 as well as 400, 415, 422, 429 and 503. The 429 response documents `Retry-After`.
- Validation returns 400. The 422 union describes only fuel gaps and unavailable routes. The map documents the path pattern, allowed mode, JSON mode error and HTML response. The schema and docs themselves stay outside the three business API paths.

## Sample runs

A fixed synthetic Chicago to Los Angeles road with the bundled CSV yields $600.63 over 11 purchases in cheapest mode, $601.47 over 7 purchases in balanced mode, and $401.58 over 6 purchases with a 600-mile range, 15 MPG and $5 budget. All four variants in the socket check, including the fractional case, reuse one stubbed road.

A separate run using the public OSRM demo produced the following fields for Chicago to Los Angeles. The real road differs from the fixed test geometry. Live results can change as routing data changes.

```json
{
  "distance_miles": 2018.628025,
  "comparison": {
    "cheapest": {"total_cost": 612.26, "total_stops": 19},
    "balanced": {"total_cost": 615.14, "total_stops": 8},
    "stops_saved": 11,
    "extra_cost": 2.88
  }
}
```

See [the full sample response](docs/live-route.json). Its map URL identifies a local cache snapshot and expires after an hour. Submit the trip on your own server to get a working link.

### Selected command output

```text
$ docker compose up --build --wait
bash: docker: command not found

$ sh entrypoint.sh alembic check
Loaded 6626 stations. Non-US rows: 620. Duplicate US rows: 905. Unmatched stations: 0.
No new upgrade operations detected.

$ python -m scripts.load_fuel_data --bootstrap
Refreshed 0 station coordinates. Prices unchanged.

$ python -m scripts.load_fuel_data --if-empty
Stations already loaded.

$ python -m pytest -q
........................................................................ [ 61%]
.............................................                            [100%]
117 passed in 6.73s

$ curl -fsS http://127.0.0.1:8000/api/health/
{"status":"ok","postgresql":"ok","redis":"ok"}
```

The application logs omit the route names. The CLI output supplied here comes from local runs. The Postman console also includes the Node.js deprecation warning emitted by the installed Newman dependency.
