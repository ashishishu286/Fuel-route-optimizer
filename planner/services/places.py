"""Offline resolution for both the importer and the HTTP API."""

import csv
import gzip
import json
import math
import re
import unicodedata
from difflib import get_close_matches
from functools import cache
from pathlib import Path
from typing import NamedTuple

import shapely

DATA = Path(__file__).resolve().parents[2] / "data"
STATES = set(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT "
    "NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split()
)
PREFIXES = {
    "st": "saint",
    "ft": "fort",
    "mt": "mount",
    "n": "north",
    "s": "south",
    "e": "east",
    "w": "west",
}


class Place(NamedTuple):
    label: str
    lat: float
    lng: float
    state: str

    @property
    def coords(self):
        return self.lng, self.lat  # OSRM and GeoJSON order


def city_key(city, state):
    plain = unicodedata.normalize("NFKD", city).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", plain.lower())
    if len(words) > 1:
        words[0] = PREFIXES.get(words[0], words[0])
    return "".join(words), state.strip().upper()


@cache
def cities():
    """Load the prebuilt lookup once per process. See scripts/build_lookup.py."""
    with gzip.open(DATA / "cities.csv.gz", "rt", encoding="utf8") as f:
        return {
            city_key(city, state): Place(
                f"{city}, {state}", float(lat), float(lng), state
            )
            for city, state, lat, lng in csv.reader(f)
        }


@cache
def state_shapes():
    with gzip.open(DATA / "states.json.gz", "rt") as f:
        shapes = {state: shapely.from_wkb(wkb) for state, wkb in json.load(f).items()}
    for polygon in shapes.values():
        shapely.prepare(polygon)
    return shapes


def state_at(lng, lat):
    for state, polygon in state_shapes().items():
        if shapely.intersects_xy(polygon, lng, lat):
            return state
    return None


def unknown_city(city, state):
    name, code = city_key(city, state)
    candidates = {
        key: place.label for (key, st), place in cities().items() if st == code
    }
    suggestions = get_close_matches(name, candidates, n=3, cutoff=0.75)
    if suggestions:
        return (
            "Unknown US city. Did you mean "
            + " or ".join(candidates[k] for k in suggestions)
            + "?"
        )
    return "Unknown US city. Check the spelling or use latitude,longitude."


def find_city(city, state):
    key = city_key(city, state)
    if key in {("nyc", "NY"), ("newyork", "NY")}:
        key = ("newyorkcity", "NY")
    return cities().get(key)


def resolve(value):
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 2 or not all(parts):
        raise ValueError("Enter City, ST or latitude,longitude within the US.")
    first, second = parts
    if second.isalpha():
        return resolve_city(first, second)
    return resolve_coordinates(first, second)


def resolve_city(city, state):
    if state.upper() not in STATES:
        raise ValueError("Use a two-letter US state code or DC.")
    place = find_city(city, state)
    if place is None:
        raise ValueError(unknown_city(city, state))
    return place


def resolve_coordinates(latitude, longitude):
    try:
        lat = round(float(latitude), 6)
        lng = round(float(longitude), 6)
    except ValueError:
        raise ValueError("Use City, ST or numeric latitude,longitude.") from None
    if not (
        math.isfinite(lat)
        and math.isfinite(lng)
        and -90 <= lat <= 90
        and -180 <= lng <= 180
    ):
        raise ValueError("Coordinates must be inside the 50 US states or DC.")
    state = state_at(lng, lat)
    if not state:
        raise ValueError("Coordinates must be inside the 50 US states or DC.")
    return Place(f"{lat}, {lng}", lat, lng, state)
