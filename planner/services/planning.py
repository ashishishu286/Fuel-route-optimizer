"""Orchestrate two cache lifetimes, routing, pricing and response formatting."""

from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from uuid import uuid4

from django.conf import settings
from django.core.cache import cache
from shapely import LineString
from shapely.geometry import mapping

from . import routing
from .optimizer import optimize
from .stations import find_offers

ROUTE_TTL = 24 * 3600
PLAN_TTL = 3600


class RoutingBusy(Exception):
    pass


def fingerprint(*values):
    return sha256(repr(values).encode()).hexdigest()


def load_route(key, start, finish):
    route = cache.get(key)
    if route is not None:
        return route, 0
    # A slow upstream response can outlive the one-second demo throttle.
    pending = "pending:" + key
    if not cache.add(pending, 1, timeout=50):
        raise RoutingBusy("This route is being calculated. Retry in a second.")
    try:
        route = cache.get(key)  # A different worker may have just finished.
        if route is not None:
            return route, 0
        # Redis implements cache.add atomically across all web workers.
        if not cache.add("osrm-slot", 1, timeout=1):
            raise RoutingBusy("Demo router busy. Retry in a second.")
        route = routing.get_route(start, finish)
        cache.set(key, route, ROUTE_TTL)
        return route, 1
    finally:
        cache.delete(pending)


def make_plan(start, finish, route):
    offers, stations = find_offers(route)
    purchases = optimize(offers, route.miles)
    stops = []
    total = Decimal(0)
    for purchase in purchases:
        offer = purchase.offer
        station = stations.get(offer.station_id)
        cost = (purchase.gallons * offer.price).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        total += cost
        stops.append(
            {
                "station_id": offer.station_id,
                "name": station.name if station else "Estimated origin fuel",
                "address": station.address if station else None,
                "city": station.city if station else None,
                "state": station.state if station else None,
                "latitude": station.latitude if station else start.lat,
                "longitude": station.longitude if station else start.lng,
                "mile_marker": float(offer.mile),
                "price_per_gallon": float(offer.price),
                "gallons_bought": float(purchase.gallons),
                "cost": float(cost),
                "estimated_price": station is None,
            }
        )
    assumptions = [
        "Start empty. Stations within 10 miles of the route origin count as mile zero.",
        "City-level station locations within 10 miles of the route. Detours are excluded.",
        "Fixed route, 500-mile tank range, 10 mpg. USD costs rounded per purchase.",
    ]
    if stops[0]["estimated_price"]:
        assumptions.append(
            "No origin station found. First purchase uses the mean US station price."
        )
    line = LineString(route.points).simplify(0.002, preserve_topology=False)
    return {
        "start": start.label,
        "finish": finish.label,
        "distance_miles": float(route.miles),
        "total_gallons": float(sum(p.gallons for p in purchases)),
        "total_cost": float(total),
        "currency": "USD",
        "stops": stops,
        "assumptions": assumptions,
        "attribution": "Routing by OSRM / FOSSGIS, © OpenStreetMap contributors. Cities by GeoNames.",
        "route_geojson": mapping(line),
    }


def plan_trip(start, finish):
    version = cache.get_or_set("prices-version", lambda: uuid4().hex, timeout=None)
    route_id = fingerprint(settings.OSRM_BASE_URL, start.coords, finish.coords)
    plan_id = fingerprint(route_id, version, start.label, finish.label)
    cached = cache.get("plan:" + plan_id)
    if cached is not None:
        return plan_id, cached, True, 0
    route, calls = load_route("route:" + route_id, start, finish)
    plan = make_plan(start, finish, route)
    cache.set("plan:" + plan_id, plan, PLAN_TTL)
    return plan_id, plan, False, calls


def cached_plan(plan_id):
    return cache.get("plan:" + plan_id)
