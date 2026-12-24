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
from .services.planning import RoutingBusy, cached_plan, plan_trip
from .services.routing import NoRoute, RoutingUnavailable
from .services.stations import NoPrices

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
    begin = perf_counter()
    serializer = RouteSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        plan_id, data, hit, calls = plan_trip(**serializer.validated_data)
    except FuelGap as exc:
        return Response(
            {
                "code": "fuel_gap",
                "detail": str(exc),
                "from_mile": float(exc.start),
                "to_mile": float(exc.end),
            },
            status=422,
        )
    except NoRoute as exc:
        return Response({"code": "no_route", "detail": str(exc)}, status=422)
    except RoutingBusy as exc:
        return Response(
            {"code": "busy", "detail": str(exc)},
            status=429,
            headers={"Retry-After": "1"},
        )
    except RoutingUnavailable as exc:
        logger.warning(
            json.dumps(
                {
                    "event": "routing_unavailable",
                    "elapsed_ms": round((perf_counter() - begin) * 1000, 2),
                }
            )
        )
        return Response({"code": "routing_unavailable", "detail": str(exc)}, status=503)
    except (NoPrices, RedisError, OperationalError):
        return Response(
            {
                "code": "data_unavailable",
                "detail": "Station data or cache unavailable.",
            },
            status=503,
        )
    url = reverse("route-map", kwargs={"plan_id": plan_id})
    if data["optimization"] == "balanced":
        url += "?optimization=balanced"
    elapsed = round((perf_counter() - begin) * 1000, 2)
    logger.info(
        json.dumps(
            {
                "event": "route",
                "optimization": data["optimization"],
                "cache_hit": hit,
                "external_calls": calls,
                "elapsed_ms": elapsed,
                "stops": data["total_stops"],
            }
        )
    )
    return Response(
        {
            "map_url": request.build_absolute_uri(url),
            "metadata": {
                "cache_hit": hit,
                "external_calls": calls,
                "time_ms": elapsed,
            },
            **data,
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
        cache.get("prices-version")
        checks["redis"] = "ok"
    except RedisError:
        checks["redis"] = "unavailable"
    ready = all(value == "ok" for value in checks.values())
    return JsonResponse(
        {"status": "ok" if ready else "unavailable", **checks},
        status=200 if ready else 503,
    )
