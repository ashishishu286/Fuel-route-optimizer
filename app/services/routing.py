"""One OSRM Route request. No redirects, retries, address lookups or waypoint calls."""

import logging
import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import numpy as np
import requests
from shapely import LineString
from shapely.geometry import mapping

from app import config as settings

logger = logging.getLogger(__name__)


class RoutingUnavailable(Exception):
    pass


class NoRoute(Exception):
    pass


@dataclass(frozen=True)
class Route:
    miles: Decimal
    points: np.ndarray  # GeoJSON order: longitude, latitude
    duration_hours: float = 0.0

    @classmethod
    def at_point(cls, coords):
        return cls(Decimal(0), np.array([coords]))

    def display_geometry(self):
        """Only the map gets a simplified copy. Station matching needs every point."""
        if self.miles == 0:
            return {"type": "Point", "coordinates": tuple(self.points[0].tolist())}
        return mapping(LineString(self.points).simplify(0.002, preserve_topology=False))


def get_route(start, finish):
    endpoints = ";".join(f"{p.lng},{p.lat}" for p in (start, finish))
    try:
        response = requests.get(
            f"{settings.OSRM_BASE_URL}/route/v1/driving/{endpoints}",
            params={
                "geometries": "geojson",
                "overview": "full",
                "steps": "false",
                "generate_hints": "false",
                "radiuses": "10000;10000",
            },
            headers={"User-Agent": settings.OSRM_USER_AGENT},
            allow_redirects=False,
            timeout=(8, 20),
        )
        return parse_response(response)
    except requests.RequestException as exc:
        logger.warning("OSRM request failed (%s)", type(exc).__name__)
        raise RoutingUnavailable(
            "Could not reach the routing service. Try again later."
        ) from exc
    except (
        KeyError,
        ValueError,
        IndexError,
        TypeError,
        OverflowError,
        InvalidOperation,
    ) as exc:
        raise RoutingUnavailable("Routing service returned an invalid route.") from exc


def parse_response(response):
    if response.status_code not in (200, 400):
        raise RoutingUnavailable("Routing service unavailable. Try again later.")
    body = response.json()
    if body["code"] in {"NoRoute", "NoSegment"}:
        raise NoRoute("No driving route or nearby road was found for these locations.")
    if response.status_code != 200 or body["code"] != "Ok":
        raise ValueError("Unexpected OSRM code")
    path = body["routes"][0]
    meters = float(path["distance"])
    seconds = float(path["duration"])
    points = np.asarray(path["geometry"]["coordinates"], dtype=float)
    if (
        path["geometry"]["type"] != "LineString"
        or points.ndim != 2
        or len(points) < 2
        or points.shape[1] != 2
        or not np.isfinite(points).all()
        or (np.abs(points) > [180, 90]).any()
    ):
        raise ValueError("Invalid geometry")
    if (
        not math.isfinite(meters)
        or not math.isfinite(seconds)
        or min(meters, seconds) < 0
    ):
        raise ValueError("Invalid distance or duration")
    if meters < 0.001 or np.all(points == points[0]):
        raise NoRoute("The locations resolve to the same road point.")
    miles = (Decimal(str(meters)) / Decimal("1609.344")).quantize(Decimal("0.000001"))
    return Route(miles, points, round(seconds / 3600, 3))
