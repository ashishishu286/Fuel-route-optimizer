import json
import logging
from time import perf_counter

from django.core.cache import cache
from django.db import DatabaseError, OperationalError, connection
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET
from redis.exceptions import RedisError
from rest_framework.decorators import api_view, throttle_classes
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from .models import Station
from .serializers import RouteSerializer
from .services.optimizer import FuelGap
from .services.planning import TripResult, cached_plan, plan_trip
from .services.routing import NoRoute, RoutingUnavailable
from .services.stations import NoPrices
from .services.trip_cache import PRICE_VERSION_KEY, RoutingBusy

logger = logging.getLogger("fuel")


class ThrottleUnavailable(APIException):
    status_code = 503
    default_detail = "Request limit service unavailable. Try again later."


class RouteThrottle(AnonRateThrottle):
    """DRF checks throttles before the view's own Redis error handling."""

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except RedisError as exc:
            raise ThrottleUnavailable() from exc


@api_view(["POST"])
@throttle_classes([RouteThrottle])
def route(request):
    """Validate the input, plan the trip, then add HTTP-specific fields."""
    started = perf_counter()
    serializer = RouteSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    try:
        result = plan_trip(**serializer.validated_data)
    except FuelGap as gap:
        return Response(
            {
                "code": "fuel_gap",
                "detail": str(gap),
                "from_mile": float(gap.start),
                "to_mile": float(gap.end),
            },
            status=422,
        )
    except NoRoute as error:
        return Response({"code": "no_route", "detail": str(error)}, status=422)
    except RoutingBusy as error:
        return Response(
            {"code": "busy", "detail": str(error)},
            status=429,
            headers={"Retry-After": "1"},
        )
    except RoutingUnavailable as error:
        logger.warning(
            json.dumps(
                {"event": "routing_unavailable", "elapsed_ms": elapsed_ms(started)}
            )
        )
        return Response(
            {"code": "routing_unavailable", "detail": str(error)}, status=503
        )
    except (NoPrices, RedisError, OperationalError):
        return Response(
            {
                "code": "data_unavailable",
                "detail": "Station data or cache unavailable.",
            },
            status=503,
        )

    return route_response(request, result, started)


def elapsed_ms(started):
    return round((perf_counter() - started) * 1000, 2)


def route_response(request, result: TripResult, started):
    # Cache the plan alone. Host, mode link and timing belong to this request.
    path = reverse("route-map", kwargs={"plan_id": result.plan_id})
    mode = result.plan["optimization"]
    if mode == "balanced":
        path += "?optimization=balanced"

    metadata = {
        "cache_hit": result.cache_hit,
        "external_calls": result.external_calls,
        "time_ms": elapsed_ms(started),
    }
    event = {
        "event": "route",
        "optimization": mode,
        "cache_hit": result.cache_hit,
        "external_calls": result.external_calls,
        "elapsed_ms": metadata["time_ms"],
        "stops": result.plan["total_stops"],
    }
    logger.info(json.dumps(event))
    return Response(
        {
            "map_url": request.build_absolute_uri(path),
            "metadata": metadata,
            **result.plan,
        }
    )


@require_GET
def route_map(request, plan_id):
    mode = request.GET.get("optimization", "cheapest")
    if mode not in ("cheapest", "balanced"):
        return JsonResponse({"detail": "Use cheapest or balanced."}, status=400)
    try:
        data = cached_plan(plan_id, mode)
    except RedisError:
        return render(
            request,
            "planner/error.html",
            {"message": "Cache unavailable. Try again later."},
            status=503,
        )
    if data is None:
        return render(
            request,
            "planner/error.html",
            {"message": "Map expired or unknown. Submit the route again."},
            status=404,
        )
    return render(request, "planner/map.html", {"plan": data})


@require_GET
def health(request):
    """Readiness without an external routing request or secrets in responses."""
    checks = {}
    try:
        connection.ensure_connection()
        checks["postgresql"] = "ok" if Station.objects.exists() else "empty"
    except DatabaseError:
        checks["postgresql"] = "unavailable"
    try:
        cache.get(PRICE_VERSION_KEY)
        checks["redis"] = "ok"
    except RedisError:
        checks["redis"] = "unavailable"
    ready = all(value == "ok" for value in checks.values())
    return JsonResponse(
        {"status": "ok" if ready else "unavailable", **checks},
        status=200 if ready else 503,
    )
