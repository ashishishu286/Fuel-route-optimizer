# Fuel Route · Version 2.2

A Django REST API that compares fuel purchases along one US road route. Supply two places to get a cost breakdown, an ordered list of purchases, GeoJSON and an interactive map. The original two-field request still uses **500 miles of range, 10 mpg and cheapest mode**.

[Learn the code](LEARN.md) · [Five-minute Loom outline](LOOM.md) · [Verification](VERIFICATION.md) · [Postman collection](postman/Fuel-Route.postman_collection.json) · [Data credits](data/README.md)

**Reading the backend for the first time?** Follow [one request through three days of exercises](LEARN.md). Version 2.2 separates Redis coordination from pricing, isolates the route geometry calculations and documents the DP transition. It retains the V2.1 algorithms, vehicle defaults, per-client throttle, city corrections and map behavior. Seven [short tests](tests/test_walkthrough.py) demonstrate the decisions behind the code.

## What does skipping a stop cost?

On a live Chicago, IL to Los Angeles, CA route of 2,018.63 miles, both plans consumed 201.86 gallons. The default $3 extra allowance let the driver skip **11 purchases for $2.88 more**. The counts include the initial purchase.

| Plan | Fuel purchases | Total | Additional cost |
| --- | ---: | ---: | ---: |
| Cheapest | 19 | $612.26 | — |
| Balanced | 8 | $615.14 | $2.88 |

![Chicago to Los Angeles with both plans and an itemized stop list](docs/route.png)

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Routing by OSRM / FOSSGIS. These figures are from one run with the supplied CSV. Station locations use city centers. Prices, available routes and public service response times can change.

## Run locally

Use Docker with Compose v2. From the folder containing `compose.yaml`, run the following. On Fedora, prefix Docker commands with `sudo` if your user requires it.

```bash
cp -n .env.example .env
docker compose up --build
```

Wait for Gunicorn to listen on port 8000. Open the [trip planner](http://127.0.0.1:8000/), [interactive Swagger UI](http://127.0.0.1:8000/api/docs/) or [health check](http://127.0.0.1:8000/api/health/). No API key or geographic download is needed. The first uncached driving route requires internet access.

### Upgrading on Fedora

Extract the ZIP next to the previous project. If an older instance is running, run `sudo docker compose down` from its folder first to free port 8000. This preserves its PostgreSQL volume. A separate folder starts its own Compose project with the bundled price snapshot by default.

```bash
cd ~/Videos/fuel-route-v2.2
cp -n .env.example .env
sudo docker compose up --build
```

If you intentionally reuse the previous database, startup refreshes changed station locations while preserving stored prices. No new migration is needed for V2.2.

### Try a route

In a second terminal, try the original request or import the Postman collection. For the full collection, run in order with a 1,200 ms delay between requests. Request 03 uses the map URL saved by the previous POST.

```bash
curl -sS http://127.0.0.1:8000/api/route/ \
  -H 'Content-Type: application/json' \
  -d '{"start":"Chicago, IL","finish":"Los Angeles, CA"}' \
  | python3 -m json.tool
```

Open `map_url` in a browser. Switch plans using the two price cards. Click a group to zoom, or choose a purchase to inspect its address, reason and next leg. The gold label marks the lowest actual station price in the displayed plan. **Fit route** restores the overview.

| Task | Command from the project directory |
| --- | --- |
| Run tests | `docker compose exec web pytest -q` |
| Check services | `docker compose ps` |
| Read recent web logs | `docker compose logs --tail=60 web` |
| Replace all prices from the image's CSV | `docker compose exec web python manage.py load_fuel_data` |
| Stop while preserving the database | `docker compose down` |

Compose publishes only the web service on localhost. No source directory is mounted. Rebuild after edits, then explicitly reimport if the CSV changed. A manual import replaces the station snapshot. For a different file, use `docker compose cp prices.csv web:/tmp/prices.csv` and add `--file /tmp/prices.csv` to the import command.

### Run without Docker

Use Python 3.12, PostgreSQL and Redis. Create a database owned by your application user and grant that user permission to create the separate test database. Copy `.env.example` to `.env` and set the connection fields. The defaults use localhost and standard service ports.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_data --bootstrap
python manage.py check
pytest -q
gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 2 --timeout 45 --preload --no-control-socket
```

The pytest suite uses a real PostgreSQL test database and isolated Redis keys. It replaces OSRM at the HTTP boundary so tests send no public routing traffic.

## API

### `POST /api/route/`

Send JSON. Only `start` and `finish` are required. To request a shorter purchase list within a premium, try this example.

```json
{
  "start": "Chicago, IL",
  "finish": "Los Angeles, CA",
  "optimization": "balanced",
  "max_extra_cost": 3,
  "range_miles": 500,
  "mpg": 10
}
```

| Field | Default | Meaning |
| --- | --- | --- |
| `start`, `finish` | Required | US `City, ST` or `latitude,longitude` strings. You can mix formats. The 50 states and DC are supported. |
| `optimization` | `cheapest` | `cheapest` minimizes raw fuel cost. `balanced` searches for fewer purchases within budget. |
| `max_extra_cost` | 3 | Extra USD allowed over the cheapest plan, from 0 through 1,000 with up to two decimals |
| `range_miles` | 500 | Integer from 50 through 1,500 |
| `mpg` | 10 | Miles per gallon from 1 through 100 with up to two decimals |

The tank capacity equals range divided by mpg. For example, 600 miles at 15 mpg means a 40-gallon tank. Unknown fields return 400. A misspelled city can produce suggestions, with no automatic substitution. Use coordinates for an absent or ambiguous locality.

| Response | Meaning |
| --- | --- |
| `map_url`, `optimization` | Absolute link to the selected map and the selected mode |
| `comparison` | Cost and purchase count for each mode, plus `stops_saved` and `extra_cost` |
| `metadata` | Finished-plan cache hit, count of OSRM calls for this request and view time in ms before JSON rendering and network transfer |
| `distance_miles`, `duration_hours` | Route length and estimated driving time excluding stops and detours |
| `total_cost`, `total_stops`, `total_gallons` | Sum of USD receipts, number of positive purchases including origin, and fuel consumed |
| `stops` | Station identity and location, mile marker, price, gallons, cost, arrival and departure fuel, next leg, purchase reason and price source |
| `miles_off_route` on each stop | Straight-line distance from the estimated city center to the route. A virtual origin has no station offset. |
| `route_geojson` | Simplified GeoJSON LineString in longitude, latitude order. Equal resolved endpoints give a Point, no purchases, zero cost and no routing call. |
| `coordinate_accuracy`, `assumptions`, `attribution` | Location quality, model limits, any fallback and providers |

### Other endpoints

- `GET /api/route/<plan_id>/map/` reads a one-hour Redis snapshot. Add `?optimization=balanced` to view its alternative. No SQL or routing is required. Visitors fetch OpenStreetMap tiles separately. Anyone with the link can view it until expiry. Repeat the POST to refresh an expired map.
- `GET /api/health/` checks Redis connectivity and the station table. A 503 means a dependency is unavailable or the station table is empty. This check never calls OSRM.
- `GET /api/docs/` serves local Swagger UI. `GET /api/schema/` returns its OpenAPI 3.0.3 document.

| Status | Typical reason |
| --- | --- |
| 400 | Invalid fields, unknown city or out-of-US endpoint |
| 404 | Expired or unknown map |
| 405 / 415 | Wrong method or content type |
| 422 | No driving route, distinct locations snapped to one road point, or a gap beyond the vehicle range. Gap errors include both mile markers. |
| 429 | Client limit reached, routing slot busy or the same route already in progress. Observe `Retry-After`. |
| 503 | Upstream timeout, malformed route, missing prices or unavailable dependency |

## How the calculation works

1. The importer keeps the lowest retail price per US OPIS ID, breaking ties by input order. From 8,151 rows it excludes 620 non-US rows and removes 905 additional US rows. All 6,626 remaining IDs match a city. The lookup uses GeoNames, postal centers and Census data to resolve repeated names. Its 38,722 city keys pass state-boundary checks.
2. One indexed PostgreSQL bounding-box query finds candidate stations. A broad area can still favor a sequential scan. The cheapest station at each shared coordinate is enough for pricing.
3. NumPy projects cities onto the full route in blocks of 256 segments. Cumulative haversine miles are scaled to OSRM's road distance. The ten-mile corridor uses the full line. Only the display geometry is simplified.
4. The vehicle starts empty. Offers within ten miles of the snapped origin count as mile zero. If none exist, one additional aggregate query looks for the mean price within 50 miles, then the state mean, then the national mean. A virtual purchase has `estimated_price: true`, a `price_source` and null station ID, address and offset. The planner never fills a mid-route gap with an invented station.
5. Cheapest buys just enough to reach the first cheaper station. Otherwise it fills up and continues to the cheapest reachable station. A free destination prevents overbuying. The exchange argument and worked example are in [LEARN.md](LEARN.md#why-the-greedy-choice-works).
6. Balanced searches all offers by purchase count. It keeps the lowest unrounded cost for each arrival state, checks the premium against both raw and rounded totals and returns the original plan when it finds no shorter option. Two candidates with slightly different unrounded totals can reverse order after receipt rounding. The search can miss a shorter solution at that exact cent boundary.
7. Mileage is rounded to six decimals. Prices retain the CSV's eight decimals. Each purchase rounds half up to cents before summing. No fixed stop cost, reserve or minimum fill is imposed, so even a balanced plan may have small purchases.

## Caching, operations and limits

- The two modes share a one-hour bundle keyed by road, endpoint labels, vehicle, budget and price version. A separate 24-hour cache keeps raw geometry. Changing prices, vehicle or budget can reuse the route. A manual import changes the plan key after commit. Existing links keep their original snapshot until expiry. Redis restarts discard the local cache.
- The route API applies a best-effort per-IP limit of 60 requests per minute, including cache hits and invalid requests. Set `API_THROTTLE_RATE` in `.env` to adjust it. DRF uses Redis and ignores forwarding headers for this direct localhost setup. Clients behind one proxy can share a quota. Configure trusted proxies explicitly before deployment. Simultaneous requests can race, so use a gateway for a strict limit.
- A cold driving route uses one HTTP request. A repeat uses zero. Atomic Redis keys protect concurrent misses and reserve one shared public routing slot per second. The client sets connect and read timeouts, disables redirects and does no automatic retries. Successful requests log mode, time, cache status, call count and purchases.
- OSRM chooses a road route. The planner optimizes purchases on that route. It excludes detours, stop time, traffic updates, opening hours and vehicle-specific road restrictions. Only endpoints are checked against US boundaries. A route may cross another country. Incomplete coverage can produce 422 even where real pumps exist.
- The supplied prices are a snapshot and city matches cannot confirm individual exits. Real navigation would need verified pump coordinates, current prices, road access, a reserve and detour costs.
- The public demo is for light, noncommercial use and has no uptime guarantee. An uncached driving request sends endpoint coordinates to the provider. For a deployment use a dedicated `OSRM_BASE_URL`, contactable user agent, private Redis, unique secrets, HTTPS, authentication and request limits.
- References include [Django releases](https://www.djangoproject.com/download/), [DRF](https://www.django-rest-framework.org/), [OSRM HTTP API](https://project-osrm.org/docs/v26.6.1/http), [demo policy](https://github.com/Project-OSRM/osrm-backend/wiki/Demo-server), [FOSSGIS](https://routing.openstreetmap.de/about.html) and [tile policy](https://operations.osmfoundation.org/policies/tiles/).

## GitHub handoff

The ZIP includes Git history on `main` and no remote. A GitHub Actions workflow builds the Compose stack and runs checks on pushes and pull requests. To create a new private repository from the extracted project using an authenticated GitHub CLI, use `gh repo create fuel-route-v2.2 --private --source=. --remote=origin --push`. Keep the assessment data private unless its owner allows redistribution. Never commit `.env`.
