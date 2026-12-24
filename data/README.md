# Data and attribution

The server reads three local files. There is no per-station geocoding or runtime download.

| File | Source and processing |
| --- | --- |
| `fuel-prices-for-be-assessment.csv` | Original assessment file, unchanged. The source did not supply a redistribution license. Check permission before publishing it publicly. |
| `cities.csv.gz` | 38,729 normalized place keys. Each headerless UTF-8 CSV row contains city, state, latitude and longitude. Derived from [GeoNames](https://www.geonames.org/) [US gazetteer](https://download.geonames.org/export/dump/US.zip) and [US postal codes](https://download.geonames.org/export/zip/US.zip), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). |
| `us.wkb.gz` | Union of the 50 states and Washington, DC from the US Census Bureau [2024 cartographic boundary file at 1:500,000](https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_500k.zip). Simplified to 0.0005° tolerance, stored as compressed well-known binary. This approximate outline is used only for coordinate input. |

## Matching

The build script retains populated places, postal localities and places needed for the supplied truckstops. It skips historical, abandoned and destroyed entries. When multiple gazetteer entries normalize to the same city and state, it takes the most populous. With no populated match it prefers the median of that locality's postal coordinates when available. A match does not establish that a particular exit is inside the 10-mile corridor.

The importer normalizes spacing, case, accents, punctuation and common prefixes like St, Mt and Ft. It does not guess a different city from a fuzzy string match. If a new CSV contains an unknown city, its ID and city appear on stderr.

## Optional rebuild

Run from the repository root in a Python environment with `requirements.txt` installed. The normal setup already includes both processed files. These commands replace them with data from the downloads available on the day you run them. GeoNames changes over time.

```bash
python -m pip install pyshp==3.2.0
mkdir -p /tmp/fuel-geo
curl -fSL https://download.geonames.org/export/dump/US.zip -o /tmp/fuel-geo/dump_US.zip
curl -fSL https://download.geonames.org/export/zip/US.zip -o /tmp/fuel-geo/zip_US.zip
curl -fSL https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_500k.zip -o /tmp/fuel-geo/cb_2024_us_state_500k.zip
python -m scripts.build_lookup /tmp/fuel-geo
```

Rebuild the web image, restart the workers and rerun `load_fuel_data` after replacing the lookup. The process caches the lookup in memory. If the input snapshot changes, review the expected counts in the import test.

## Map credits

Routes use [OSRM](https://project-osrm.org/) hosted by [FOSSGIS](https://routing.openstreetmap.de/about.html). Map data and tiles are © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), under the ODbL. [Leaflet 1.9.4](https://leafletjs.com/) is bundled under the [BSD 2-Clause license](../public/leaflet/LICENSE).
