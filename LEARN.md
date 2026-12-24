# Learn Fuel Route in three days

Start with one question. **What happens between clicking Send and seeing the price?** Read the files in the order below. Each day ends with something you can prove in a terminal. The full [file index](#file-index) is at the end.

Start the app using the [README](README.md#run-locally). Open a second terminal inside the project and import the [Postman collection](postman/Fuel-Route.postman_collection.json). The examples use Fedora with `sudo`. Omit it if your Docker setup allows that.

## Day 1 · Django, DRF and PostgreSQL

**Goal** — Follow one POST from raw input to the candidate SQL query.

```mermaid
sequenceDiagram
    participant C as Postman
    participant D as Django
    participant R as Redis
    participant O as OSRM
    participant P as PostgreSQL
    C->>D: POST /api/route/
    D->>R: Check client quota
    D->>D: Validate and resolve places
    D->>R: Look up price version and plan
    alt Plan found
        R-->>D: Both plans and common fields
    else Driving trip without a plan
        D->>R: Look up road geometry
        opt Road missing and routing slot available
            D->>O: Fetch one driving route
            O-->>D: Points, distance and time
            D->>R: Save road for 24 hours
        end
        D->>P: Query stations in the padded box
        P-->>D: Candidate rows
        D->>D: Project stations and compute both plans
        D->>R: Save plans for one hour
    end
    D-->>C: Selected plan, comparison and map URL
```

The diagram covers a successful driving request. Equal endpoints skip the road and station lookups. A missing origin price adds one SQL aggregate.

### Trace request 01

1. [config/urls.py](config/urls.py) maps `/api/route/` to [views.route](planner/views.py). Django chooses the function. Django REST Framework (DRF) checks the HTTP method and client quota, then parses JSON when the view reads `request.data`.
2. [RouteSerializer](planner/serializers.py) applies defaults and validates ranges. Its `validate` method uses [places.resolve](planner/services/places.py) to turn each string into a `Place`. Unknown options and invalid places return 400 before any OSRM call.
3. In `plan_trip(**serializer.validated_data)`, Python unpacks dictionary keys into named arguments. Open [planning.py](planner/services/planning.py). Follow only the path where `saved` is missing. One road goes into `make_plans`.
4. [stations.candidates](planner/services/stations.py) uses Django's ORM. A QuerySet describes a SQL query. The loop evaluates it once. A dictionary keeps one station per coordinate and later another dictionary indexes the retained stations by ID. [receipts.describe](planner/services/receipts.py) reuses those rows without a database call per stop.
5. Return to `route_response` in the view. The service returned a `TripResult` with four named fields. The view builds a URL for this host and adds timing for this request. DRF renders JSON.

**Try it.** Inspect the values that enter the service. This reads the offline lookup and sends no HTTP request.

```bash
sudo docker compose exec web python manage.py shell -c '
from planner.serializers import RouteSerializer
s = RouteSerializer(data={"start": " chicago, il ", "finish": "Los Angeles, CA"})
s.is_valid(raise_exception=True)
print(s.validated_data)
'
```

Find the normalized city, 500-mile default, 10 mpg and $3 allowance. Chicago is stored as latitude 41.85003 and longitude −87.65005. The `coords` property reverses them for OSRM and GeoJSON.

**Then try request 05.** Which layer suggests Chicago? Which layers never run? Check the SQL explanation under [PostgreSQL](#postgresql) and the rollback test in [test_walkthrough.py](tests/test_walkthrough.py). You should be able to explain why deleting the old rows inside an atomic transaction is safe if the replacement insert fails.

## Day 2 · Redis, concurrency and Docker

**Goal** — Predict each call count before pressing Send. Begin with a fresh local stack or choose a route whose road is uncached. The table assumes successful driving requests, no missing origin price and no expiration during the exercise.

| Action | Plan hit | OSRM calls | Station SQL queries |
| --- | --- | ---: | ---: |
| 01. New road and plan | No | 1 | 1 |
| 02. Identical POST | Yes | 0 | 0 |
| 04. Switch to Balanced | Yes | 0 | 0 |
| 10. Change vehicle and budget | No | 0 | 1 |
| Open the cached map | Reads the saved plan | 0 | 0 |

[planning.plan_trip](planner/services/planning.py) computes two identifiers. Trace exactly which inputs go into each. Both modes use the same plan ID. Changing mpg changes the plan ID and leaves the road ID alone. A cache miss for a plan can therefore still make zero external calls.

Read [trip_cache.load_route](planner/services/trip_cache.py) next. Imagine workers A and B both miss the same key. If B tries to claim the pending key while A holds it, B gets 429. If A finishes and releases the key before B claims it, B's **second read** finds the saved road. The `finally` block releases the pending key even on a timeout. The separate global slot lasts one second.

```bash
sudo docker compose ps
sudo docker compose logs --tail=20 web
sudo docker compose exec redis redis-cli PING
sudo docker compose exec web pytest -v tests/test_walkthrough.py -k 'worker or lock'
```

Look for `PONG` and the two passing tests. Match the log fields to Postman's `metadata`. Review [Redis](#redis) and [Docker](#docker) below. Explain why `localhost` inside the web container and `localhost` in your browser mean different machines from the application's perspective.

## Day 3 · Geometry, the two algorithms and interview practice

**Goal** — Explain one station's mile marker, one greedy decision and one DP transition with numbers.

1. Start at [geometry.project](planner/services/geometry.py). Work through [the projection example](#how-geometry-becomes-a-list-of-prices). Find where repeated route points are handled and why the simplified map line never drives the station search.
2. In [optimizer.py](planner/services/optimizer.py), compare `choose_next_stop` with `optimize`. One chooses a target. The other accounts for the fuel already in the tank. Predict the purchase at mile 500 in the [worked example](#worked-fuel-example).
3. In [balanced.py](planner/services/balanced.py), read `balance`, `advance_layer` and `useful_arrivals` in that order. Use [the cost table](#how-balanced-works) below to explain exactly what `bisect_left` selects.
4. Run the seven short examples and then the complete suite. Rehearse the [15 questions](#15-likely-interview-questions) and the [five-minute demo](LOOM.md). Practice once with the code open and once with it closed.

```bash
sudo docker compose exec web pytest -v tests/test_walkthrough.py
sudo docker compose exec web pytest -q
```

## PostgreSQL, Redis and Docker in this project

### PostgreSQL

Read [models.py](planner/models.py) and [load_fuel_data.py](planner/management/commands/load_fuel_data.py) together. A row holds one station. The primary key is its existing OPIS ID, so a second row cannot use the same ID. A decimal column stores the exact source price. Latitude and longitude use floating point because city geometry is approximate.

A migration creates the table. `read_prices` picks one row per ID and `match_stations` resolves its city before any replacement starts. A transaction makes the delete and bulk insert one replacement. If the insert fails, PostgreSQL rolls the transaction back. The Redis version changes only after the SQL transaction commits. The two systems are separate. If Redis fails at that point, fix it and rerun the import to refresh the version.

A composite B-tree index orders longitude first and latitude second. The real SQL condition restricts both to intervals. The database planner can use the index to find a small area or scan the table for a wide area. There is no query per station. To inspect a plan, open `sudo docker compose exec db psql -U fuel -d fuel` with the example credentials, then run the following.

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM planner_station
WHERE longitude BETWEEN -88.2 AND -87.3
  AND latitude BETWEEN 41.6 AND 43.25;
```

Look for `station_bbox_idx` and the actual row count. Use `\q` to exit.

### Redis

Redis is a shared in-memory store. A key identifies a value. A time to live (TTL) deletes a key automatically after a duration. Both Gunicorn workers can read the same value. Django's built-in cache backend handles the connection.

| Key concept | Lifetime | Reason |
| --- | --- | --- |
| Route | 24 hours | Geometry is independent of price changes |
| Finished plan | 1 hour | Reuse both plans and the common map geometry |
| Price version | Until replacement or cache loss | A successful import makes old plan keys unreachable from new POSTs |
| Pending route | Released on completion, 50-second expiry | Prevent concurrent duplicate work and recover if a worker dies |
| OSRM slot | 1 second | Limit outbound demo traffic across workers |

A cache hit can skip both routing and SQL. After the plan expires, an existing route can still avoid the external call. Redis stores temporary copies. PostgreSQL remains the station data source.

### Docker

An image is a packaged filesystem and startup instructions. A container is a running instance. The Dockerfile installs Python dependencies and runs the web process under an unprivileged user.

Compose connects `web`, `db` and `redis` on a private network. Inside `web`, localhost refers to the web container itself. Compose overrides the local development settings to use the other services' DNS names. The web service waits for their health checks, starts `entrypoint.sh` and hands control to Gunicorn. The port mapping lets your browser reach the API. The named volume keeps database files across ordinary restarts. Redis persistence is disabled so a restart produces a cold cache.

Trace startup in [compose.yaml](compose.yaml), [Dockerfile](Dockerfile) and [entrypoint.sh](entrypoint.sh). Compose waits for PostgreSQL and Redis health checks. The shell runs migrations, then `load_fuel_data --bootstrap`. Its final `exec` replaces the shell with Gunicorn so the server receives container stop signals directly.

Gunicorn runs two Python workers. Preloading the application builds the city dictionary and resolves Django's URLs once before the workers fork. Keeping that read-only work out of the first request reduces startup latency.

### Why are there two request limits?

The DRF throttle in `views.py` counts requests from one direct client IP in Redis, even if the plan is cached. Its default is 60 per minute. This check happens before the view runs. A Redis failure here returns 503. The global routing guard in `trip_cache.py` controls outgoing OSRM calls across all clients and workers. It applies only when we need a new road. You can exhaust the first limit while making zero OSRM requests.

## The Fairfield bug

A city name can occur more than once in one state. The old lookup used the largest population and picked a place close to Chicago for Fairfield, IL. The highway addresses in the CSV pointed to a different city. The corrected point is near 38.379 north, 88.360 west. The recorded road route from there to Chicago is about 269 miles.

The offline builder now cross-checks a populated center against the median of the local postal coordinates. If they strongly disagree, it looks for a nearby Census place and same-name populated entry. A final check verifies every retained point against its state polygon. An automated test covers all retained city centers, and another checks 22 specific localities. Even a correct town match cannot give us the exact gas pump. The original assignment CSV has no pump coordinates.

## How geometry becomes a list of prices

OSRM gives us the distance and a long ordered list of points. Suppose the road goes from A to B to C. If the first segment is 40 miles and the second is 60 miles, their cumulative positions are 0, 40 and 100. A pump halfway along B–C belongs at mile 70.

Checking only A, B and C would miss a pump near the middle of a long road segment. The code finds the closest point **on each candidate segment**. Imagine dropping a perpendicular from the station to a line. If the perpendicular falls outside the segment, use the nearer endpoint. In the code the fraction `t` is clamped to the interval from 0 to 1.

- **Bounding box.** PostgreSQL first discards stations outside the route's latitude and longitude limits plus a ten-mile margin. A degree of longitude covers less distance farther north, which is why longitude padding depends on latitude.
- **Projection.** For each block of up to 256 segments, discard cities outside its padded box. Rescale east–west differences using the cosine of latitude, then compute all the local projection fractions with NumPy arrays.
- **Haversine.** Use a spherical Earth approximation to measure segment lengths and distances to the projected points. Keep the closest projection for each city. Discard stations farther than ten miles.
- **Mileage.** Scale cumulative distances to match the OSRM total. A segment fraction converts into a mile marker by adding that fraction of the segment's length to its starting mileage. The station's actual exit may differ from this estimate.

Shapely checks raw coordinate inputs and reduces the number of display points. The ten-mile search runs before the display line is simplified.

## Worked fuel example

The trip is 800 miles. Stops at miles 0, 200 and 500 charge $3, $2 and $4 per gallon. The tank holds 50 gallons. Each gallon pays for ten miles.

| At mile | Arrival fuel | Decision | Buy | Cost | Fuel on departure |
| --- | ---: | --- | ---: | ---: | ---: |
| 0 | 0 gal | A cheaper pump is 200 miles away | 20 gal | $60 | 20 gal |
| 200 | 0 gal | The destination is 600 miles away. No cheaper pump is reachable. Fill up | 50 gal | $100 | 50 gal |
| 500 | 20 gal | The remaining 300 miles need 30 gallons. Subtract the 20 left | 10 gal | $40 | 30 gal |
| 800 | 0 gal | Arrive | 0 gal | $0 | 0 gal |

**Total spent is $200 for 80 gallons.** The most common mistake is buying 30 gallons at mile 500. That ignores the 20 carried forward and leaves extra fuel at the finish.

The code tracks fuel as miles of range and converts to gallons only when it records a purchase. The destination acts like a station with price zero. No positive-priced station beyond the destination can influence a choice.

## Why the greedy choice works

Assume a fixed line, unlimited supply at each offer, divisible gallons, constant consumption, no stop penalties or detours, and no required reserve. Compare unrounded costs.

**A cheaper pump is reachable.** Before the first cheaper pump, every other pump costs at least today's price. Move any purchases needed for that leg back to today without increasing cost. The leg fits in one tank. If you were about to buy extra fuel to carry past that cheaper pump, postpone that extra purchase until you get there. Keep fuel you already own. This establishes a cheapest plan consistent with the greedy choice.

**No cheaper pump is reachable.** Unless the destination is reachable, the next tankful will be consumed. Any shortfall in today's tank has to be covered before passing today's maximum reach at an equal or higher price. Move that spending back to today, respecting capacity. With a full tank, you can skip every pump up to the cheapest reachable one. From there you can replace any planned later purchase within the old reach at an equal or lower price. If an alternative would buy more than fits there, shift only what fits. The new full tank reaches farther, and subsequent choices can be reconsidered from that point.

Repeat the exchange after each choice. The algorithm advances in strictly increasing mileage. An empty reachable set means even a full tank cannot bridge the next gap. Rounding receipts to cents happens afterward and can change exact cent-level ties.

For `n` distinct offers the sort costs O(n log n). The simple look-ahead can cost O(n²) when prices keep rising and many offers are in range. Storage is O(n). The short candidate list makes this readable implementation practical here.

## How Balanced works

**Why keep two plans?** Imagine driving 110.5 miles at 10 mpg. Gas costs $3.01 at the start and $3.00 at mile 10.5. The cheapest plan buys 1.05 gallons now and 10 later. Rounded receipts total $33.16. Buying all 11.05 gallons at the start costs $33.26. With nine cents extra, keep both purchases. With ten cents extra, one purchase is enough. The test in `test_balanced.py` checks this boundary.

**What is the search allowed to change?** It can choose any eligible pump along the same route, even one the greedy plan passed. The default budget is the cheapest cost plus $3. The initial fill counts as a purchase. With no driving, both modes need zero.

**What does the code remember?** A layer groups paths with the same number of purchases. Each arrival is described by a location, fuel remaining in miles, money spent and purchase history. Reaching the same pump with the same fuel for a higher raw cost never improves the remaining trip. Keep the cheaper path.

1. Start at mile zero with no fuel and no cost. Try one purchase, then two, and so on, stopping before reaching the greedy plan's count.
2. For each possible next purchase within range, buy just enough to reach it if its price is lower. Otherwise fill here. If the tank already contains enough, the search can skip this purchase by considering a longer direct leg. The free finish is a possible next point.
3. Discard paths above the raw budget. When a layer reaches the finish, check that the sum of rounded receipts also fits. Return the first passing layer or fall back to the cheapest plan.

**Why the binary search?** For a departure with `D` miles of range after arriving with `F` miles, we pay `(D − F) × price / mpg`. To compare several arrivals at this pump, multiply spend by mpg. Now the quantity that varies is `spent × mpg − F × price`. The term `D × price` is common. Sort arrivals by fuel and keep only improving values of that varying term. A binary search finds the best eligible arrival with `F < D`, which ensures a positive purchase. This comparison does not round fuel to whole gallons.

**Try the binary search by hand.** At a pump charging $3, suppose you have three arrival states in one layer. The table uses scaled spend (dollars × mpg). These are the same numbers as `test_dp_retains_only_improving_adjusted_costs`.

| Fuel on arrival F, in miles | Scaled spend S | S − 3F | Keep? |
| ---: | ---: | ---: | --- |
| 0 | 100 | 100 | Yes, first option |
| 10 | 140 | 110 | No, arriving with 0 beats it for every eligible departure |
| 20 | 150 | 90 | Yes, new minimum |

The remaining levels are `[0, 20]`. For departure range 25, the search picks 20 and buys 5 miles of range. For departure range 20, an arrival with 20 would buy nothing. The strict inequality picks 0 for this **positive-purchase transition**. A direct edge from an earlier purchase covers skipping the pump.

**What are the limits?** With `n` distinct offers and `k` purchases in the greedy plan, a layer can have O(n²) arrival states. The sorting and searches take up to O(k n² log n) across layers, with extra work to copy purchase histories. A cheaper raw path can round to a slightly higher receipt total. Keeping only the raw winner can miss a shorter alternative right at the cent boundary. The final budget check still prevents overspending. The code has no minimum purchase size.

## Why trust the algorithm?

The independent test uses a smaller grid. One unit represents 50 miles, or five gallons. For every position and remaining tank level it records the lowest known cost. It tries **every** purchase amount that fits and discards states that run out of fuel. This solver has no rule about cheaper pumps.

The fixed random seed generates 5,000 reproducible trips, including ties and gaps. The test compares minimum costs or infeasibility. It separately simulates each greedy purchase to check arrival fuel, capacity and an empty tank at the finish. The grid comparison supports the exchange argument. A separate fractional case checks decimal arithmetic.

For Balanced, another independent solver tries all purchase quantities at each mile. It tracks fuel and purchase count, then compares the least feasible count and cost against the new search for 2,000 seeded trips. Its integer grid cannot prove results for every fractional input. The decimal example above tests the budget boundary separately.

## 15 likely interview questions

### 1. What exactly is optimal here?

Fuel expenditure along one given route, before per-receipt rounding, under our tank and pricing assumptions. The algorithm does not choose between road routes or minimize elapsed time. Adding detour and stop costs changes the objective.

### 2. Why use the first cheaper pump instead of the cheapest one in range?

A pump 100 miles ahead at $3 lets you stop paying today's $4 sooner, even if there is a $2 pump 300 miles ahead. Buying 30 gallons today costs $120. Buying 10 today and 20 at the first cheaper pump costs $100 to reach the same point.

### 3. Why fill up if every reachable station is more expensive?

Every gallon needed before the next full tank's limit is at least as cheap here. Fill now, use the cheapest reachable next pump and subtract the fuel left in the tank. If the destination is closer, the free destination rule buys only what is needed.

### 4. Why do some trips under 500 miles still have multiple stops?

Range sets an upper bound on the distance between purchases. Starting empty, a 200-mile journey with a very cheap pump halfway can cost less with two purchases. Cheapest gives no penalty for a stop. Balanced can avoid that purchase if the extra cost fits the user's budget.

### 5. What if there is no station at the origin or a 501-mile gap?

Only the initial purchase may use an estimate. The response identifies whether it used a 50-mile, state or nationwide average. An internal gap beyond 500 miles is infeasible. The API returns HTTP 422 with its endpoints. A gap of exactly 500 is allowed.

### 6. Why use a serializer instead of parsing JSON inside the view?

DRF handles missing fields, types, maximum length and error serialization consistently. Custom validation resolves both endpoints. The service compares coordinates so an alias and its equivalent can produce a zero-mile trip.

### 7. Why not geocode every address?

The file mostly contains highway exits. Repeated online geocoding would add cost, latency and bad matches. A versioned city lookup makes the demo reproducible. Its main weakness is that a city center can be miles from a particular station or on the wrong side of a river.

### 8. Why choose the lowest duplicate price?

The CSV has no reliable observation time for picking a latest price. The minimum is a reproducible, optimistic assumption for this assessment. In production I would store observations and timestamps, then apply a freshness policy.

### 9. How many SQL queries does one request make?

The usual new plan makes one query for candidate stations. A missing starting price adds one aggregate query that computes all three fallback averages. A finished-plan hit or cached map requires no station SQL. Tests assert query counts with Django's test helpers. Connection setup and health checks are separate.

### 10. Why index these columns?

Both appear in every bounding query. PostgreSQL can use the leading longitude range to narrow a scan and check latitude in the index. A coast-to-coast box can include much of the table, so the planner may prefer scanning it. Extra indexes on name, city or price would add write cost without serving this lookup.

### 11. How does the code avoid an enormous matrix of distances?

It filters once in SQL, collapses identical city positions, and processes the route in blocks of at most 256 segments. Each block only projects nearby candidates. In the worst case the arithmetic is proportional to the number of cities times the number of segments, but the full product is never held at once.

### 12. What prevents stale prices and duplicate OSRM calls?

A successful import changes the price version in the plan key. The reusable geometry key excludes prices. An atomic Redis add allows one worker to claim an in-progress route, while a separate one-second key protects the public demo. Losing Redis loses those temporary keys. The app returns 503 during a cache outage.

### 13. How do you know the planner is correct?

Explain the exchange argument and show the seeded dynamic programming test. It covers 5,000 small trips and checks cost, capacity, final fuel and infeasible gaps. A second test checks Balanced on 2,000 small trips. This tests the optimizer independently of city matching, which has its own uncertainty.

### 14. What was a concrete bug or performance issue?

The old population rule sent Fairfield, IL to the wrong part of the state. The fix used local postal and Census evidence and added regression tests for 22 localities plus Williams, AZ. You can demonstrate Fairfield with request 09 in Postman. The test checks that this is a long trip and avoids tying the test to an exact distance that might change with the road network.

### 15. What would you improve before production?

I would verify exact station coordinates and current prices first, then model real detours, vehicle restrictions, reserves and per-stop costs. I would use a routing service with agreed capacity, bound cache memory, protect the API, and measure latency and coverage before adding further infrastructure.

## File index

Paths are relative to the repository root. Empty `__init__.py` files mark importable Python packages, including the nested management command and migration directories.

| File | Responsibility |
| --- | --- |
| `manage.py` | Command-line entry to Django for migration, import and checks |
| `config/settings.py` | Reads environment variables, selects PostgreSQL, Redis, JSON rendering, template discovery and local asset serving |
| `config/urls.py` | Maps the form, API, map, health, schema and Swagger URLs |
| `config/wsgi.py` | Creates the callable that Gunicorn runs. Resolves the URL and loads the city dictionary before Gunicorn forks its workers |
| `planner/models.py` | Defines a station, positive price constraint, OPIS primary key and bounding-box index |
| `planner/migrations/0001_initial.py` | Versioned instructions Django uses to create the schema in an empty database |
| `planner/management/commands/load_fuel_data.py` | Imports a price snapshot, or refreshes coordinates on an existing installation. Changes the price version after commit |
| `planner/serializers.py` | Validates endpoints, vehicle settings, budget and mode and rejects unknown fields |
| `planner/views.py` | Handles HTTP, maps exceptions to status codes, logs timing, serves health checks and builds map URLs |
| `planner/schema.py` and `planner/openapi.json` | Serve the Swagger contract. The static JSON contains the example and field definitions |
| `planner/services/places.py` | Normalizes city keys, suggests spelling corrections and tests coordinates against state outlines |
| `planner/services/routing.py` | Encapsulates the external URL, timeouts, response checks and unit conversion |
| `planner/services/stations.py` | SQL bounding box and price estimates. Converts matching rows to offers |
| `planner/services/geometry.py` | Pure NumPy calculations for distance, projection and route mileage |
| `planner/services/trip_cache.py` | Redis keys, lifetimes, price version, duplicate request protection and global routing slot |
| `planner/services/optimizer.py` | Pure Python fuel choices, tank accounting and gap detection |
| `planner/services/balanced.py` | Tries fewer purchases under a maximum premium, using dynamic programming |
| `planner/services/receipts.py` | Explains each purchase and tracks fuel before and after, cost and distance to the next purchase or finish |
| `planner/services/planning.py` | Coordinates a trip and assembles the shared priced plans |
| `planner/templates/planner/home.html`, `brand.html` and `public/home.css` | A simple trip form using the same JSON API as Postman |
| `planner/templates/planner/docs.html` and `public/swagger/` | The API explorer and its locally served JavaScript, CSS and licenses |
| `planner/templates/planner/map.html` | Server-rendered itinerary, totals and safely embedded route data |
| `planner/templates/planner/map.css` | Desktop and mobile layout, stop buttons and marker styles |
| `planner/templates/planner/map.js` | Leaflet route, numbered stop groups, popup and fit controls |
| `planner/templates/planner/error.html` | Explains expired links or an unavailable cache |
| `public/leaflet/` | Vendored Leaflet JS, CSS, images and upstream license. WhiteNoise serves these with Gunicorn |
| `data/fuel-prices-for-be-assessment.csv` | Supplied retail prices, one price observation per row |
| `data/cities.csv.gz` and `data/states.json.gz` | Compressed lookup and boundary, ready to load offline |
| `data/README.md` and `scripts/build_lookup.py` | Attribution, optional rebuild instructions and the one-time conversion code |
| `Dockerfile` and `entrypoint.sh` | Build the Python environment, then run migrations and initial import before starting the server |
| `compose.yaml` | Defines the three containers, health checks, private network and database volume |
| `.env.example` | Local environment variable template. Make a private copy named `.env` |
| `.gitignore` and `.dockerignore` | Keep secrets, local environments, Git internals where applicable and caches out of the wrong places |
| `requirements.txt` | Exact dependency versions used for the tested Python setup |
| `pytest.ini`, `ruff.toml` | Test discovery, Django settings and optional code checks |
| `tests/conftest.py` | Isolates Redis keys for integration tests |
| `tests/test_import.py` | Reload counts, minimum price, unmatched records and malformed imports |
| `tests/test_places.py` | Aliases, US boundaries, Fairfield, Williams and other named localities |
| `tests/test_stations.py` | Closest points inside segments, repeated coordinates, blocks and SQL counts |
| `tests/test_optimizer.py` | Worked example, edge cases and a separate dynamic programming solver |
| `tests/test_balanced.py` | Fewer-stop search compared to exhaustive purchases on 2,000 small trips and a fractional budget example |
| `tests/test_walkthrough.py` | Seven exercises for following the backend and decision rules |
| `tests/test_api.py` | Mocked routing calls, real cache and SQL, response contract, failures and escaping |
| `postman/Fuel-Route.postman_collection.json` | Eleven requests and automatic assertions for a running server |
| `.github/workflows/test.yml` | Builds and checks the Compose stack in GitHub Actions on pushes and pull requests |
| `docs/route.png` | Screenshot of a running map for the README |
| `README.md`, `VERIFICATION.md`, `LOOM.md` | Setup and API contract, actual evidence and recording outline |
