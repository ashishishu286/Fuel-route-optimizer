# Data and attribution

The application reads three local files at runtime. It never sends station addresses to a geocoding provider.

| File | Source and processing |
| --- | --- |
| `fuel-prices-for-be-assessment.csv` | Original assessment file, unchanged. The source did not supply a redistribution license. Check permission before publishing it publicly. |
| `cities.csv.gz` | 38,722 normalized locality keys. Headerless UTF-8 rows contain name, state, latitude and longitude. Derived from [GeoNames](https://www.geonames.org/) [US gazetteer](https://download.geonames.org/export/dump/US.zip) and [US postal codes](https://download.geonames.org/export/zip/US.zip) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), with [2024 Census places](https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_place_national.zip). |
| `states.json.gz` | The 50 states and DC from the US Census Bureau [2024 cartographic boundaries at 1:500,000](https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_500k.zip). Per-state polygons simplified to 0.0005° tolerance, encoded in hexadecimal well-known binary and compressed as JSON. |

## Matching

1. Normalize spacing, punctuation, case, accents and common prefixes like St, Mt and Ft. Retain populated places, postal localities and places needed for the supplied CSV. Exclude historical, abandoned and destroyed entries.
2. For a repeated name, prefer a populated GeoNames center if it is within 20 miles of the median postal location. With no postal data use the most populous available center.
3. When the evidence disagrees or there is no positive population, look for a same-name Census place within ten miles of the postal center. Prefer a populated GeoNames point within five miles of the chosen reference. Fall back to the Census or postal location as available.
4. Check each rounded center against the declared state. For outliers, try another same-name source point within 20 miles inside that state. Exclude keys with no such evidence. This final check excluded seven localities in the bundled snapshot. Coastlines and borders are approximate.
5. Resolve API input and imported stations from this same lookup. Suggestions are shown for likely input typos. No guessed name is silently accepted. Unmatched station IDs and cities are reported on standard error.

**Reviewed exception for Williams, Arizona.** ZIP 86046 has a postal center roughly 20 miles north of the city. The two records for I-40 Exit 163 use the GeoNames town center (35.24946, −112.19100), close to the 2024 Census city point (35.24664, −112.183296). The builder applies this one reviewed exception before checking state boundaries. Tests guard both Williams and other repeated names.

All 6,626 US station IDs have an offline match. Stations sharing a city share a point. In particular, a highway exit can be well outside the ten-mile corridor even when the estimated point is inside it. The lookup supports a demo and cannot verify pump positions.

## Optional rebuild

The processed files are included. To reproduce them from the original sources, use the repository root and a Python environment with `requirements.txt` installed. These commands replace the lookup with data from the downloads available that day. GeoNames changes over time.

```bash
python -m pip install pyshp==3.2.0
mkdir -p /tmp/fuel-geo
curl -fSL https://download.geonames.org/export/dump/US.zip -o /tmp/fuel-geo/dump_US.zip
curl -fSL https://download.geonames.org/export/zip/US.zip -o /tmp/fuel-geo/zip_US.zip
curl -fSL https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_place_national.zip -o /tmp/fuel-geo/2024_Gaz_place_national.zip
curl -fSL https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_500k.zip -o /tmp/fuel-geo/cb_2024_us_state_500k.zip
python -m scripts.build_lookup /tmp/fuel-geo
```

Rebuild the web image and restart the workers after replacing the lookup. Startup refreshes coordinates of previously matched stations. Run `load_fuel_data` explicitly to replace the entire price snapshot and include any newly matched IDs. Run the tests again and review counts if the source files changed.

## Software and map credits

Routes use [OSRM](https://project-osrm.org/) hosted by [FOSSGIS](https://routing.openstreetmap.de/about.html). Map data and tiles are © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), under the ODbL. [Leaflet 1.9.4](https://leafletjs.com/) is bundled under the [BSD 2-Clause license](../public/leaflet/LICENSE). [Swagger UI 5.36.0](https://github.com/swagger-api/swagger-ui) is bundled under [Apache 2.0](../public/swagger/LICENSE) with [notices](../public/swagger/NOTICE) and [third-party license information](../public/swagger/swagger-ui-bundle.js.LICENSE.txt).
