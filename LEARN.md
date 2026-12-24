# Learn Fuel Route in three days

A driver gives us two places. We choose how much gas to buy along **one road route**. Once each station has a mile marker and a price, the fuel calculation needs no geography, database or web server.

## A realistic study plan

| Day | What to do | Check yourself |
| --- | --- | --- |
| 1 | Run the app, send requests 01 and 02 in Postman, open the map, then trace `urls.py`, `views.py` and `planning.py`. | Can you explain why the second POST and map GET need zero routing calls? |
| 2 | Draw the worked example below. Run `pytest -q tests/test_optimizer.py` inside the web container. Read the projection and importer tests. | Predict the amount bought at mile 500 before looking at the answer. |
| 3 | Explain one database query, both Redis keys and the three containers. Rehearse [the Loom outline](LOOM.md) twice. | Answer the 15 questions at the end without opening the code. |

Use `docker compose exec web` before a Python or pytest command when working in Docker.

## Walk one request through the code

Imagine `POST /api/route/` with Chicago and Los Angeles.

1. Gunicorn accepts HTTP and hands the request to Django. The URL points to `route`. DRF reads JSON. A serializer checks both fields and resolves places. Chicago becomes latitude 41.85003, longitude −87.65005. A missing city or identical endpoints return 400 here.
2. `plan_trip` reads the current station data version from Redis. The plan key includes the ordered endpoints, their labels and the data version. A cached answer goes straight back to the view. The view builds the map link for this host and attaches fresh timing and call counts.
3. If the complete plan is missing, `load_route` looks for the road geometry separately. When it is missing too, a short-lived Redis key protects the same route from concurrent calculations. A second key limits all workers together to one public request per second. A busy caller gets 429 and can try again.
4. `get_route` sends one GET to OSRM. The API input uses latitude first, while the URL and returned GeoJSON use longitude first. The client validates the response and converts meters to miles by dividing by 1,609.344.
5. `find_offers` gets candidate rows in one SQL query. It keeps the cheapest station at each shared coordinate. The geometry code estimates which mile a driver passes each station and how far it lies from the route.
6. If no station is within ten miles of the origin, one SQL average supplies an estimated price at mile zero. It would be impossible to start empty and drive to a distant first pump. The response flags this assumption.
7. `optimize` sees only offers and total miles. It returns positive purchases. `make_plan` attaches station details, rounds each receipt to cents, totals the receipts and simplifies the line for the browser.
8. Redis keeps the complete result for one hour. The map GET retrieves that same snapshot. Django safely embeds its JSON in HTML. Leaflet draws the route, markers and tiles. Clicking a row uses the data already on the page.

## Files to open

Paths are relative to the repository root. Empty `__init__.py` files mark importable Python packages, including the nested management command and migration directories.

| File | Responsibility |
| --- | --- |
| `manage.py` | Command-line entry to Django for migration, import and checks |
| `config/settings.py` | Reads environment variables, selects PostgreSQL, Redis, JSON rendering, template discovery and local asset serving |
| `config/urls.py` | Maps two URLs to two views |
| `config/wsgi.py` | Creates the callable that Gunicorn runs. Resolves the URL and loads the city dictionary before Gunicorn forks its workers |
| `planner/models.py` | Defines a station, positive price constraint, OPIS primary key and bounding-box index |
| `planner/migrations/0001_initial.py` | Versioned instructions Django uses to create the schema in an empty database |
| `planner/management/commands/load_fuel_data.py` | Filters the CSV, chooses the lowest price, matches cities, bulk inserts, then changes the price version after commit |
| `planner/serializers.py` | Checks both required strings and reports errors under the relevant field |
| `planner/views.py` | Handles HTTP, maps exceptions to status codes, adds timing and builds map URLs |
| `planner/services/places.py` | Normalizes and resolves city keys, tests numeric coordinates against the US outline |
| `planner/services/routing.py` | Encapsulates the external URL, timeouts, response checks and unit conversion |
| `planner/services/stations.py` | Finds nearby stations and computes their mile markers |
| `planner/services/optimizer.py` | Pure Python fuel choices, tank accounting and gap detection |
| `planner/services/planning.py` | Coordinates both caches, calls the services and assembles the priced plan |
| `planner/templates/planner/map.html` | Server-rendered itinerary, totals and safely embedded route data |
| `planner/templates/planner/map.css` | Desktop and mobile layout, stop buttons and marker styles |
| `planner/templates/planner/map.js` | Leaflet route, numbered stop groups, popup and fit controls |
| `planner/templates/planner/error.html` | Explains expired links or an unavailable cache |
| `public/leaflet/` | Vendored Leaflet JS, CSS, images and upstream license. WhiteNoise serves these with Gunicorn |
| `data/fuel-prices-for-be-assessment.csv` | Supplied retail prices, one price observation per row |
| `data/cities.csv.gz` and `data/us.wkb.gz` | Compressed lookup and boundary, ready to load offline |
| `data/README.md` and `scripts/build_lookup.py` | Attribution, optional rebuild instructions and the one-time conversion code |
| `Dockerfile` and `entrypoint.sh` | Build the Python environment, then run migrations and initial import before starting the server |
| `compose.yaml` | Defines the three containers, health checks, private network and database volume |
| `.env.example` | Local environment variable template. Make a private copy named `.env` |
| `.gitignore` and `.dockerignore` | Keep secrets, local environments, Git internals where applicable and caches out of the wrong places |
| `requirements.txt` | Exact dependency versions used for the tested Python setup |
| `pytest.ini`, `ruff.toml` | Test discovery, Django settings and optional code checks |
| `tests/conftest.py` | Isolates Redis keys for integration tests |
| `tests/test_import.py` | Reload counts, minimum price, unmatched records and malformed imports |
| `tests/test_places.py` | Aliases, malformed inputs, US boundary, Alaska and Hawaii |
| `tests/test_stations.py` | Closest points inside segments, repeated coordinates, blocks and SQL counts |
| `tests/test_optimizer.py` | Worked example, edge cases and a separate dynamic programming solver |
| `tests/test_api.py` | Mocked routing calls, real cache and SQL, response contract, failures and escaping |
| `postman/Fuel-Route.postman_collection.json` | Seven requests and automatic assertions for a running server |
| `README.md`, `VERIFICATION.md`, `LOOM.md` | Setup and API contract, actual evidence and recording outline |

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

## Why trust the algorithm?

The independent test uses a smaller grid. One unit represents 50 miles, or five gallons. For every position and remaining tank level it records the lowest known cost. It tries **every** purchase amount that fits and discards states that run out of fuel. This solver has no rule about cheaper pumps.

The fixed random seed generates 5,000 reproducible trips, including ties and gaps. The test compares minimum costs or infeasibility. It separately simulates each greedy purchase to check arrival fuel, capacity and an empty tank at the finish. The grid comparison supports the exchange argument. A separate fractional case checks decimal arithmetic.

## PostgreSQL, Redis and Docker in this project

### PostgreSQL

A row holds one station. The primary key is its existing OPIS ID, so a second row cannot use the same ID. A decimal column stores the exact source price. Latitude and longitude use floating point because city geometry is approximate.

A migration creates the table. A transaction makes the delete and bulk insert one replacement. If the insert fails, PostgreSQL rolls the transaction back. The Redis version changes only after the SQL transaction commits. The two systems are separate. If Redis fails at that point, fix it and rerun the import to refresh the version.

A composite B-tree index orders longitude first and latitude second. The real SQL condition restricts both to intervals. The database planner can use the index to find a small area or scan the table for a wide area. There is no query per station. To inspect a plan, open `docker compose exec db psql -U fuel -d fuel` with the example credentials, then run the following.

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
| Finished plan | 1 hour | Reuse the JSON and map snapshot |
| Price version | Until replacement or cache loss | A successful import makes old plan keys unreachable from new POSTs |
| Pending route | Released on completion, 50-second expiry | Prevent concurrent duplicate work and recover if a worker dies |
| OSRM slot | 1 second | Limit outbound demo traffic across workers |

A cache hit can skip both routing and SQL. After the plan expires, an existing route can still avoid the external call. Redis stores temporary copies. PostgreSQL remains the station data source.

### Docker

An image is a packaged filesystem and startup instructions. A container is a running instance. The Dockerfile installs Python dependencies and runs the web process under an unprivileged user.

Compose connects `web`, `db` and `redis` on a private network. Inside `web`, localhost refers to the web container itself. Compose overrides the local development settings to use the other services' DNS names. The web service waits for their health checks, starts `entrypoint.sh` and hands control to Gunicorn. The port mapping lets your browser reach the API. The named volume keeps database files across ordinary restarts. Redis persistence is disabled so a restart produces a cold cache.

Gunicorn runs two Python workers. Preloading the application builds the city dictionary and resolves Django's URLs once before the workers fork. Keeping that read-only work out of the first request reduces startup latency.

## 15 likely interview questions

### 1. What exactly is optimal here?

Fuel expenditure along one given route, before per-receipt rounding, under our tank and pricing assumptions. The algorithm does not choose between road routes or minimize elapsed time. Adding detour and stop costs changes the objective.

### 2. Why use the first cheaper pump instead of the cheapest one in range?

A pump 100 miles ahead at $3 lets you stop paying today's $4 sooner, even if there is a $2 pump 300 miles ahead. Buying 30 gallons today costs $120. Buying 10 today and 20 at the first cheaper pump costs $100 to reach the same point.

### 3. Why fill up if every reachable station is more expensive?

Every gallon needed before the next full tank's limit is at least as cheap here. Fill now, use the cheapest reachable next pump and subtract the fuel left in the tank. If the destination is closer, the free destination rule buys only what is needed.

### 4. Why do some trips under 500 miles still have multiple stops?

Range sets an upper bound on the distance between purchases. Starting empty, a 200-mile journey with a very cheap pump halfway can cost less with two purchases. The model gives no penalty for a stop.

### 5. What if there is no station at the origin or a 501-mile gap?

The origin alone can have an explicitly flagged estimate using the nationwide station mean. An internal gap beyond 500 miles is infeasible. The API returns HTTP 422 with its endpoints. A gap of exactly 500 is allowed.

### 6. Why use a serializer instead of parsing JSON inside the view?

DRF handles missing fields, types, maximum length and error serialization consistently. The custom validation resolves both endpoints and compares coordinates, so two spellings of one city are treated as the same place.

### 7. Why not geocode every address?

The file mostly contains highway exits. Repeated online geocoding would add cost, latency and bad matches. A versioned city lookup makes the demo reproducible. Its main weakness is that a city center can be miles from a particular station or on the wrong side of a river.

### 8. Why choose the lowest duplicate price?

The CSV has no reliable observation time for picking a latest price. The minimum is a reproducible, optimistic assumption for this assessment. In production I would store observations and timestamps, then apply a freshness policy.

### 9. How many SQL queries does one request make?

The usual new plan makes one query for candidate stations. A missing starting price adds a single average query. A finished-plan hit or cached map requires no station SQL. Tests assert query counts with Django's test helpers. Connection setup and health checks are separate.

### 10. Why index these columns?

Both appear in every bounding query. PostgreSQL can use the leading longitude range to narrow a scan and check latitude in the index. A coast-to-coast box can include much of the table, so the planner may prefer scanning it. Extra indexes on name, city or price would add write cost without serving this lookup.

### 11. How does the code avoid an enormous matrix of distances?

It filters once in SQL, collapses identical city positions, and processes the route in blocks of at most 256 segments. Each block only projects nearby candidates. In the worst case the arithmetic is proportional to the number of cities times the number of segments, but the full product is never held at once.

### 12. What prevents stale prices and duplicate OSRM calls?

A successful import changes the price version in the plan key. The reusable geometry key excludes prices. An atomic Redis add allows one worker to claim an in-progress route, while a separate one-second key protects the public demo. Losing Redis loses those temporary keys. The app returns 503 during a cache outage.

### 13. How do you know the planner is correct?

Explain the exchange argument and show the seeded dynamic programming test. It covers 5,000 small trips and checks cost, capacity, final fuel and infeasible gaps. This tests the optimizer independently of city matching, which has its own uncertainty.

### 14. What was a concrete bug or performance issue?

During verification, a repeated POST took 324 ms at the client while the view measured only 11 ms. Lazy initialization in another worker was a plausible cause. URL resolution was moved into Gunicorn preload. The next clean run measured 6 ms and 23 ms on repeats. Those measurements are observations, not a controlled proof of causality.

### 15. What would you improve before production?

I would verify exact station coordinates and current prices first, then model real detours, vehicle restrictions, reserves and per-stop costs. I would use a routing service with agreed capacity, bound cache memory, protect the API, and measure latency and coverage before adding further infrastructure.
