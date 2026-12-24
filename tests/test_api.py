from decimal import Decimal
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest
import requests
from django.core.cache import cache, caches
from redis.exceptions import ConnectionError as CacheError
from rest_framework.test import APIClient

from planner.models import Station
from planner.services import routing

pytestmark = pytest.mark.usefixtures("isolated_cache")

TRIP = {"start": "Chicago, IL", "finish": "Milwaukee, WI"}
URL = "/api/route/"


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def osrm(monkeypatch):
    response = Mock(status_code=200)
    response.json.return_value = {
        "code": "Ok",
        "routes": [
            {
                "distance": 160934.4,
                "duration": 7200,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [-87.65, 41.85],
                        [-87.65, 41.85],
                        [-87.75, 42.5],
                        [-87.91, 43.04],
                    ],
                },
            }
        ],
    }
    get = Mock(return_value=response)
    monkeypatch.setattr(routing.requests, "get", get)
    return get


@pytest.fixture
def origin(db):
    return Station.objects.create(
        pk=5,
        name="A&B",
        address="I-55",
        city="Chicago",
        state="IL",
        price=Decimal("3.225"),
        latitude=41.85,
        longitude=-87.65,
    )


def test_new_repeat_map_expiry_and_price_change(
    client, origin, osrm, django_assert_num_queries
):
    with django_assert_num_queries(1):
        first = client.post(URL, TRIP, format="json")
    assert first.status_code == 200, first.content
    p = first.json()
    assert p["metadata"]["external_calls"] == 1 and not p["metadata"]["cache_hit"]
    assert (
        p["distance_miles"] == 100
        and p["total_gallons"] == 10
        and p["total_cost"] == 32.25
    )
    assert p["route_geojson"]["type"] == "LineString" and len(p["stops"]) == 1
    assert not p["stops"][0]["estimated_price"]
    assert "/route/v1/driving/-87.65005,41.85003;" in osrm.call_args.args[0]
    assert osrm.call_args.kwargs["allow_redirects"] is False
    assert osrm.call_args.kwargs["params"]["overview"] == "full"
    assert osrm.call_args.kwargs["timeout"]
    osrm.assert_called_once()
    path = urlsplit(p["map_url"]).path
    with django_assert_num_queries(0):
        repeat = client.post(
            URL, {**TRIP, "start": " chicago, il "}, format="json"
        ).json()
        assert (
            repeat["metadata"]["cache_hit"]
            and repeat["metadata"]["external_calls"] == 0
        )
        assert repeat["map_url"] == p["map_url"]
        page = client.get(path)
        assert page.status_code == 200 and b"A&amp;B" in page.content
        assert b"tile.openstreetmap.org" in page.content
        cache.delete("plan:" + path.split("/")[-3])
        assert client.get(path).status_code == 404
    Station.objects.filter(pk=5).update(price=4)
    revised = client.post(URL, TRIP, format="json").json()
    assert revised["total_cost"] == 40 and revised["metadata"]["external_calls"] == 0
    cache.set("prices-version", "new-snapshot")
    assert client.post(URL, TRIP, format="json").json()["map_url"] != p["map_url"]
    osrm.assert_called_once()


def test_no_origin_uses_explicit_average(
    client, osrm, origin, django_assert_num_queries
):
    Station.objects.update(longitude=-75, latitude=40, state="PA")
    Station.objects.create(
        pk=6, latitude=35, longitude=-101, state="TX", price=Decimal("4.775")
    )
    with django_assert_num_queries(2):
        r = client.post(URL, TRIP, format="json").json()
    assert r["total_cost"] == 40 and r["stops"][0]["estimated_price"]
    assert r["stops"][0]["station_id"] is None and "mean US" in r["assumptions"][-1]


def test_infeasible_gap(client, origin, osrm):
    osrm.return_value.json.return_value["routes"][0]["distance"] = 1609344
    r = client.post(URL, TRIP, format="json")
    assert r.status_code == 422 and r.json()["code"] == "fuel_gap"
    assert r.json()["from_mile"] == 0 and r.json()["to_mile"] == 1000


@pytest.mark.django_db
def test_empty_table(client, osrm):
    assert client.post(URL, TRIP, format="json").status_code == 503


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"start": "Orlando, FL"},
        {**TRIP, "optimization": "bad"},
        {**TRIP, "range_miles": -4},
        {**TRIP, "start": "Toronto, ON"},
        {**TRIP, "start": "NowhereUnknown, TX"},
        {**TRIP, "start": "43.65,-79.38"},
        {**TRIP, "start": "x" * 121},
        {**TRIP, "finish": None},
        {**TRIP, "finish": []},
    ],
)
def test_invalid_never_routes(client, osrm, data):
    assert client.post(URL, data, format="json").status_code == 400
    osrm.assert_not_called()


@pytest.mark.parametrize("code", ["NoRoute", "NoSegment"])
def test_no_route(client, osrm, code):
    osrm.return_value.status_code = 400
    osrm.return_value.json.return_value = {"code": code}
    r = client.post(URL, TRIP, format="json")
    assert r.status_code == 422 and r.json()["code"] == "no_route"


@pytest.mark.parametrize(
    "failure", [requests.Timeout(), requests.ConnectionError(), None]
)
def test_unavailable(client, osrm, failure):
    osrm.side_effect = failure
    osrm.return_value.status_code = 502
    assert client.post(URL, TRIP, format="json").status_code == 503
    osrm.assert_called_once()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"code": "Ok", "routes": []},
        {
            "code": "Ok",
            "routes": [
                {
                    "distance": 400,
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[0, 0], [400, 3]],
                    },
                }
            ],
        },
    ],
)
def test_malformed_upstream(client, osrm, body):
    osrm.return_value.json.return_value = body
    assert client.post(URL, TRIP, format="json").status_code == 503


def test_demo_rate_limit_and_cache_failure(client, osrm, monkeypatch):
    cache.set("osrm-slot", 1, timeout=5)
    r = client.post(URL, TRIP, format="json")
    assert r.status_code == 429 and r["Retry-After"] == "1"
    monkeypatch.setattr(caches["default"], "get_or_set", Mock(side_effect=CacheError()))
    assert client.post(URL, TRIP, format="json").status_code == 503
    osrm.assert_not_called()


def test_map_escapes_station_html(client, origin, osrm):
    Station.objects.update(name="</script><script>bad()</script>")
    url = client.post(URL, TRIP, format="json").json()["map_url"]
    page = client.get(urlsplit(url).path)
    assert b"<script>bad()" not in page.content
    assert b"\\u003C/script" in page.content


def test_inflight_route_blocks_concurrent_miss(client, osrm, settings):
    from planner.services.places import resolve
    from planner.services.planning import fingerprint

    key = fingerprint(
        settings.OSRM_BASE_URL,
        resolve(TRIP["start"]).coords,
        resolve(TRIP["finish"]).coords,
    )
    cache.set("pending:route:" + key, 1, timeout=5)
    assert client.post(URL, TRIP, format="json").status_code == 429
    osrm.assert_not_called()


def test_distinct_inputs_snap_to_same_point(client, osrm):
    osrm.return_value.json.return_value["routes"][0]["distance"] = 0
    assert client.post(URL, TRIP, format="json").status_code == 422


def test_request_methods_and_unknown_map(client, osrm):
    assert client.get(URL).status_code == 405
    assert client.get(URL + "a" * 64 + "/map/").status_code == 404
    assert client.post(URL, "bad", content_type="text/plain").status_code == 415
    osrm.assert_not_called()


@pytest.mark.parametrize("finish", ["Chicago, IL", "41.85003,-87.65005"])
def test_same_location_returns_point_and_free_trip(client, osrm, finish):
    data = {**TRIP, "finish": finish}
    r = client.post(URL, data, format="json")
    assert r.status_code == 200
    p = r.json()
    assert (
        p["total_cost"]
        == p["total_gallons"]
        == p["distance_miles"]
        == p["total_stops"]
        == p["duration_hours"]
        == 0
    )
    assert p["stops"] == [] and p["route_geojson"]["type"] == "Point"
    assert client.get(p["map_url"]).status_code == 200
    assert client.post(URL, data, format="json").json()["metadata"]["cache_hit"]
    osrm.assert_not_called()


@pytest.mark.parametrize(
    ("lng", "source", "price"), [(-88.15, "nearby", 3.225), (-89.5, "state", 3.225)]
)
def test_price_fallback_tiers(
    lng, source, price, origin, osrm, client, django_assert_num_queries
):
    Station.objects.update(longitude=lng, latitude=41.85)
    Station.objects.create(
        pk=6, latitude=33, longitude=-97, state="TX", price=Decimal("5.00")
    )
    with django_assert_num_queries(2):
        r = client.post(URL, TRIP, format="json").json()
    first = r["stops"][0]
    assert first["estimated_price"] and not first["lowest_price"]
    assert first["price_source"] == source and first["price_per_gallon"] == price
    assert first["station_id"] is None and first["miles_off_route"] is None


@pytest.mark.parametrize(
    "invalid",
    [
        {"mpg": 0},
        {"mpg": 101},
        {"range_miles": 49},
        {"max_extra_cost": -1},
        {"max_extra_cost": "3.141"},
        {"max_extra_cost": 1001},
        {"mpgg": 15},
    ],
)
def test_bad_options(client, osrm, invalid):
    assert client.post(URL, {**TRIP, **invalid}, format="json").status_code == 400
    osrm.assert_not_called()


def test_mode_budget_vehicle_cache_and_tank(
    client, origin, osrm, django_assert_num_queries
):
    Station.objects.create(
        pk=6,
        latitude=42.5,
        longitude=-87.75,
        city="Other",
        state="IL",
        price=Decimal("3.00"),
    )
    cheap = client.post(URL, TRIP, format="json").json()
    assert cheap["duration_hours"] == 2 and cheap["tank_capacity_gallons"] == 50
    assert cheap["optimization"] == "cheapest" and cheap["total_stops"] == 2
    assert (
        cheap["stops"][1]["lowest_price"] and cheap["stops"][1]["arrival_gallons"] == 0
    )
    assert cheap["stops"][1]["miles_off_route"] == 0
    with django_assert_num_queries(0):
        bal = client.post(
            URL, {**TRIP, "optimization": "balanced"}, format="json"
        ).json()
        assert bal["metadata"]["cache_hit"] and bal["total_stops"] == 1
        assert bal["total_cost"] <= cheap["total_cost"] + 3
        assert (
            bal["stops"][0]["departure_gallons"] == 10
            and bal["stops"][0]["miles_to_next_stop"] == 100
        )
        assert bal["comparison"]["stops_saved"] == 1
        assert "optimization=balanced" in bal["map_url"]
        assert client.get(bal["map_url"]).status_code == 200
        assert client.get(cheap["map_url"] + "?optimization=bad").status_code == 400
    tight = client.post(
        URL, {**TRIP, "optimization": "balanced", "max_extra_cost": 0}, format="json"
    ).json()
    assert tight["total_cost"] == cheap["total_cost"] and tight["total_stops"] == 2
    fast = client.post(
        URL, {**TRIP, "range_miles": 600, "mpg": 20}, format="json"
    ).json()
    assert fast["total_gallons"] == 5 and fast["tank_capacity_gallons"] == 30
    assert (
        fast["metadata"]["external_calls"] == 0 and fast["map_url"] != cheap["map_url"]
    )
    osrm.assert_called_once()


def test_health_dependency_failures(client, db, osrm, monkeypatch):
    url = "/api/health/"
    assert client.get(url).status_code == 503
    Station.objects.create(
        pk=1, latitude=35, longitude=-97, state="OK", price=Decimal(3)
    )
    assert client.get(url).json() == {"status": "ok", "postgresql": "ok", "redis": "ok"}
    monkeypatch.setattr(caches["default"], "get", Mock(side_effect=CacheError()))
    assert client.get(url).json()["redis"] == "unavailable"
    osrm.assert_not_called()


def test_user_interface_and_docs(client, osrm):
    assert b'id="trip"' in client.get("/").content
    assert b"/swagger/swagger-ui-bundle.js" in client.get("/api/docs/").content
    for url in (
        "/home.css",
        "/swagger/swagger-ui-bundle.js",
        "/swagger/swagger-ui.css",
        "/leaflet/leaflet.js",
    ):
        response = client.get(url)
        assert response.status_code == 200, url
        response.close()
    spec = client.get("/api/schema/").json()
    assert "post" in spec["paths"][URL]
    assert spec["components"]["schemas"]["Trip"]["required"] == ["start", "finish"]
    osrm.assert_not_called()


def test_schema_matches_response(client, origin, osrm):
    schemas = client.get("/api/schema/").json()["components"]["schemas"]
    example = schemas["Trip"]["example"]
    data = client.post(URL, {**example, **TRIP}, format="json").json()
    assert set(data) == set(schemas["Plan"]["properties"])
    assert set(data["stops"][0]) == set(schemas["Stop"]["properties"])


def test_zero_and_fallback_map_text(client, origin, osrm):
    same = client.post(URL, {**TRIP, "finish": TRIP["start"]}, format="json").json()
    assert b"No fuel required" in client.get(same["map_url"]).content
    Station.objects.update(longitude=-90)
    data = client.post(URL, TRIP, format="json").json()
    page = client.get(data["map_url"]).content
    assert b"mean price in IL" in page and b"State average" in page
    assert b"optimization=balanced" in page and b"optimization=cheapest" in page
    osrm.assert_called_once()


def test_client_quota_counts_hits_separates_ips_and_ignores_forwarded_for(
    client, osrm, monkeypatch
):
    from planner.views import RouteThrottle

    monkeypatch.setitem(RouteThrottle.THROTTLE_RATES, "anon", "2/min")
    same = {**TRIP, "finish": TRIP["start"]}
    for _ in range(2):
        assert client.post(URL, same, format="json").status_code == 200
    blocked = client.post(URL, same, format="json", HTTP_X_FORWARDED_FOR="192.0.2.5")
    assert blocked.status_code == 429 and int(blocked["Retry-After"]) > 0
    assert (
        client.post(URL, same, format="json", REMOTE_ADDR="192.0.2.6").status_code
        == 200
    )
    osrm.assert_not_called()


def test_client_quota_cache_failure_returns_503(client, osrm, monkeypatch):
    monkeypatch.setattr(caches["default"], "get", Mock(side_effect=CacheError()))
    assert client.post(URL, TRIP, format="json").status_code == 503
    osrm.assert_not_called()
