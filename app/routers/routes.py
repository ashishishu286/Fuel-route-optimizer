"""Trip requests, quota and the two plans produced by one calculation."""

import json
import logging
from time import perf_counter

from fastapi import APIRouter, Request, Response
from redis.exceptions import RedisError
from sqlalchemy.exc import OperationalError
from starlette.concurrency import run_in_threadpool

from app.schemas import (
    BusyError,
    Detail,
    FuelGapError,
    InvalidTrip,
    NoRouteError,
    Plan,
    ServiceError,
    Trip,
    resolve_places,
)
from app.services import throttle, trip_cache
from app.services.optimizer import FuelGap
from app.services.planning import TripResult, plan_trip
from app.services.routing import NoRoute, RoutingUnavailable
from app.services.stations import NoPrices

from .http import accepts_json, check_body, route_json

router = APIRouter()
logger = logging.getLogger("fuel")
OPTIONS = {
    "name": "Route",
    "description": "Validate the input, plan the trip, then add HTTP-specific fields.",
    "renders": ["application/json"],
    "parses": ["application/json"],
}


async def check_request(request: Request) -> Response | None:
    """Perform quota checks before FastAPI reads the body, even on cache hits."""
    if request.query_params.get("format") not in ("json", "", None):
        return route_json({"detail": "Not found."}, 404)
    if not accepts_json(request):
        return route_json(
            {"detail": "Could not satisfy the request Accept header."}, 406
        )
    ip = request.client.host if request.client else ""
    try:
        wait = await run_in_threadpool(throttle.retry_after, ip)
    except RedisError:
        return route_json(
            {"detail": "Request limit service unavailable. Try again later."}, 503
        )
    if wait is not None:
        detail = "Request was throttled."
        if wait:
            unit = "second" if wait == 1 else "seconds"
            detail += f" Expected available in {wait} {unit}."
        return route_json({"detail": detail}, 429, retry=wait)
    if request.method == "OPTIONS":
        return route_json(OPTIONS)
    if request.method != "POST":
        return route_json({"detail": f'Method "{request.method}" not allowed.'}, 405)
    request.state.started = perf_counter()
    return await check_body(request)


@router.post(
    "/api/route/",
    summary="Calculate a route and compare two purchase plans",
    response_model=Plan,
    responses={
        400: {
            "model": dict[str, list[str]] | Detail,
            "description": "Invalid input or JSON",
        },
        404: {"model": Detail, "description": "Unsupported format"},
        405: {"model": Detail, "description": "Unsupported method"},
        406: {"model": Detail, "description": "JSON response not accepted"},
        415: {"model": Detail, "description": "JSON required"},
        422: {
            "model": FuelGapError | NoRouteError,
            "description": "Fuel gap or no driving route",
        },
        429: {
            "model": BusyError | Detail,
            "description": "Client limit or router busy",
            "headers": {
                "Retry-After": {
                    "schema": {"type": "integer"},
                    "description": "Seconds to wait",
                }
            },
        },
        503: {
            "model": ServiceError | Detail,
            "description": "Routing, station data or cache unavailable",
        },
    },
)
def route(request: Request, trip: Trip, response: Response) -> dict | Response:
    """Cheapest minimizes unrounded cost. Balanced seeks fewer purchases within the extra budget."""
    started = request.state.started
    try:
        result = plan_trip(**resolve_places(trip.model_dump()))
    except InvalidTrip as exc:
        return route_json(exc.errors, 400)
    except FuelGap as gap:
        return route_json(
            {
                "code": "fuel_gap",
                "detail": str(gap),
                "from_mile": float(gap.start),
                "to_mile": float(gap.end),
            },
            422,
        )
    except NoRoute as exc:
        return route_json({"code": "no_route", "detail": str(exc)}, 422)
    except trip_cache.RoutingBusy as exc:
        return route_json({"code": "busy", "detail": str(exc)}, 429, retry=1)
    except RoutingUnavailable as exc:
        logger.warning(
            json.dumps(
                {"event": "routing_unavailable", "elapsed_ms": elapsed_ms(started)}
            )
        )
        return route_json({"code": "routing_unavailable", "detail": str(exc)}, 503)
    except (NoPrices, RedisError, OperationalError):
        return route_json(
            {
                "code": "data_unavailable",
                "detail": "Station data or cache unavailable.",
            },
            503,
        )
    response.headers["Allow"] = "OPTIONS, POST"
    return route_response(request, result, started)


def elapsed_ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 2)


def route_response(request: Request, result: TripResult, started: float) -> dict:
    url = request.url_for("route-map", plan_id=result.plan_id)
    mode = result.plan["optimization"]
    if mode == "balanced":
        url = url.include_query_params(optimization=mode)
    metadata = {
        "cache_hit": result.cache_hit,
        "external_calls": result.external_calls,
        "time_ms": elapsed_ms(started),
    }
    logger.info(
        json.dumps(
            {
                "event": "route",
                "optimization": mode,
                "cache_hit": result.cache_hit,
                "external_calls": result.external_calls,
                "elapsed_ms": metadata["time_ms"],
                "stops": result.plan["total_stops"],
            }
        )
    )
    return {"map_url": str(url), "metadata": metadata, **result.plan}
