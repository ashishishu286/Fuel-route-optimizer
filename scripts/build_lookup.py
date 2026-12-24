"""One-time data preparation. See data/README.md for source URLs and usage."""

import csv
import gzip
import io
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median
from zipfile import ZipFile

import shapefile
import shapely
from shapely.geometry import shape

from planner.services.places import DATA, STATES, city_key


def records(path):
    with ZipFile(path) as archive, archive.open("US.txt") as raw:
        for line in io.TextIOWrapper(raw, encoding="utf8"):
            yield line.rstrip("\n").split("\t")


def build_cities(dump, postal):
    with (DATA / "fuel-prices-for-be-assessment.csv").open() as source:
        required = {city_key(r["City"], r["State"]) for r in csv.DictReader(source)}
    zips = defaultdict(list)
    for row in records(postal):
        if row[4] in STATES:
            zips[city_key(row[2], row[4])].append(
                (row[2], float(row[9]), float(row[10]))
            )

    places = {}
    for row in records(dump):
        if row[6] != "P" or row[7] in {"PPLH", "PPLQ", "PPLW"} or row[10] not in STATES:
            continue
        key = city_key(row[1], row[10])
        pop = int(row[14] or 0)
        if not pop and key not in required and key not in zips:
            continue
        if key not in places or places[key][0] < pop:
            places[key] = pop, row[1], float(row[4]), float(row[5])
    for key, rows in zips.items():
        if key not in places or not places[key][0]:
            names, lats, lngs = zip(*rows, strict=True)
            places[key] = 0, names[0], median(lats), median(lngs)
    with (
        gzip.GzipFile(DATA / "cities.csv.gz", "wb", mtime=0) as binary,
        io.TextIOWrapper(binary, encoding="utf8", newline="") as output,
    ):
        writer = csv.writer(output)
        for key, (_, name, lat, lng) in sorted(places.items()):
            writer.writerow([name, key[1], round(lat, 5), round(lng, 5)])
    print(len(places), "city keys")


def build_boundary(path):
    with shapefile.Reader(str(path)) as source:
        polygons = [
            shape(item.shape.__geo_interface__)
            for item in source.iterShapeRecords()
            if item.record.STUSPS in STATES
        ]
    boundary = shapely.union_all(polygons).simplify(0.0005)
    with gzip.GzipFile(DATA / "us.wkb.gz", "wb", mtime=0) as output:
        output.write(shapely.to_wkb(boundary))


if __name__ == "__main__":
    source = Path(sys.argv[1])
    build_cities(source / "dump_US.zip", source / "zip_US.zip")
    build_boundary(next(source.glob("*cb_2024_us_state_500k.zip")))
