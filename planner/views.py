from time import perf_counter

from django.db import OperationalError
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET
from redis.exceptions import RedisError
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .serializers import RouteSerializer
from .services.optimizer import FuelGap
from .services.planning import RoutingBusy, cached_plan, plan_trip
from .services.routing import NoRoute, RoutingUnavailable
from .services.stations import NoPrices


@api_view(["POST"])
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
    return Response(
        {
            "map_url": request.build_absolute_uri(url),
            "metadata": {
                "cache_hit": hit,
                "external_calls": calls,
                "time_ms": round((perf_counter() - begin) * 1000, 2),
            },
            **data,
        }
    )


@require_GET
def route_map(request, plan_id):
    try:
        data = cached_plan(plan_id)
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
