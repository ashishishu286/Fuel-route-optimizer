"""One-time offline build from GeoNames and the US Census. See data/README.md."""

import csv
import gzip
import io
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median
from zipfile import ZipFile

import shapefile
import shapely
from shapely.geometry import shape

from planner.services.places import DATA, STATES, city_key, state_shapes


def records(path, encoding="utf8"):
    with ZipFile(path) as archive:
        name = next(
            n
            for n in archive.namelist()
            if n.endswith(".txt") and "readme" not in n.lower()
        )
        with archive.open(name) as raw:
            for line in io.TextIOWrapper(raw, encoding=encoding):
                yield line.rstrip("\n").split("\t")


def gap(a, b):
    """Local distance in miles, for resolving namesakes during build only."""
    north = a[0] - b[0]
    east = (a[1] - b[1]) * math.cos(math.radians(a[0]))
    return 69 * math.hypot(north, east)


def choose(towns, postal, census):
    """Prefer the populated center unless the postal locality is far away."""
    populated = sorted(towns, key=lambda t: t[0], reverse=True)
    if not postal:
        _, name, point = populated[0]
        return name, point
    anchor = tuple(median(x) for x in zip(*(p[1] for p in postal), strict=True))
    if populated:
        pop, name, point = populated[0]
        if pop and gap(point, anchor) < 20:
            return name, point
        # Census places that agree with a postal locality are stronger signals
        # than a high population for a distant same-name subdivision.
        nearby = [p for p in census if gap(p, anchor) <= 10]
        target = min(nearby, key=lambda p: gap(p, anchor)) if nearby else anchor
        for population, town, center in populated:
            if population and gap(center, target) <= 5:
                return town, center
        if nearby:
            return postal[0][0], target
    return postal[0][0], anchor


def in_state_center(state, preferred, towns, postal, census):
    """Use another nearby same-name center when the first lies outside its state."""
    polygon = state_shapes()[state]
    others = [*census, *(t[2] for t in towns), *(p[1] for p in postal)]
    for candidate in [preferred, *sorted(others, key=lambda p: gap(preferred, p))]:
        lat, lng = (round(x, 5) for x in candidate)
        if gap(preferred, candidate) <= 20 and shapely.intersects_xy(polygon, lng, lat):
            return lat, lng
    return None


# Reviewed exceptions where an unusually large ZIP misplaces a town.
# Both I-40 Exit 163 rows and the Census city support the GeoNames center.
REVIEWED_CENTERS = {("williams", "AZ"): (35.24946, -112.19100)}


def build_cities(source):
    with (DATA / "fuel-prices-for-be-assessment.csv").open() as f:
        required = {city_key(r["City"], r["State"]) for r in csv.DictReader(f)}
    postal, census, towns = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in records(source / "zip_US.zip"):
        if row[4] in STATES:
            postal[city_key(row[2], row[4])].append(
                (row[2], (float(row[9]), float(row[10])))
            )
    for row in records(source / "2024_Gaz_place_national.zip", "latin1"):
        if row[0] in STATES:
            key = city_key(row[3].rsplit(" ", 1)[0], row[0])
            census[key].append((float(row[-2]), float(row[-1])))
    for row in records(source / "dump_US.zip"):
        if row[6] != "P" or row[7] in {"PPLH", "PPLQ", "PPLW"} or row[10] not in STATES:
            continue
        key = city_key(row[1], row[10])
        pop = int(row[14] or 0)
        if pop or key in required or key in postal:
            towns[key].append((pop, row[1], (float(row[4]), float(row[5]))))
    keys = sorted(set(towns) | set(postal))
    with (
        gzip.GzipFile(DATA / "cities.csv.gz", "wb", mtime=0) as binary,
        io.TextIOWrapper(binary, encoding="utf8", newline="") as output,
    ):
        writer = csv.writer(output)
        count = 0
        for key in keys:
            candidates = towns[key], postal[key], census[key]
            name, center = choose(*candidates)
            center = REVIEWED_CENTERS.get(key, center)
            verified = in_state_center(key[1], center, *candidates)
            if verified is None:
                print("Excluded unconfirmed location", name, key[1])
                continue
            writer.writerow([name, key[1], *verified])
            count += 1
    print(count, "city keys")


def build_states(path):
    with shapefile.Reader(str(path)) as source:
        states = {
            item.record.STUSPS: shape(item.shape.__geo_interface__).simplify(0.0005)
            for item in source.iterShapeRecords()
            if item.record.STUSPS in STATES
        }
    assert set(states) == STATES
    with gzip.GzipFile(DATA / "states.json.gz", "wb", mtime=0) as output:
        output.write(
            json.dumps(
                {
                    s: shapely.to_wkb(poly, hex=True)
                    for s, poly in sorted(states.items())
                }
            ).encode()
        )


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    build_states(next(directory.glob("*cb_2024_us_state_500k.zip")))
    build_cities(directory)
