"""Read candidate rows once. Give the optimizers only mileage, price and station ID."""

import math
from decimal import Decimal

import numpy as np
from django.db.models import Avg, Q
from django.db.models.functions import Cos, Radians, Sin

from planner.models import Station

from .geometry import CORRIDOR, EARTH_MILES, haversine, padding, project
from .optimizer import ZERO, Offer
from .routing import Route


class NoPrices(Exception):
    pass


def find_offers(route: Route, state=None):
    """Keep the matching rows for receipts so we never query SQL inside a stop loop."""
    by_location = candidates(route.points)
    offers, stations = [], {}
    if by_location:
        cities = np.array(list(by_location))
        offsets, markers = project(route.points, cities, route.miles)
        from_start = haversine(cities, route.points[0])

        for index, station in enumerate(by_location.values()):
            if offsets[index] > CORRIDOR:
                continue
            # Start empty. Only cities near the origin can count as mile zero.
            at_start = from_start[index] <= CORRIDOR
            mile = ZERO if at_start else Decimal(f"{markers[index]:.6f}")
            offers.append(
                Offer(
                    mile=mile,
                    price=station.price,
                    station_id=station.pk,
                    miles_off_route=round(float(offsets[index]), 3),
                )
            )
            stations[station.pk] = station

    if not any(offer.mile == 0 for offer in offers):
        offers.append(origin_estimate(route.points[0], state))
    return offers, stations


def candidates(points):
    """SQL narrows the box first. NumPy will measure the exact corridor later."""
    pad = padding(points)
    west, south = points.min(axis=0) - pad
    east, north = points.max(axis=0) + pad
    rows = Station.objects.filter(
        latitude__range=(south, north), longitude__range=(west, east)
    )

    # Iterating evaluates this QuerySet once. Stations sharing a city center
    # offer the same mileage, so keep the lowest price and break ties by ID.
    cheapest = {}
    for station in rows:
        location = (station.longitude, station.latitude)
        previous = cheapest.get(location)
        if previous is None or (station.price, station.pk) < (
            previous.price,
            previous.pk,
        ):
            cheapest[location] = station
    return cheapest


def origin_estimate(point, state):
    """Compute three fallback averages in one PostgreSQL query."""
    proximity = cosine_distance_expression(point)
    within_50_miles = Q(proximity__gte=math.cos(50 / EARTH_MILES))
    prices = Station.objects.alias(proximity=proximity).aggregate(
        nearby=Avg("price", filter=within_50_miles),
        state=Avg("price", filter=Q(state=state)),
        national=Avg("price"),
    )
    for source in ("nearby", "state", "national"):
        if prices[source] is not None:
            return Offer(
                mile=ZERO,
                price=prices[source].quantize(Decimal("0.00000001")),
                station_id=None,
                price_source=source,
            )
    raise NoPrices("No stations loaded. Run load_fuel_data.")


def cosine_distance_expression(point):
    """Build cos(distance / Earth radius) in SQL. A larger cosine means nearer."""
    lng, lat = map(float, point)
    origin_lat = math.radians(lat)
    station_lat = Radians("latitude")
    lng_difference = Radians("longitude") - math.radians(lng)
    return math.sin(origin_lat) * Sin(station_lat) + math.cos(origin_lat) * Cos(
        station_lat
    ) * Cos(lng_difference)
