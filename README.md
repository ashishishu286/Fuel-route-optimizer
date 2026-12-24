# Fuel Route

A Django REST API that finds low-cost fuel purchases along a single US driving route. Send two locations and get an itemized plan, a GeoJSON line and a link to an interactive Leaflet map. The assignment's vehicle has a 50-gallon tank, a 500-mile range and fuel economy of 10 mpg.

**For an assessment demo only.** The supplied prices are a snapshot. Locations are city estimates. A real trip would require verified pump coordinates, detour distances and a fuel reserve.

[Study guide](LEARN.md) · [Five-minute Loom outline](LOOM.md) · [Verification](VERIFICATION.md) · [Postman collection](postman/Fuel-Route.postman_collection.json) · [Data sources](data/README.md)

## Start with Docker Compose

Install Docker with Compose v2. From the directory containing `compose.yaml`, run the commands below. If you already configured `.env`, keep your copy.

```bash
cp .env.example .env
docker compose up --build
```

Wait for Gunicorn to listen on port 8000. On the first boot the web container runs migrations and imports the bundled CSV. Later boots skip the import if the table has rows. Only the web service is published, on `127.0.0.1:8000`. The example credentials are for this local demo. For a shared environment, set unique secrets, an appropriate host allowlist and a contactable routing user agent.

In a second terminal, run the following request or import the Postman collection. No API key is required.

```bash
curl -sS http://127.0.0.1:8000/api/route/ \
  -H 'Content-Type: application/json' \
  -d '{"start":"Chicago, IL","finish":"Los Angeles, CA"}' \
  | python3 -m json.tool
```

Open the returned `map_url` in a browser on the same machine. Choose a stop in the list to see the CSV address. Click a numbered group to zoom in. Use **Fit route** to return to the overview. The line and markers work even when the external tile service is slow.

| Common task | Command |
| --- | --- |
| Run all tests | `docker compose exec web pytest -q` |
| View recent logs | `docker compose logs --tail=60 web` |
| Check dependency services | `docker compose ps` |
| Reimport the CSV inside the image | `docker compose exec web python manage.py load_fuel_data` |
| Stop and keep the PostgreSQL volume | `docker compose down` |

There is no source bind mount. After changing code or the CSV, rebuild with `docker compose up --build`, then explicitly reimport changed data. Reimport replaces the station snapshot. To test a separate file, copy it into the web container with `docker compose cp prices.csv web:/tmp/prices.csv` and use `--file /tmp/prices.csv` on the import command.

### Without Docker

Use Python 3.12, a running PostgreSQL server and Redis. Create an empty PostgreSQL database and a user that owns it. The test runner needs permission to create a separate test database. From the project root, create `.env` from the example and set the connection fields to match your local services. The example uses standard ports on localhost.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_data
python manage.py check
pytest -q
gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 2 --timeout 45 --preload --no-control-socket
```

The bundled data is ready to use. No geographic downloads are required. Tests use a real PostgreSQL test database and namespaced Redis keys. They stub OSRM so running the suite sends no public routing traffic.

## API

### `POST /api/route/`

Supply JSON fields `start` and `finish` as `City, ST` or `latitude,longitude`. You can mix formats, for example `{"start":"41.85003,-87.65005","finish":"Milwaukee, WI"}`. Use the 50 states or DC. Endpoint validation does not prevent a route from crossing a border. Coordinates are checked against a simplified US boundary. The lookup covers 38,729 city keys, with aliases such as NYC and St. Louis.

| Response field | Meaning |
| --- | --- |
| `map_url` | Absolute map link for this cached plan |
| `metadata` | `cache_hit` for the finished plan, `external_calls` for OSRM calls made in this request, `time_ms` for view time before JSON rendering and network transfer |
| `start`, `finish` | Resolved labels |
| `distance_miles`, `total_gallons`, `total_cost`, `currency` | OSRM distance converted to miles, gallons purchased, sum of rounded purchase costs, USD |
| `stops` | Ordered positive purchases. Each includes station ID, name, address, city, state, latitude, longitude, mile marker, unit price, gallons, cost and an estimated-price flag |
| `assumptions`, `attribution` | Model limits, fallback notice when applicable and data providers |
| `route_geojson` | Simplified GeoJSON LineString in **longitude, latitude** order |

### `GET /api/route/<plan_id>/map/`

Use the returned link. It reads a one-hour Redis snapshot. The request does no SQL or routing. Each visitor's browser fetches OpenStreetMap tiles separately. An expired or missing key returns 404, so submit the same POST to refresh it. Anyone who has the link can see the plan.

| Status | Typical reason |
| --- | --- |
| 400 | Missing, identical, unknown or out-of-US endpoint |
| 404 | Expired or unknown map |
| 405 / 415 | Wrong HTTP method or content type |
| 422 | No road route, endpoints snapped to the same road point, or a fuel gap over 500 miles. Gap errors include both mile markers |
| 429 | Demo routing slot busy or route already in progress. Wait at least the `Retry-After` interval |
| 503 | Upstream timeout, bad routing response, Redis or database unavailable, or empty station table |

## How pricing works

1. The importer keeps the lowest retail price per US OPIS ID. Equal prices retain the first row. Of 8,151 source rows, 620 were outside the US and 905 were additional US rows for existing IDs. All 6,626 remaining IDs matched a city. A complete city match does not verify pump locations.
2. PostgreSQL filters a padded route bounding box with one query. A B-tree index covers longitude and latitude. Broad routes may favor a sequential scan. Only the cheapest station at each identical position is needed.
3. NumPy computes cumulative haversine miles, rescales to the OSRM total, and projects city centers onto nearby segments. The search uses full geometry in blocks of 256 segments. The response simplifies the line only afterward.
4. Stations within 10 miles of the snapped origin count as mile zero. The vehicle starts empty. When none is available, one extra SQL aggregate supplies the mean imported US price for a virtual purchase at the origin. Its station ID and address are null, and `estimated_price` is true.
5. On a fixed route, buy enough to reach the first cheaper station. Otherwise fill to capacity and go to the cheapest reachable one. A free destination prevents excess purchases. Subtract carried fuel before buying. [The proof and worked example](LEARN.md#why-the-greedy-choice-works) explain the assumptions.
6. Distances are rounded to six decimal miles. Decimal arithmetic preserves all eight source price decimals. The planner minimizes unrounded fuel expenditure. Each purchase is rounded half up to cents and the receipts are added. Very small purchases and many stops can occur because there is no fixed cost per stop.

## Performance and operational limits

- The finished plan is cached for one hour. The full route is cached separately for 24 hours. A new station import changes the plan key after commit, so a route can be repriced with zero OSRM calls. Older map links retain their snapshot until expiration. Redis restarts discard the cache in Compose.
- A cold success makes one OSRM request. A repeat makes zero. Redis also guards against simultaneous duplicate route requests and reserves one shared slot per second. The client sets connect and read timeouts, disables redirects and makes no automatic retries.
- OSRM returns a driving route. It does not optimize which roads to take for fuel, check truck restrictions, enforce a reserve, price detours, or account for station opening hours. Some regions have sparse or absent CSV coverage. Missing coverage can produce a 422 even where real pumps exist.
- The public demo is for light, noncommercial use, with no uptime or latency guarantee. An uncached request sends the endpoint coordinates to the provider. Use a dedicated OSRM endpoint for production via `OSRM_BASE_URL`. Keep Redis private, and add deployment-specific authentication, HTTPS and request limits before exposing the application.
- See [Django releases](https://www.djangoproject.com/download/), [DRF](https://www.django-rest-framework.org/), [OSRM HTTP API](https://project-osrm.org/docs/v26.6.1/http), [demo policy](https://github.com/Project-OSRM/osrm-backend/wiki/Demo-server), [FOSSGIS](https://routing.openstreetmap.de/about.html) and [tile policy](https://operations.osmfoundation.org/policies/tiles/).

## GitHub handoff

The archive includes Git history on `main` and no remote. If you want to push this copy from a machine with the GitHub CLI signed in, run `gh repo create fuel-route --private --source=. --remote=origin --push` from the extracted project. Keep the assessment data private unless its owner allows redistribution. Never commit `.env`.
