# Five-minute Loom outline

Aim to finish by 4:55. Keep the last five seconds as a buffer. Use your own words and the numbers on your screen.

## Before recording

- Start the application and import `postman/Fuel-Route.postman_collection.json` into Postman. Select the collection's local `base_url`. Open the response in Pretty JSON. Keep a browser ready for `map_url`.
- Run `sudo docker compose exec web pytest -q` once. Keep the test result visible in a separate terminal. Avoid live builds or dependency installs during the recording.
- Open `views.py`, `load_fuel_data.py`, `planning.py`, `trip_cache.py`, `stations.py`, `optimizer.py`, `balanced.py` and `test_optimizer.py` in that order. Hide credentials and unrelated tabs.
- For a cold demonstration, use a route you have not just requested. In this local Compose project only, `sudo docker compose restart redis` resets the disposable cache and expires existing map links. Wait for Redis to be healthy. Leave the PostgreSQL volume alone.
- If OSRM is slow, narrate the request body while it runs. If it is unavailable, show an earlier successful response and identify it as a previous run.

## First two minutes in Postman

| Time | Show | Talking points |
| --- | --- | --- |
| 0:00–0:20 | Request 01, Chicago to Los Angeles | “This API plans purchases for a vehicle starting empty with a 500-mile range at 10 miles per gallon. I send a start and finish.” Click Send. |
| 0:20–0:45 | Metadata, distance and total | Point out the external call count. Check that gallons equal distance divided by ten. State the actual cost on screen. |
| 0:45–1:05 | First two stop objects | Show mile marker, price, gallons and receipt. Explain why buying a small amount can make sense when the next pump is cheaper. |
| 1:05–1:30 | Open `map_url` in a browser | Switch from Cheapest to Balanced. Point out the change in stops and dollars. Select a station to show the next leg. “These are city estimates because the CSV contains no coordinates. The model excludes detour miles.” |
| 1:30–1:48 | Request 02, identical POST | Compare observed times. Point out `cache_hit: true` and `external_calls: 0`. |
| 1:48–2:00 | Request 04, balanced | Show the $3 limit, `comparison` and zero extra routing calls. Use request 05 for a typo only if time permits. |

## Three minutes for code and decisions

| Time | Open | Talking points |
| --- | --- | --- |
| 2:00–2:25 | `planner/views.py` and `serializers.py` | The serializer validates, the service plans, the view translates failures into HTTP. Point to 422 for an unreachable gap. |
| 2:25–2:55 | `load_fuel_data.py` and `models.py` | 8,151 rows became 6,626 US stations. Show the OPIS primary key, lowest price, offline lookup, atomic bulk insert and index. All matched at city level. |
| 2:55–3:25 | `planning.plan_trip` and `trip_cache.load_route` | Show the separate keys and lifetimes. Repricing reuses geometry. The pending key protects one road. The one-second slot protects the router across workers. |
| 3:25–3:55 | `stations.find_offers` | Point to one SQL query in `candidates`, the call to `geometry.project` and the ten-mile cutoff. A missing origin uses a flagged nearby, state or US average. |
| 3:55–4:20 | `optimizer.choose_next_stop` | “If a cheaper station is reachable, buy enough to reach the first one. Otherwise fill up and choose the cheapest reachable pump. Subtract what's left. A zero-price destination stops overbuying.” Explain that today's extra gallon can be postponed when a cheaper pump is reachable. |
| 4:20–4:38 | `balanced.balance` | “I try one purchase, then two and so on. For a given station, fuel level and purchase count, I keep the least expensive path. I check the extra budget before returning a shorter plan.” |
| 4:38–4:50 | Tests and terminal | Point to 5,000 greedy and 2,000 balanced comparisons against exhaustive searches. Show the passing pytest summary. |
| 4:50–4:55 | Return to the map | “Next I’d verify pump locations and price the detours.” Stop recording. |
