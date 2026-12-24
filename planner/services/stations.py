"""Filter once in PostgreSQL, then project nearby city centers onto route segments."""

import math
from decimal import Decimal

import numpy as np
from django.db.models import Avg, Q
from django.db.models.functions import Cos, Radians, Sin

from planner.models import Station

from .optimizer import Offer
from .routing import Route

CORRIDOR = 10
EARTH_MILES = 3958.76


def haversine(a, b):
    """Great-circle miles between [..., longitude, latitude] arrays in degrees."""
    a, b = np.radians(a), np.radians(b)
    half = (b - a) / 2
    h = (
        np.sin(half[..., 1]) ** 2
        + np.cos(a[..., 1]) * np.cos(b[..., 1]) * np.sin(half[..., 0]) ** 2
    )
    return 2 * EARTH_MILES * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def padding(points):
    lat_pad = math.degrees(CORRIDOR / EARTH_MILES)
    latitude = min(89.9, np.max(np.abs(points[:, 1])) + lat_pad)
    return np.array([lat_pad / math.cos(math.radians(latitude)), lat_pad])


def candidates(points):
    pad = padding(points)
    west, south = points.min(axis=0) - pad
    east, north = points.max(axis=0) + pad
    rows = Station.objects.filter(
        latitude__range=(south, north), longitude__range=(west, east)
    )
    # Multiple truckstops in a city share exactly the same coordinates.
    cheapest = {}
    for station in rows:
        key = (station.longitude, station.latitude)
        if key not in cheapest or (station.price, station.pk) < (
            cheapest[key].price,
            cheapest[key].pk,
        ):
            cheapest[key] = station
    return cheapest


def project(points, cities, miles):
    """Return each city's distance from the route and its closest mile marker."""
    lengths = haversine(points[:-1], points[1:])
    cumulative = np.r_[0, np.cumsum(lengths)]
    cumulative *= float(miles) / cumulative[-1]  # use OSRM's authoritative total
    best = np.full(len(cities), np.inf)
    markers = np.zeros(len(cities))
    pad = padding(points)
    # Bound memory even when a long OSRM route has tens of thousands of points.
    for i in range(0, len(points) - 1, 256):
        block = points[i : i + 257]
        inside = (
            (cities >= block.min(axis=0) - pad) & (cities <= block.max(axis=0) + pad)
        ).all(axis=1)
        ids = np.flatnonzero(inside)
        if not len(ids):
            continue

        # Project onto each finite segment in local coordinates. Scale longitude
        # by cos(latitude) so one degree east is not treated as one degree north.
        a, delta = block[:-1], np.diff(block, axis=0)
        scale = np.cos(np.radians(a[:, 1])) ** 2
        norm = delta[:, 0] ** 2 * scale + delta[:, 1] ** 2
        offset = cities[ids, None, :] - a
        dot = offset[..., 0] * delta[:, 0] * scale + offset[..., 1] * delta[:, 1]
        fraction = np.clip(dot / np.where(norm == 0, 1, norm), 0, 1)
        nearest = a + fraction[..., None] * delta
        distances = haversine(cities[ids, None, :], nearest)
        segment = distances.argmin(axis=1)
        row = np.arange(len(ids))
        d = distances[row, segment]
        t = fraction[row, segment]
        marker = cumulative[i + segment] + t * (
            cumulative[i + segment + 1] - cumulative[i + segment]
        )
        improved = d < best[ids]
        best[ids[improved]] = d[improved]
        markers[ids[improved]] = marker[improved]
    return best, markers


class NoPrices(Exception):
    pass


def origin_estimate(point, state):
    """One aggregate query computes three fallback tiers for a missing origin."""
    lng, lat = map(float, point)
    # The spherical law of cosines gives cos(angular distance). Larger is nearer.
    north = math.radians(lat)
    proximity = math.sin(north) * Sin(Radians("latitude")) + math.cos(north) * Cos(
        Radians("latitude")
    ) * Cos(Radians("longitude") - math.radians(lng))
    prices = Station.objects.alias(proximity=proximity).aggregate(
        nearby=Avg("price", filter=Q(proximity__gte=math.cos(50 / EARTH_MILES))),
        state=Avg("price", filter=Q(state=state)),
        national=Avg("price"),
    )
    for source in ("nearby", "state", "national"):
        if prices[source] is not None:
            return Offer(
                Decimal(0),
                prices[source].quantize(Decimal("0.00000001")),
                None,
                None,
                source,
            )
    raise NoPrices("No stations loaded. Run load_fuel_data.")


def find_offers(route: Route, state=None):
    nearby = candidates(route.points)
    offers, stations = [], {}
    if nearby:
        cities = np.array(list(nearby))
        distances, markers = project(route.points, cities, route.miles)
        origin = haversine(cities, route.points[0])
        for index, station in enumerate(nearby.values()):
            if distances[index] > CORRIDOR:
                continue
            mile = (
                Decimal(0)
                if origin[index] <= CORRIDOR
                else Decimal(f"{markers[index]:.6f}")
            )
            offers.append(
                Offer(
                    mile, station.price, station.pk, round(float(distances[index]), 3)
                )
            )
            stations[station.pk] = station
    if not any(o.mile == 0 for o in offers):
        offers.append(origin_estimate(route.points[0], state))
    return offers, stations
