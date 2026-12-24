"""Orchestrate two cache lifetimes, routing, pricing and response formatting."""

from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

import numpy as np
from django.conf import settings
from django.core.cache import cache
from shapely import LineString
from shapely.geometry import mapping

from . import routing
from .balanced import balance
from .optimizer import optimize, total
from .receipts import describe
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


def make_plans(start, finish, route, range_miles, mpg, max_extra_cost):
    assumptions = [
        "Start empty. Stations within 10 miles of the route origin count as mile zero.",
        "City-level positions within 10 miles of the route. Detours, reserves and stop time excluded.",
        "Fixed route. USD costs rounded per purchase. Duration is driving time only.",
    ]
    if route.miles:
        offers, stations = find_offers(route, start.state)
        cheapest = optimize(offers, route.miles, range_miles, mpg)
        balanced = balance(
            offers, route.miles, cheapest, range_miles, mpg, max_extra_cost
        )
        line = mapping(
            LineString(route.points).simplify(0.002, preserve_topology=False)
        )
        fallback = {
            "nearby": "mean price within 50 miles",
            "state": f"mean price in {start.state}",
            "national": "mean US station price",
        }.get(cheapest[0].offer.price_source)
        if fallback:
            assumptions.append(
                f"No starting station found. Origin fuel uses the {fallback}."
            )
    else:
        stations, cheapest, balanced = {}, [], []
        line = {"type": "Point", "coordinates": start.coords}
        assumptions = ["Same start and finish. No driving or fuel purchase needed."]

    summaries = {}
    plans = {}
    for mode, purchases in (("cheapest", cheapest), ("balanced", balanced)):
        plans[mode] = describe(
            purchases, stations, start, route.miles, range_miles, mpg
        )
        summaries[mode] = {
            "total_cost": plans[mode]["total_cost"],
            "total_stops": len(purchases),
        }

    common = {
        "start": start.label,
        "finish": finish.label,
        "distance_miles": float(route.miles),
        "duration_hours": route.duration_hours,
        "total_gallons": float(route.miles / mpg),
        "currency": "USD",
        "range_miles": int(range_miles),
        "mpg": float(mpg),
        "tank_capacity_gallons": float(range_miles / mpg),
        "coordinate_accuracy": "city_level",
        "max_extra_cost": float(max_extra_cost),
        "comparison": {
            **summaries,
            "stops_saved": len(cheapest) - len(balanced),
            "extra_cost": float(total(balanced) - total(cheapest)),
        },
        "assumptions": assumptions,
        "attribution": "Routing by OSRM / FOSSGIS, © OpenStreetMap contributors. Cities by GeoNames and US Census Bureau.",
        "route_geojson": line,
    }
    return {"common": common, **plans}


def select_plan(bundle, optimization):
    return {"optimization": optimization, **bundle[optimization], **bundle["common"]}


def plan_trip(start, finish, optimization, range_miles, mpg, max_extra_cost):
    version = cache.get_or_set("prices-version", lambda: uuid4().hex, timeout=None)
    route_id = fingerprint(settings.OSRM_BASE_URL, start.coords, finish.coords)
    # Both modes share a snapshot. Changing vehicle or budget never changes the road.
    plan_id = fingerprint(
        route_id, version, start.label, finish.label, range_miles, mpg, max_extra_cost
    )
    bundle = cache.get("plan:" + plan_id)
    if bundle is not None:
        return plan_id, select_plan(bundle, optimization), True, 0
    if start.coords == finish.coords:
        route, calls = routing.Route(Decimal(0), np.array([start.coords])), 0
    else:
        route, calls = load_route("route:" + route_id, start, finish)
    bundle = make_plans(start, finish, route, Decimal(range_miles), mpg, max_extra_cost)
    cache.set("plan:" + plan_id, bundle, PLAN_TTL)
    return plan_id, select_plan(bundle, optimization), False, calls


def cached_plan(plan_id, optimization):
    bundle = cache.get("plan:" + plan_id)
    return select_plan(bundle, optimization) if bundle else None
