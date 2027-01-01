"""Both purchase plans share a one-hour entry. The road lasts 24 hours."""

import json
from contextlib import suppress
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

import numpy as np
from redis import Redis
from redis.exceptions import LockNotOwnedError

from app import config

from . import routing
from .places import Place

ROUTE_TTL = 24 * 3600
PLAN_TTL = 3600
PRICE_VERSION_KEY = "prices-version"

cache = Redis.from_url(config.REDIS_URL, socket_connect_timeout=2, socket_timeout=2)


class RoutingBusy(Exception):
    pass


def key(name: str) -> str:
    return config.CACHE_PREFIX + name


def fingerprint(*values: object) -> str:
    """Keep keys short and independent of punctuation in place names."""
    return sha256(repr(values).encode()).hexdigest()


def price_version() -> str:
    version_key = key(PRICE_VERSION_KEY)
    while True:
        current = cache.get(version_key)
        if current is not None:
            return current.decode()
        candidate = uuid4().hex
        if cache.set(version_key, candidate, nx=True):
            return candidate
        # Another worker won the first write. Read its value.


def invalidate_plans() -> None:
    """Rotate after SQL commit. Old map links still reference their snapshots."""
    cache.set(key(PRICE_VERSION_KEY), uuid4().hex)


def get_plans(plan_id: str) -> dict | None:
    value = cache.get(key("plan:" + plan_id))
    return json.loads(value) if value is not None else None


def save_plans(plan_id: str, plans: dict) -> None:
    cache.set(key("plan:" + plan_id), json.dumps(plans, allow_nan=False), ex=PLAN_TTL)


def read_road(road_key: str) -> routing.Route | None:
    raw = cache.get(road_key)
    if raw is None:
        return None
    miles, points, hours = json.loads(raw)
    return routing.Route(Decimal(miles), np.asarray(points, dtype=float), hours)


def load_route(route_id: str, start: Place, finish: Place) -> tuple[routing.Route, int]:
    road_key = key("route:" + route_id)
    road = read_road(road_key)
    if road is not None:
        return road, 0

    lock = cache.lock(key("pending:route:" + route_id), timeout=50, blocking=False)
    if not lock.acquire():
        raise RoutingBusy("This route is being calculated. Retry in a second.")
    try:
        # A different worker could have published the road before we got the lock.
        road = read_road(road_key)
        if road is not None:
            return road, 0
        # All roads share this slot. Leave it in Redis until the second expires.
        if not cache.set(key("osrm-slot"), 1, nx=True, ex=1):
            raise RoutingBusy("Demo router busy. Retry in a second.")

        road = routing.get_route(start, finish)
        # Preserve the Decimal exponent and every coordinate of the original road.
        value = (str(road.miles), road.points.tolist(), road.duration_hours)
        cache.set(road_key, json.dumps(value, allow_nan=False), ex=ROUTE_TTL)
        return road, 1
    finally:
        # If the lease expired, redis-py will refuse to delete a newer owner's lock.
        with suppress(LockNotOwnedError):
            lock.release()
