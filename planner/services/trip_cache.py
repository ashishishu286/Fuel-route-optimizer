"""Redis stores roads for 24 hours and the two priced plans for one hour."""

from hashlib import sha256
from uuid import uuid4

from django.core.cache import cache

from . import routing

ROUTE_TTL = 24 * 3600
PLAN_TTL = 3600
PRICE_VERSION_KEY = "prices-version"


class RoutingBusy(Exception):
    pass


def fingerprint(*values):
    """Keep keys short and independent of punctuation in place names."""
    return sha256(repr(values).encode()).hexdigest()


def price_version():
    return cache.get_or_set(PRICE_VERSION_KEY, lambda: uuid4().hex, timeout=None)


def invalidate_plans():
    """Called after SQL commits. Existing map URLs can still read their snapshot."""
    cache.set(PRICE_VERSION_KEY, uuid4().hex, timeout=None)


def get_plans(plan_id):
    return cache.get("plan:" + plan_id)


def save_plans(plan_id, plans):
    cache.set("plan:" + plan_id, plans, timeout=PLAN_TTL)


def load_route(route_id, start, finish):
    """Return (road, OSRM call count). Both workers share these Redis keys."""
    key = "route:" + route_id
    road = cache.get(key)
    if road is not None:
        return road, 0

    # Only one worker may fetch this particular road. The expiry covers a crash.
    pending = "pending:" + key
    if not cache.add(pending, 1, timeout=50):
        raise RoutingBusy("This route is being calculated. Retry in a second.")

    try:
        # A worker could have finished between our first read and cache.add().
        road = cache.get(key)
        if road is not None:
            return road, 0

        # This slot covers ALL roads. Leave it in Redis until its second expires.
        if not cache.add("osrm-slot", 1, timeout=1):
            raise RoutingBusy("Demo router busy. Retry in a second.")

        road = routing.get_route(start, finish)
        cache.set(key, road, timeout=ROUTE_TTL)
        return road, 1
    finally:
        # Release only this road, including on timeout or bad upstream data.
        cache.delete(pending)
