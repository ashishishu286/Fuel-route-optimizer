"""A sliding request history per direct client, separate from the OSRM slot."""

import json
import math
from time import time

from app import config

from .trip_cache import cache, key


def retry_after(ip: str) -> int | None:
    count, period = config.API_THROTTLE_RATE.split("/")
    limit = int(count)
    window = {"s": 1, "m": 60, "h": 3600, "d": 86400}[period[0]]
    name = key("throttle_anon_" + ip)
    times = json.loads(cache.get(name) or b"[]")
    now = time()
    while times and times[-1] <= now - window:
        times.pop()
    if len(times) >= limit:
        # If the configured rate just fell, the old window can exceed the limit.
        if len(times) > limit:
            return 0
        remaining = window - (now - times[-1]) if times else window
        return math.ceil(remaining)

    times.insert(0, now)
    cache.set(name, json.dumps(times), ex=window)
    return None
