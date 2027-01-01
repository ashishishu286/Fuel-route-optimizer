# Fuel Route Optimizer

Plan fuel purchases along one US driving route. The planner shows where to buy, how many gallons to buy, the price used, and how much fuel remains after each leg. Switch between the cheapest plan and a plan with fewer purchases on the same map.

[How it works and interview guide](EXPLAIN.md) · [Test results and API differences](VERIFICATION.md) · [Data sources](data/README.md)

## Run with Docker Compose

Install Docker Desktop with Linux containers on Windows or macOS, or Docker Engine with Compose v2 on Linux. Start Docker. Extract the ZIP and open a terminal in the directory containing `compose.yaml`. Start with a fresh PostgreSQL volume and Redis database. Keep these separate from any other app using the same machine.

On Linux, macOS or Windows Git Bash, run

```sh
cp .env.example .env
docker compose up --build
```

On Windows PowerShell, run

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Compose waits for PostgreSQL 16 and Redis 7. The web entry point applies the Alembic schema, imports the included CSV and starts two Gunicorn ASGI workers. Expect this line on first load.

```text
Loaded 6626 stations. Non-US rows: 620. Duplicate US rows: 905. Unmatched stations: 0.
```

Open [the planner](http://127.0.0.1:8000/) once [health](http://127.0.0.1:8000/api/health/) returns `ok`. Port 8000 is bound to the local computer. Compose keeps the database in a named volume and uses an ephemeral Redis instance. Subsequent starts refresh coordinates while retaining imported prices. In a second terminal you can run

```sh
docker compose ps
docker compose logs --tail=80 web
docker compose exec web python -m pytest -q
docker compose down
```

The last command stops the stack and keeps the database. The example password is for a private local demo. Keep your real `.env` out of Git.

## Run without Docker

Use 64-bit Python 3.12, PostgreSQL 16 and Redis 7. Start PostgreSQL and Redis on the same computer. Use a dedicated empty database and a dedicated empty Redis database index. The Python commands go in the extracted project directory.

### Windows

Install Python with the `py` launcher and PostgreSQL with its command line tools. Start PostgreSQL from Services. Run Redis in WSL, for example with `sudo apt install redis-server` and `sudo service redis-server start` in Ubuntu. Verify `redis-cli ping` returns `PONG` and that `Test-NetConnection 127.0.0.1 -Port 6379` succeeds in PowerShell. You can also run the whole project inside WSL using the Linux instructions.

```powershell
Copy-Item .env.example .env
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
psql -h 127.0.0.1 -U postgres -d postgres
```

If PowerShell blocks activation, use Command Prompt with `.venv\Scripts\activate.bat` or call `.\.venv\Scripts\python.exe` and `.\.venv\Scripts\alembic.exe` directly. PostgreSQL's SQL Shell can replace the `psql` command. Gunicorn cannot run natively on Windows. The requirements skip it there and the local command below uses Uvicorn.

### macOS

One option is Homebrew. If you already have these services, use your existing installation.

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

### Linux

Install Python 3.12 with venv support, PostgreSQL server and client, and Redis through your distribution. On Fedora, initialize a **new** PostgreSQL cluster if necessary with `sudo postgresql-setup --initdb`. Redis-compatible installations may use the `valkey` service. On Ubuntu with PostgreSQL and Redis installed, the commands are

```sh
sudo systemctl start postgresql redis-server
cp .env.example .env
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
sudo -u postgres psql
```

### Database and server on all three platforms

At the PostgreSQL admin prompt, create the local role and database once. Skip the creation statements if you already provisioned them. The local test suite uses `CREATEDB` to create and remove a temporary test database.

```sql
CREATE ROLE fuel LOGIN CREATEDB;
\password fuel
CREATE DATABASE fuel OWNER fuel;
\q
```

Enter a local password at the prompt. Set `POSTGRES_PASSWORD` in `.env` to match. Adjust the user, database, host, port and Redis URL if needed. Verify your services with `psql -h 127.0.0.1 -U fuel -d fuel -c "SELECT 1"` and `redis-cli ping` where Redis runs. In the activated Python environment run

```sh
alembic upgrade head
python -m scripts.load_fuel_data --bootstrap
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Keep this terminal open. Use another terminal with the virtual environment active for tests and imports.

## Try every endpoint

| Method and URL | Expected result |
| --- | --- |
| `GET /` | 200 and the trip planner form |
| `POST /api/route/` | 200 and the selected plan, both totals, metadata, GeoJSON and a map URL |
| `OPTIONS /api/route/` | 200 and JSON describing the accepted format |
| `GET /api/route/{plan_id}/map/` | 200 and a Leaflet itinerary. Use the returned `map_url`. Add `?optimization=balanced` for the alternative. A missing or expired ID returns 404. |
| `GET /api/docs/` | 200 and Swagger UI using the bundled assets |
| `GET /api/schema/` | 200 and generated OpenAPI 3.1.0 JSON |
| `GET /api/health/` | 200 when the station table has rows and Redis is reachable. Otherwise 503. |

Use the trailing slash. The recognized slashless API URLs redirect with 301, which can change a POST to GET in some clients. The planner and docs also accept HEAD and OPTIONS. CSS and scripts use `/home.css`, `/leaflet/` and `/swagger/`.

Open [Swagger UI](http://127.0.0.1:8000/api/docs/) and select **POST /api/route/ → Try it out**. For a deterministic example with no external route call, use

```json
{"start":"Chicago, IL","finish":"Chicago, IL"}
```

Expect status 200, `distance_miles`, `total_cost` and `total_stops` all zero, `stops: []`, a Point and `metadata.external_calls: 0`. The linked HTML works without OSRM. Background map tiles require internet access.

For a road trip in a POSIX shell, run

```sh
base=http://127.0.0.1:8000
curl -sS "$base/api/health/"
curl -sS -X OPTIONS "$base/api/route/"
curl -sS "$base/api/route/" -H 'Content-Type: application/json' \
  -d '{"start":"Chicago, IL","finish":"Milwaukee, WI","optimization":"balanced"}'
```

In Windows PowerShell, run

```powershell
$base = "http://127.0.0.1:8000"
Invoke-RestMethod "$base/api/health/"
$body = @{start="Chicago, IL"; finish="Milwaukee, WI"; optimization="balanced"} | ConvertTo-Json
$plan = Invoke-RestMethod "$base/api/route/" -Method Post -ContentType "application/json" -Body $body
$plan.comparison
Start-Process $plan.map_url
```

Expected healthy JSON is `{"status":"ok","postgresql":"ok","redis":"ok"}`. A new road typically reports one external call. Repeat the same payload or switch modes for a plan cache hit and zero calls. Change MPG for a new plan that reuses the road. Actual distances and prices depend on the route and station snapshot.

### Request fields

| Field | Default | Accepted value |
| --- | --- | --- |
| `start`, `finish` | Required | Up to 120 characters after trimming. Use `Chicago, IL` or `41.85003,-87.65005` within a US state or DC. |
| `optimization` | `cheapest` | `cheapest` or `balanced`, case sensitive |
| `range_miles` | 500 | Whole number from 50 through 1,500 |
| `mpg` | 10.00 | 1 through 100, at most two decimal places |
| `max_extra_cost` | 3.00 | 0 through 1,000 USD, at most two decimal places |

Unknown fields return 400. Input coordinates use latitude first. GeoJSON uses longitude first. Every positive purchase counts as a stop, including the origin. The vehicle starts empty. See [EXPLAIN.md](EXPLAIN.md) for the calculation and rounding rules.

## Tests and Postman

```sh
# Local
python -m pytest -q
python -m pytest -q tests/test_golden.py
alembic check

# Running Compose project
docker compose exec web python -m pytest -q
docker compose exec web alembic check
```

Expect 117 passing tests, including 84 core cases. The replay runs 202 requests in 24 ordered groups. Pytest uses real PostgreSQL and Redis with a unique test database and cache prefixes. It blocks live routing calls. Use development services for tests. The database login needs access to `postgres` and permission to create a database.

Import [the collection](postman/Fuel-Route.postman_collection.json) into Postman. Start with a ready local app, set `base_url` to `http://127.0.0.1:8000`, run all requests in order and set the delay to 1,200 ms. Request 03 opens the map saved by the previous request. With Node.js installed you can instead run

```sh
npx --yes newman@6.2.3 run postman/Fuel-Route.postman_collection.json --delay-request 1200 --timeout-request 36000
```

This run needs OSRM connectivity. Expect 11 requests and 35 assertions. [Verification details](VERIFICATION.md) include the real run output and every changed fixture expectation. CI runs the Compose stack and offline tests without depending on the public demo.

## Replace the price snapshot

Use the same CSV headings as `data/fuel-prices-for-be-assessment.csv`. A normal import replaces **all** station rows with the matched US entries. Keep a backup of your current source file.

```sh
python -m scripts.load_fuel_data --file prices.csv
python -m scripts.load_fuel_data --if-empty
python -m scripts.load_fuel_data --bootstrap
```

In Docker, copy the input to the running web container first.

```sh
docker compose cp prices.csv web:/tmp/prices.csv
docker compose exec web python -m scripts.load_fuel_data --file /tmp/prices.csv
```

`--if-empty` skips populated tables. `--bootstrap` loads an empty table or refreshes existing coordinates without replacing prices. A committed replacement or changed coordinates rotate the plan version. Existing maps keep their snapshot until expiry. Cached road geometry can be reused. Data sources, credits and the optional lookup rebuild are in [data/README.md](data/README.md).

## Common problems

| Symptom | What to do |
| --- | --- |
| Port 8000 in use | Stop the other local service or change the host port in Compose and in Postman. |
| Password failure or missing variables | Copy the example file. Check shell overrides and existing database credentials. Changing `.env` does not reset a password in an existing volume. |
| `planner_station` already exists | Check that POSTGRES_DB points to the intended database. For a first install, use an empty database and keep any existing data intact. |
| Test DB creation denied | Grant `CREATEDB` to the development test login or run the suite inside Compose. |
| 400 | Check missing fields, spelling, coordinates, decimal places and field names. Use a listed host. |
| 404 | Resubmit an expired map or fix the URL. Only `format=json` is supported on the route. |
| 405, 406 or 415 | Use POST, accept JSON, and send `Content-Type: application/json`. |
| 422 with `fuel_gap` | Inspect `from_mile` and `to_mile`. Try a feasible range or a route with more station coverage. |
| 422 with `no_route` | Check whether OSRM can snap both locations to connected roads. |
| 429 | Wait for the `Retry-After` interval. Delay consecutive new roads by at least one second. |
| 503 | Inspect health, Redis and PostgreSQL. If they are ready, check OSRM connectivity and the error code. |
| Health shows `empty` | Run the bootstrap command. A healthy database connection alone is insufficient. |
| Map opens without tiles | Check browser connectivity to the tile provider. A cached plan still contains its itinerary. |

## Before deploying

- [ ] Review `ALLOWED_HOSTS`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, `REDIS_URL`, `API_THROTTLE_RATE`, `OSRM_BASE_URL` and `OSRM_USER_AGENT`. Compose overrides service hostnames and Redis URL for its private network.
- [ ] Replace example credentials, keep secrets outside the repository, and separate runtime, schema administration and test permissions.
- [ ] Keep PostgreSQL and Redis private. Restrict access, protect traffic and test restores. Use a fresh Redis database for this JSON cache.
- [ ] Terminate HTTPS at a trusted gateway. Configure and test forwarded host and scheme handling so generated map URLs use the public HTTPS origin.
- [ ] Add authentication and authorization before exposing the planner, maps or docs. The demo has no login. A plan ID alone is not access control.
- [ ] Configure trusted proxy addresses explicitly. The default ignores forwarded IPs, so users behind one proxy share a quota. Strip untrusted forwarding headers, test the real client address, set the quota and enforce strict limits at the gateway if required.
- [ ] Use a dedicated OSRM server and an appropriate tile service. The public demo has limited capacity. Review the shared routing slot, timeouts, usage policies and data permissions.
- [ ] Apply Alembic revisions once before new workers start. Check health, cache invalidation, import recovery, logs and the Postman collection against staging.
