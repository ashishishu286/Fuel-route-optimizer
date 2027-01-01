"""Start at plan_trip to follow a validated POST from cache lookup to fuel plan."""

from decimal import Decimal
from typing import NamedTuple

from app import config as settings

from . import trip_cache
from .balanced import balance
from .optimizer import optimize, total
from .receipts import describe, plan_assumptions
from .routing import Route
from .stations import find_offers
from .trip_cache import fingerprint


class TripResult(NamedTuple):
    plan_id: str
    plan: dict
    cache_hit: bool
    external_calls: int


def plan_trip(start, finish, optimization, range_miles, mpg, max_extra_cost):
    """Reuse a complete plan when possible. Otherwise price one road twice."""
    # A road depends only on the router and the ordered coordinates.
    route_id = fingerprint(settings.OSRM_BASE_URL, start.coords, finish.coords)

    # Labels appear in the response. Prices, vehicle and budget affect the plan.
    # Exclude optimization because we save both modes together.
    plan_id = fingerprint(
        route_id,
        trip_cache.price_version(),
        start.label,
        finish.label,
        range_miles,
        mpg,
        max_extra_cost,
    )
    saved = cached_plan(plan_id, optimization)
    if saved is not None:
        return TripResult(plan_id, saved, cache_hit=True, external_calls=0)

    if start.coords == finish.coords:
        road = Route.at_point(start.coords)
        calls = 0
    else:
        road, calls = trip_cache.load_route(route_id, start, finish)

    plans = make_plans(start, finish, road, Decimal(range_miles), mpg, max_extra_cost)
    trip_cache.save_plans(plan_id, plans)
    return TripResult(plan_id, select_plan(plans, optimization), False, calls)


def make_plans(start, finish, road, range_miles, mpg, max_extra_cost):
    """Both algorithms see exactly the same offers and the same road distance."""
    if road.miles == 0:
        stations, cheapest, balanced = {}, [], []
    else:
        offers, stations = find_offers(road, start.state)
        cheapest = optimize(offers, road.miles, range_miles, mpg)
        balanced = balance(
            offers, road.miles, cheapest, range_miles, mpg, max_extra_cost
        )

    plans = {}
    summaries = {}
    for mode, purchases in (("cheapest", cheapest), ("balanced", balanced)):
        plans[mode] = describe(purchases, stations, start, road.miles, range_miles, mpg)
        summaries[mode] = {
            "total_cost": plans[mode]["total_cost"],
            "total_stops": len(purchases),
        }

    # The map line is the largest field. Keep a single copy for both plans.
    plans["common"] = {
        "start": start.label,
        "finish": finish.label,
        "distance_miles": float(road.miles),
        "duration_hours": road.duration_hours,
        "total_gallons": float(road.miles / mpg),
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
        "assumptions": plan_assumptions(cheapest, start.state),
        "attribution": "Routing by OSRM / FOSSGIS, © OpenStreetMap contributors. Cities by GeoNames and US Census Bureau.",
        "route_geojson": road.display_geometry(),
    }
    return plans


def cached_plan(plan_id, optimization):
    """The POST and map GET share this read. A missing map never triggers routing."""
    plans = trip_cache.get_plans(plan_id)
    if plans is None:
        return None
    return select_plan(plans, optimization)


def select_plan(plans, optimization):
    # Create a fresh response. The other mode stays available in Redis.
    return {"optimization": optimization, **plans[optimization], **plans["common"]}
