# Explaining Fuel Route Optimizer

## A 30-second answer

I ask OSRM for one driving route. I use PostgreSQL to narrow the station list, then NumPy to position the nearby cities along the road. The cheapest planner decides how much to buy at each stop. A second planner tries to reduce purchases within the driver's extra budget. I calculate both once, cache them together in Redis, and let the user switch plans without another routing call.

The most important assumption is that **the road is fixed**. A cheaper fuel plan can still be a more expensive real trip if reaching the pump requires a detour.

## Trace a request

Use `POST /api/route/` with `{"start":"Chicago, IL","finish":"Milwaukee, WI"}`. Set breakpoints on `route`, `plan_trip`, `find_offers` and `choose_next_stop`.

1. `app/main.py` checks the host, path and method. `check_request` checks whether JSON is acceptable, counts the direct client in Redis, then checks the request body. This order makes a cache hit count against the quota and lets a blocked client receive 429 before parsing.
2. FastAPI binds the JSON body to `Trip`. Pydantic validates the scalar fields and rejects extra keys. The validation handler returns the existing 400 messages. `resolve_places` converts the two strings into named coordinates. It can report both bad locations in one response. No SQL is needed yet.
3. `plan_trip` hashes the router URL and ordered coordinates to identify the road. It adds the price version, display labels, vehicle and budget to identify a pair of plans. A plan hit returns immediately. Equal coordinates create a zero-mile Point without OSRM or station queries.
4. On a plan miss, `load_route` tries the road cache. On a road miss it takes a Redis lock, reads again, reserves the shared routing slot, and makes at most one OSRM request. It releases the lock on success or failure.
5. `find_offers` reads stations in a padded bounding box. NumPy finds the nearest road segment for each candidate city. One additional aggregate query is needed only if the origin price must be estimated.
6. `optimize` and `balance` use the same offers. `describe` constructs each receipt, arrival and departure fuel, next-leg mileage and reason. Both plans share the route geometry and comparison.
7. The router adds the current request's cache flag, call count, elapsed milliseconds and absolute map URL. FastAPI checks the result against `Plan`. Opening the map reads the stored snapshot. A missing map returns 404 without recalculation.

Most handlers are plain `def` because SQLAlchemy, Redis and Requests are synchronous. FastAPI can run them in worker threads. The asynchronous parts handle application startup, middleware and reading the HTTP stream. The quota lookup runs in a worker thread too.

## One trip, two answers

Suppose the road is 300 miles, the vehicle travels 10 miles per gallon and its range is 500 miles. The tank holds 50 gallons and starts empty. Fuel costs $3.00 per gallon at mile 0 and $2.90 at mile 100. The only other point is the finish.

| Plan | Purchase at mile 0 | Purchase at mile 100 | Total gallons | Total price | Purchases |
| --- | --- | --- | ---: | ---: | ---: |
| Cheapest | 10 × $3.00 = $30 | 20 × $2.90 = $58 | 30 | $88 | 2 |
| Balanced with a $3 budget | 30 × $3.00 = $90 | None | 30 | $90 | 1 |

The driver pays $2 to skip the second purchase. With `max_extra_cost=1.99`, balanced keeps the $88 plan. With `2.00`, it accepts $90. Both finish empty. The origin counts as one purchase. You can reproduce this directly from the project root in a Python shell.

```python
from decimal import Decimal as D
from app.services.optimizer import Offer, optimize, total
from app.services.balanced import balance

offers = [Offer(D(0), D("3.00"), 1), Offer(D(100), D("2.90"), 2)]
cheap = optimize(offers, D(300), D(500), D(10))
for budget in ("1.99", "2.00", "3.00"):
    result = balance(offers, D(300), cheap, D(500), D(10), D(budget))
    print(budget, len(result), total(result))
```

Expected output

```text
1.99 2 88.00
2.00 1 90.00
3.00 1 90.00
```

### Why the greedy rule works

`ordered_stops` keeps one lowest-priced offer per mile and adds a free destination. At each visited stop the planner looks ahead by one full tank.

- If a cheaper price is reachable, buy only the shortfall needed to reach the first such station. Any extra gallon bought here could have been bought more cheaply there.
- If every reachable station is at least as expensive, fill here and drive to the cheapest reachable one. For a tie, pick the farther one. Fuel carried from the previous leg counts toward the target.
- If nothing is reachable, raise `FuelGap` with the two bounding mile markers. The free destination prevents buying unnecessary fuel on the last leg.

Fuel is stored as remaining **miles of range**. If a car arrives with 80 miles left and needs to leave with 150, it buys 70 miles of range, or 7 gallons at 10 MPG. Passing a pump without buying fuel adds no receipt.

For `n` offers, sorting costs O(n log n). Repeated look-ahead can scan O(n²) offers in the worst case. The sorted list and output use O(n) space.

### Why balanced uses dynamic programming

The cheapest choice at the next pump cannot tell us whether one fewer purchase is affordable over the whole trip. Balanced explores purchase counts in order, starting with one. It stops before reaching the greedy count and keeps the greedy plan as its fallback.

A state records a stop, fuel remaining in miles, accumulated cost multiplied by MPG, and the purchase history. A layer holds the retained arrivals after exactly `k` positive purchases. For each reachable target the planner considers leaving with just enough fuel for a cheaper target or with a full tank otherwise. It skips departures that would leave unused fuel at the finish.

If an arrival has `F` miles of fuel, the desired departure has `D` miles and the current price is `P`, the new scaled cost is

```text
spent + (D - F) × P = (spent - F × P) + D × P
```

For a chosen departure, `D × P` is fixed. `useful_arrivals` sorts by fuel and retains only improvements in `spent - F × P`. Binary search finds the best retained arrival with `F < D`. Equality would count a zero-gallon purchase. The same remaining fuel at the same next stop needs only the lowest scaled cost in that layer.

The planner prunes candidates above the unrounded cost ceiling. It also checks the sum of rounded receipts against the driver's budget when a layer reaches the finish. More reachable station pairs, fuel states and purchase layers increase runtime. The retained history and rounding rules matter when describing its guarantees.

### Precision and geography

- OSRM returns meters, seconds and longitude-first GeoJSON. The service divides meters by 1,609.344 using Decimal and quantizes miles to six places. Driving time is rounded to three decimal hours.
- The city lookup is offline. US state polygons check coordinate inputs. A misspelling may produce suggestions but never silently changes the destination.
- For cities sharing a location, the cheapest price wins with station ID as the tie-breaker. A padded SQL box reduces rows. NumPy processes blocks of 256 road segments. It projects each candidate onto a segment, clamps the projection to its endpoints and measures distance with the Haversine formula. Repeated points are handled explicitly.
- Cumulative segment lengths are rescaled to OSRM's road distance. A city within 10 miles of the road is eligible. A station within 10 miles of the origin can represent mile zero. The full geometry is used for matching. Only the map receives a simplified line.
- If no station qualifies at the start, use the mean price within 50 miles, then the state mean, then the national mean. A single SQL aggregate computes the three choices. An estimate has `estimated_price=true` and a null station ID.
- PostgreSQL retains eight decimal places for prices. Fuel is carried without rounding between legs. Each purchase uses Decimal half-up rounding to cents. For example, $3.225 for one gallon becomes $3.23. The total is the sum of the displayed receipts. A plan with minimum unrounded cost need not minimize every possible rounded tie.

## Redis and database behavior

The actual Redis keys start with `fuel-v2:1:`. Redis values for plans, roads and quota histories use JSON. Use a dedicated Redis database to avoid key collisions.

| Key suffix | Lifetime | Purpose |
| --- | --- | --- |
| `prices-version` | Until rotated or lost | Identifies the committed station snapshot |
| `route:<road hash>` | 24 hours | Full road, mileage and duration |
| `pending:route:<road hash>` | Up to 50 seconds | Owner-specific lock for a cold road |
| `osrm-slot` | 1 second | Shared limit for new routing requests |
| `plan:<plan hash>` | 1 hour | Both purchase plans and common map data |
| `throttle_anon_<client IP>` | Configured window | Recent request timestamps, default 60 per minute |

| Request | Typical station SQL statements | OSRM calls | Plan hit |
| --- | ---: | ---: | --- |
| New nonzero trip | 1, or 2 if estimating the start | 1 | No |
| Repeat or change mode | 0 | 0 | Yes |
| Same road, different MPG or budget | 1 or 2 | 0 | No |
| Map GET | 0 | 0 | No recalculation |
| New zero-distance trip | 0 | 0 | No |

The importer validates rows, filters non-US entries, and keeps the lowest price for each OPIS ID. A transaction deletes the old rows and inserts the matched replacements. If the database rejects an insert, rollback restores the previous snapshot. After commit the importer rotates the price version. New requests then recompute the plans, while old map links can display the earlier snapshot until expiry.

## File guide

| File or folder | Responsibility |
| --- | --- |
| `app/main.py` | Creates FastAPI, registers middleware, exception handling, generated schema, static files and routers |
| `app/config.py` | Loads the project environment and constructs the database URL |
| `app/database.py` | Creates the synchronous SQLAlchemy engine and session factory |
| `app/models.py` | Declares the station table, price and ID checks, and location index |
| `app/schemas.py` | Pydantic trip validation, location resolution, response and error models used for OpenAPI |
| `app/routers/http.py` | JSON media and size checks, validation error translation and shared responses |
| `app/routers/routes.py` | Quota, route POST, status mapping and per-request metadata |
| `app/routers/pages.py` | Home, docs, health, cached map and Jinja formatting helpers |
| `app/services/places.py` | City aliases, spelling suggestions, state shapes and coordinate checks |
| `app/services/routing.py` | Calls OSRM once, validates the returned route and creates display geometry |
| `app/services/geometry.py` | Distance, projection, segment blocks and mile markers |
| `app/services/stations.py` | SQL candidate search, location deduplication and origin estimates |
| `app/services/optimizer.py` | Offers, purchases, greedy choices, fuel gaps and cent rounding |
| `app/services/balanced.py` | Purchase-count layers, cost pruning and budget check |
| `app/services/receipts.py` | Stop details, fuel carried, price flags, assumptions and reasons |
| `app/services/planning.py` | Orchestrates both planners and combines their shared response fields |
| `app/services/trip_cache.py` | Cache keys, version rotation, plan storage, road lock and global slot |
| `app/services/throttle.py` | Per-client sliding window and seconds until retry |
| `app/templates/home.html`, `brand.html`, `docs.html` | Planner form, shared branding and Swagger UI |
| `app/templates/map.html`, `map.css`, `map.js`, `error.html` | Itinerary markup, layout, Leaflet interaction and map errors |
| `public/` | Home stylesheet, Leaflet files, Swagger assets and licenses |
| `scripts/load_fuel_data.py` | Import and bootstrap command |
| `scripts/build_lookup.py` | Optional offline lookup rebuild from original geographic data |
| `data/` | Original fuel CSV, compressed cities and states, sources and attribution |
| `alembic.ini`, `alembic/env.py`, `script.py.mako` | Alembic configuration, database connection and revision template |
| `alembic/versions/0001_stations.py` | Creates or drops the station table and index |
| `tests/conftest.py` | Isolated database, Redis prefixes, HTTP isolation and SQL counting |
| `tests/test_api.py`, `test_web.py` | API behavior, request validation and static assets |
| `tests/test_import.py`, `test_stations.py`, `test_places.py` | CSV safety, geography, lookup and SQL counts |
| `tests/test_optimizer.py`, `test_balanced.py` | Worked cases and independent randomized checks |
| `tests/test_walkthrough.py` | Small examples of validation, rollback, locking and algorithm choices |
| `tests/test_golden.py`, `tests/golden/` | Checks API responses against fixed reference cases |
| `postman/`, `docs/` | Collection, map illustration, schema diff and real run evidence |
| `Dockerfile`, `compose.yaml`, `entrypoint.sh` | Linux image, local services, schema setup and automatic first import |
| `requirements.in`, `requirements.txt` | Direct dependencies and pinned installation list |
| `.env.example`, `.gitignore`, `.dockerignore`, `.gitattributes` | Configuration example, exclusions and LF line endings |
| `pytest.ini`, `ruff.toml`, `.github/workflows/test.yml` | Test discovery, lint rules and CI |
| `__init__.py` files | Python package markers |

## Limitations to mention in an interview

- City centers approximate real pump locations. Detours, traffic, stopping time, tolls, current prices and a safety reserve are outside the model. An estimated origin price does not guarantee fuel is available.
- The driver starts empty. Fuel availability along one road can produce a gap even when another road would work. A repeated location on a looping road is represented by its nearest projection.
- The shared public router can be slow or unavailable. Health checks only PostgreSQL, station presence and Redis. Tile availability is separate.
- The per-client history uses a read and a write. Concurrent requests can race, so strict enforcement belongs at a trusted gateway. The road lock covers routing. Two workers can still price the same cached road.
- PostgreSQL commit and Redis version rotation are separate operations. A Redis failure after SQL commit can leave stale plans. After restoring Redis, repeat the intended import or explicitly rotate the version. An unchanged bootstrap alone will not do it.
- Balanced pruning retains the least unrounded cost for an identical arrival state. Different purchase histories can round differently. A rejected rounded candidate may cause a fallback even if another history could have fit.
- There is no user account system. Map links are shareable until expiry. Use authentication before exposing private trips.

## Likely interview questions

**Why use two cache keys?** A new MPG changes fuel purchases while the route geometry stays valid. Two keys allow partial reuse. Changing only the selected mode needs no computation because both plans are stored together.

**Why check the road cache after taking the lock?** Another worker may have published a road after our first read. Reading again avoids a duplicate external request. The Redis lock has an ownership token so a slow worker cannot release a newer worker's lock.

**Why are invalid requests 400 and some trips 422?** A blank city or impossible MPG fails input validation. A valid request may still have no road or an unreachable fuel gap. Those are the two 422 cases. The generated schema documents both.

**Why are some 429 responses different?** A per-client quota uses the remaining window. A busy road lock or global routing slot returns `code=busy` and a one-second retry. Both tell the client when to retry.

**Why store fuel in miles?** Range, mile markers and leg lengths share a unit. The planner can subtract miles directly and divide by MPG when a purchase or receipt needs gallons.

**How do you avoid one SQL query per stop?** One bounding query returns station objects. The code stores them by ID alongside the offers. Receipts use the dictionary, and only the optional price estimate needs another query.

**What stops a malicious station name from injecting HTML?** Jinja escapes visible text, and the JSON embedded in the map escapes characters that could terminate a script tag. The API tests use an actual closing-script string.

**How do you verify numerical accuracy?** The regression tests use fixed OSRM payloads and deterministic station data. The replay compares every returned field and value after removing measured time. The greedy and balanced tests separately compare against exhaustive algorithms on 5,000 trips and 2,000 budgets.

**What would you improve first in production?** Verify pump coordinates, use a dedicated router, account for detours and add a fuel reserve. Then add authenticated trip access, reliable version publication, gateway limits and monitoring. Each change to the calculation needs a separate agreement on expected behavior.
