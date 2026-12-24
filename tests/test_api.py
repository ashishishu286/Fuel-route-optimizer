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
    Station.objects.update(longitude=-75, latitude=40)
    Station.objects.create(pk=6, latitude=35, longitude=-101, price=Decimal("4.775"))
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
        {**TRIP, "finish": "Chicago, IL"},
        {**TRIP, "finish": "41.85003,-87.65005"},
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
