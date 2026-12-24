# Verification and limits

Checked on 24 December 2026 using Python 3.12.16, Django 6.1.4, Django REST Framework 3.18.3, Gunicorn 27.0.1, PostgreSQL 16.2 and Redis 6.2.14. The application ran on localhost with two Gunicorn workers, an isolated database and a real Redis server.

## Live HTTP measurements

These are three consecutive client wall-clock measurements for Chicago, IL to Los Angeles, CA from a clean installation, including response transfer on localhost. The request body was identical each time.

| Request | HTTP | Client time | View time | Plan hit | OSRM calls |
| --- | ---: | ---: | ---: | --- | ---: |
| First | 200 | 3,375.22 ms | 3,351.59 ms | No | 1 |
| Second | 200 | 6.09 ms | 1.31 ms | Yes | 0 |
| Third | 200 | 22.54 ms | 17.41 ms | Yes | 0 |

The route measured 2,018.628149 miles. The 19 purchases totaled 201.8628149 gallons and $612.26. The display line had 765 points. The initial JSON was 23,740 bytes. The cached map GET returned 200. These figures describe one demo, not a performance guarantee. A separate cold request took about 6.7 seconds. One early attempt returned 503 before the connect timeout was raised from four to eight seconds.

## Checks run

- Cloned the repository, installed only `requirements.txt` into a clean Python environment, ran `pip check` and validated Compose configuration with Compose v2.39.4.
- Ran Django system checks, migration drift detection and the entrypoint script on an empty PostgreSQL database. Repeated startup skipped an already populated table.
- Imported 6,626 unique stations across 48 states, with 620 non-US rows excluded, 905 duplicate US rows removed and zero unmatched station IDs. Rebuilt the offline files from the same inputs and obtained unchanged output.
- **51 pytest tests passed.** The optimizer's independent dynamic program checked 5,000 seeded cases. The HTTP test replaces the network boundary with a mock and counts calls. It also checks the SQL budget. The live run above exercised the real OSRM endpoint separately.
- **Seven Postman requests and 17 assertions passed** using Newman, including a coordinate-based short trip. The desktop Postman GUI was not exercised.
- PostgreSQL `EXPLAIN ANALYZE` on the small bounding box in the study guide used `station_bbox_idx` and returned 98 rows in 0.330 ms. Wide boxes may produce other plans.
- Checked the Leaflet map with Chromium at 1390 × 850 and 390 × 850, including grouped markers, zoom, stop selection and the fit button. The external tile server sometimes loaded slowly. Route overlays and the itinerary rendered independently.
- Ran Ruff's configured lint and formatting checks.

## Scope

The Docker daemon was unavailable. The image build, Compose container networking and Redis 7 image remain untested. Compose configuration was validated and the application, database, Redis and startup commands ran directly on Linux. No production load test, authenticated GitHub push or Loom recording was performed.

The biggest accuracy limit is the city-level lookup. Detours, reserve fuel and stop time are excluded, which can favor many small purchases. An estimated starting price is a model assumption, not a known pump. Demo routing and public tiles depend on external availability.
