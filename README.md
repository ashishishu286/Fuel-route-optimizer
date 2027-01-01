# Fuel Route Optimizer

Plan where to stop and how much fuel to buy along a US driving route. The FastAPI service compares the cheapest plan with an alternative that trades a small price increase for fewer stops. Both appear on the same interactive map.

**Python 3.12 · FastAPI · PostgreSQL · Redis · NumPy · Leaflet · Docker**

[Quick start](#quick-start) · [API](#api) · [How it works](#how-it-works) · [Test results](VERIFICATION.md) · [Data sources](data/README.md)

## Chicago to Los Angeles

On this 2,018.6-mile trip, the balanced plan cut fuel purchases from **19 to 8** for **$2.88 extra**. Both plans used a 500-mile range, 10 MPG and the same road. The extra spending limit was $3.

| Plan | Fuel purchases | Fuel cost |
| --- | ---: | ---: |
| Cheapest | 19 | $612.26 |
| Balanced | 8 | $615.14 |

![Fuel itinerary from Chicago to Los Angeles with the two plan totals, individual receipts and numbered stops on the map](docs/route.png)

Each purchase includes the mile marker, gallons to buy, cost and fuel remaining on arrival and departure. The first fill counts as a purchase. These figures come from [one recorded API response](docs/live-route.json) using the bundled price snapshot. Live routing results can change. The sample map link expires after one hour, so submit the request below to open a fresh map.

## Quick start

Install Docker with Compose v2. On Linux, macOS or Windows Git Bash, run

```sh
git clone https://github.com/ashishishu286/Fuel-route-optimizer.git
cd Fuel-route-optimizer
cp .env.example .env
docker compose up --build
```

In Windows PowerShell, use `Copy-Item .env.example .env` for the copy step. If you already have the source, start in the folder containing `compose.yaml`. Keep an existing `.env` if you have one.

On first start, the web container waits for PostgreSQL and Redis, applies the Alembic schema and imports **6,626 US stations**. Later starts keep existing prices and refresh coordinates. When [health](http://127.0.0.1:8000/api/health/) returns `{"status":"ok","postgresql":"ok","redis":"ok"}`, open the [trip planner](http://127.0.0.1:8000/) or [Swagger UI](http://127.0.0.1:8000/api/docs/).

<details>
<summary>Run without Docker on Windows, macOS or Linux</summary>

Use Python 3.12, PostgreSQL 16 and Redis 7. Run commands from the repository root. Use a fresh local database and a dedicated Redis database index.

**Windows PowerShell**

Start PostgreSQL from Services. Run Redis in WSL, for example with `sudo apt install redis-server` and `sudo service redis-server start` in Ubuntu. Verify the connection with `Test-NetConnection 127.0.0.1 -Port 6379` in PowerShell. Gunicorn requires Unix. Use Uvicorn on native Windows.

```powershell
Copy-Item .env.example .env
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
psql -h 127.0.0.1 -U postgres -d postgres
```

If PowerShell blocks activation, use `.venv\Scripts\activate.bat` in Command Prompt. PostgreSQL's SQL Shell also works for the database steps.

**macOS with Homebrew**

```sh
brew install python@3.12 postgresql@16 redis
brew services start postgresql@16
brew services start redis
export PATH="$(brew --prefix postgresql@16)/bin:$PATH"
cp .env.example .env
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
psql -d postgres
```

**Linux**

Install Python 3.12 with venv support, PostgreSQL and Redis through your distribution. These service names apply to Ubuntu. On Fedora, start the corresponding PostgreSQL and Redis or Valkey services.

```sh
sudo systemctl start postgresql redis-server
cp .env.example .env
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
sudo -u postgres psql
```

**Finish on any platform**

At the PostgreSQL admin prompt, create a development role and database once. The test suite needs `CREATEDB` for a disposable database.

```sql
CREATE ROLE fuel LOGIN CREATEDB;
\password fuel
CREATE DATABASE fuel OWNER fuel;
\q
```

Set `POSTGRES_PASSWORD` in `.env` to match the password you entered. Adjust the connection settings if your services use different hosts or ports. Then run

```sh
alembic upgrade head
python -m scripts.load_fuel_data --bootstrap
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

</details>

## API

Try the example in [Swagger UI](http://127.0.0.1:8000/api/docs/) or run this request in a second terminal.

```sh
curl -sS http://127.0.0.1:8000/api/route/ \
  -H 'Content-Type: application/json' \
  -d '{"start":"Chicago, IL","finish":"Los Angeles, CA","optimization":"balanced","max_extra_cost":3}'
```

Open the returned `map_url` to switch plans. The `comparison` object shows both totals. Repeating the request within the cache window returns `metadata.cache_hit: true` and `metadata.external_calls: 0`.

**Offline check.** Set both locations to `Chicago, IL`. Expect HTTP 200, zero miles, no purchases and a GeoJSON Point. This skips the routing service. Background map tiles still need internet access.

| Field | Default | Accepted input |
| --- | --- | --- |
| `start`, `finish` | Required | `City, ST` or `latitude,longitude` within the 50 US states or DC, up to 120 characters each |
| `optimization` | `cheapest` | `cheapest` or `balanced` |
| `range_miles` | 500 | Integer from 50 to 1,500 |
| `mpg` | 10 | 1 to 100, up to two decimal places |
| `max_extra_cost` | 3 | 0 to 1,000 USD, up to two decimal places |

Unknown fields return HTTP 400. Use the trailing slash on API URLs. Input coordinates use latitude first, while GeoJSON uses longitude first.

| Endpoint | Expected response |
| --- | --- |
| `GET /` | 200 · Trip planner |
| `POST /api/route/` | 200 · Purchase plan, comparison, route geometry and map link |
| `OPTIONS /api/route/` | 200 · Accepted request and response formats |
| `GET /api/route/{plan_id}/map/` | 200 · Cached itinerary. Use `?optimization=balanced` for the alternative. Expired links return 404. |
| `GET /api/docs/` | 200 · Interactive Swagger UI |
| `GET /api/schema/` | 200 · OpenAPI 3.1 schema generated from Pydantic models |
| `GET /api/health/` | 200 · Stations loaded and Redis available. Otherwise 503. |

## How it works

Pydantic validates the request. Shapely checks coordinate inputs against state boundaries. SQLAlchemy reads station prices from PostgreSQL, and Leaflet displays the selected itinerary.

```mermaid
flowchart TD
    A["FastAPI · validate trip and resolve locations"] --> B{"Both plans in Redis?"}
    B -->|Yes| H["Return selected plan and map URL"]
    B -->|No| C{"Road in Redis?"}
    C -->|No| D["OSRM · fetch and cache road"]
    C -->|Yes| E["NumPy · match stations to road segments"]
    D --> E
    P[("PostgreSQL · station prices")] --> E
    E --> F["Compute cheapest and balanced plans"]
    F --> G["Cache both plans for one hour"]
    G --> H
```

For a trip between distinct points, the [planner](app/services/planning.py) uses a local lookup of **38,722 locality keys** and makes at most one OSRM request. PostgreSQL selects stations in a bounding box. [NumPy projects each candidate](app/services/geometry.py) onto nearby road segments to find its mile marker and distance from the route.

- **[Cheapest](app/services/optimizer.py)** uses a greedy rule. Buy just enough to reach the first cheaper station in range. If none is cheaper, fill the tank and head to the lowest-priced reachable station. Treating the destination as free prevents overbuying on the final leg.
- **[Balanced](app/services/balanced.py)** uses dynamic programming to search by purchase count. It checks both the unrounded cost and the sum of rounded receipts against the extra budget. If it finds no qualifying improvement, it keeps the cheapest plan.

Fuel stays in miles of range between stops. Each purchase is rounded to cents with Decimal half-up rounding. The trip total is the sum of those receipts.

**[Caching and concurrency](app/services/trip_cache.py)** · Redis stores roads for 24 hours and both plans together for one hour. Changing MPG reuses the road. Switching modes reuses the entire calculation. A per-road lock guards against duplicate routing calls on simultaneous misses. A shared slot spaces new OSRM requests one second apart.

## Tests

The suite covers **117 pytest cases**, including 202 HTTP requests replayed in 24 groups. Independent exhaustive solvers check the greedy algorithm on 5,000 trips and the balanced algorithm on 2,000 budgets.

```sh
docker compose exec web python -m pytest -q
docker compose exec web alembic check
```

Without Docker, run `python -m pytest -q` and `alembic check` in the activated environment. Pytest uses real PostgreSQL and Redis with fixed OSRM responses. The [Postman collection](postman/Fuel-Route.postman_collection.json) exercises live routing separately. See [verification and reproduction steps](VERIFICATION.md) and the [CI workflow](.github/workflows/test.yml).

## Data and limitations

The planner prices a **fixed road** using a fuel-price snapshot. Station coordinates represent city centers. The model starts with an empty tank, accepts stations within 10 miles of the road and excludes detours, reserves and stop time. If no station qualifies at the origin, the first receipt flags an estimate based on nearby, state or national prices, in that order.

Routing uses OSRM. Map data and tiles are © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Locality data comes from GeoNames and the US Census Bureau. See [data sources, processing and licenses](data/README.md).

<details>
<summary>Import a new price snapshot</summary>

Use the column headings in `data/fuel-prices-for-be-assessment.csv`. Back up the current source first. A normal import replaces the station table with matched US rows and keeps the lowest price per OPIS ID.

```sh
docker compose cp prices.csv web:/tmp/prices.csv
docker compose exec web python -m scripts.load_fuel_data --file /tmp/prices.csv
```

For a native install, run `python -m scripts.load_fuel_data --file prices.csv`. Use `--if-empty` to skip populated tables or `--bootstrap` to load once and refresh coordinates on later starts.

A successful replacement rotates the price version after commit. New requests recalculate purchases while existing map links keep their saved prices until expiry. If Redis fails after the SQL commit, restore Redis and repeat the intended import to refresh the version.

</details>

<details>
<summary>Troubleshooting and HTTP errors</summary>

Check `docker compose ps` and `docker compose logs --tail=80 web`. Stop the stack with `docker compose down` to retain the PostgreSQL volume.

| Symptom | Action |
| --- | --- |
| Port 8000 occupied | Stop the conflicting service or change the host port and Postman base URL. |
| Database login fails | Check `.env` and shell overrides. Changing the file does not reset credentials in an existing volume. |
| Station table already exists | Check `POSTGRES_DB`. Use a dedicated empty database for a fresh install. |
| Test database creation denied | Grant `CREATEDB` to the development test login or run tests in Compose. |
| 400 | Check required fields, spelling, coordinates, numeric limits and the allowed host. |
| 404 | Submit the trip again for an expired map. Only `format=json` is supported for the route. |
| 405, 406 or 415 | Use POST, accept JSON and set `Content-Type: application/json`. |
| 422 · `fuel_gap` | Inspect `from_mile` and `to_mile`. Check vehicle range and station coverage. |
| 422 · `no_route` | Check that both endpoints can reach connected roads. |
| 429 | Wait for `Retry-After`. The default client quota is 60 requests per minute. |
| 503 | Check health. Run the bootstrap command if the station table is empty. If health is ready, check OSRM and the response code. |
| Blank map background | Check browser access to the tile provider. |

</details>

<details>
<summary>Deployment checklist</summary>

- [ ] Review `ALLOWED_HOSTS`, `POSTGRES_*`, `REDIS_URL`, `API_THROTTLE_RATE`, `OSRM_BASE_URL` and `OSRM_USER_AGENT`. Compose uses internal service names for the database and Redis.
- [ ] Replace example credentials. Store secrets outside Git and separate runtime, schema and test permissions.
- [ ] Keep Redis and PostgreSQL private. Protect traffic, restrict access and test backups.
- [ ] Serve HTTPS through a trusted gateway. Verify that generated map links use the public HTTPS origin.
- [ ] Add authentication and access controls for the planner, maps and documentation. Anyone with a valid link can view a cached trip in the demo.
- [ ] Configure trusted proxy addresses. Forwarded IPs are ignored by default, so clients behind a proxy can share a quota. Enforce strict limits at the gateway if necessary.
- [ ] Use a dedicated OSRM instance and an appropriate tile provider. Review data permissions and upstream usage limits.
- [ ] Apply schema revisions before starting workers. Check health, monitoring, import recovery and the Postman collection in staging.

</details>
