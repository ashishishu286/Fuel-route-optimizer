"""Read candidate rows once. Give the optimizers only mileage, price and station ID."""

import math
from decimal import Decimal

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Station

from .geometry import CORRIDOR, EARTH_MILES, haversine, padding, project
from .optimizer import ZERO, Offer
from .routing import Route


class NoPrices(Exception):
    pass


def find_offers(
    route: Route, state: str | None = None
) -> tuple[list[Offer], dict[int, Station]]:
    # Only a priced cache miss needs a database connection.
    with SessionLocal() as db:
        return collect_offers(db, route, state)


def collect_offers(
    db: Session, route: Route, state: str | None
) -> tuple[list[Offer], dict[int, Station]]:
    """Keep the matching rows for receipts so we never query SQL inside a stop loop."""
    by_location = candidates(db, route.points)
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
                    station_id=station.opis_id,
                    miles_off_route=round(float(offsets[index]), 3),
                )
            )
            stations[station.opis_id] = station

    if not any(offer.mile == 0 for offer in offers):
        offers.append(origin_estimate(db, route.points[0], state))
    return offers, stations


def candidates(db: Session, points: np.ndarray) -> dict[tuple[float, float], Station]:
    """SQL narrows the box first. NumPy will measure the exact corridor later."""
    pad = padding(points)
    west, south = points.min(axis=0) - pad
    east, north = points.max(axis=0) + pad
    rows = db.scalars(
        select(Station).where(
            Station.latitude.between(float(south), float(north)),
            Station.longitude.between(float(west), float(east)),
        )
    )

    # Stations sharing a city center
    # offer the same mileage, so keep the lowest price and break ties by ID.
    cheapest = {}
    for station in rows:
        location = (station.longitude, station.latitude)
        previous = cheapest.get(location)
        if previous is None or (station.price, station.opis_id) < (
            previous.price,
            previous.opis_id,
        ):
            cheapest[location] = station
    return cheapest


def origin_estimate(db: Session, point: np.ndarray, state: str | None) -> Offer:
    """Compute three fallback averages in one PostgreSQL query."""
    proximity = cosine_distance_expression(point)
    within_50_miles = proximity >= math.cos(50 / EARTH_MILES)
    average = func.avg(Station.price)
    prices = (
        db.execute(
            select(
                average.filter(within_50_miles).label("nearby"),
                average.filter(Station.state == state).label("state"),
                average.label("national"),
            )
        )
        .mappings()
        .one()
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
    station_lat = func.radians(Station.latitude)
    lng_difference = func.radians(Station.longitude) - math.radians(lng)
    return math.sin(origin_lat) * func.sin(station_lat) + math.cos(
        origin_lat
    ) * func.cos(station_lat) * func.cos(lng_difference)
