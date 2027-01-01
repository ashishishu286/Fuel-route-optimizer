"""Replay the fixed API fixtures. Each group starts isolated, then keeps state."""

import json
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import pytest
import redis
import requests
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from app import config
from app.database import SessionLocal
from app.main import app
from app.models import Station
from app.services import routing, throttle, trip_cache
from app.services.places import resolve
from app.services.trip_cache import cache, key
from scripts.load_fuel_data import load_fuel_data
from tests.conftest import count_queries

ROOT = Path(__file__).parent / "golden"


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


INPUTS = read("inputs.json")
DEFAULTS = INPUTS["defaults"]
OSRM = read("osrm.json")


def prepare(group, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_HOSTS", ("localhost", "127.0.0.1"))
    monkeypatch.setattr(config, "OSRM_BASE_URL", DEFAULTS["osrm_base"])
    monkeypatch.setattr(config, "OSRM_USER_AGENT", DEFAULTS["user_agent"])
    monkeypatch.setattr(
        config, "API_THROTTLE_RATE", group.get("rate", DEFAULTS["rate"])
    )
    label = group["station_set"]
    if label == "supplied":
        load_fuel_data(bootstrap=True)
    else:
        with SessionLocal.begin() as db:
            for row in INPUTS["station_sets"][label]:
                db.add(Station(**{**row, "price": Decimal(row["price"])}))
    cache.set(key("prices-version"), DEFAULTS["price_version"])


def before_request(step, maps, tmp_path, monkeypatch):
    ops = step.get("before", {})
    if "expire_plan" in ops:
        plan_id = maps[ops["expire_plan"]].split("/")[-3]
        assert cache.delete(key("plan:" + plan_id))
    if "import_csv" in ops:
        path = tmp_path / "replacement.csv"
        path.write_text(INPUTS["csv"][ops["import_csv"]], encoding="utf-8")
        version = UUID(DEFAULTS["replacement_version"])
        monkeypatch.setattr(trip_cache, "uuid4", lambda: version)
        load_fuel_data(file=path)
        assert trip_cache.price_version() == version.hex
    if ops.get("bootstrap"):
        load_fuel_data(bootstrap=True)
    if ops.get("clear_slot") or ops.get("clear_road_and_slot"):
        cache.delete(key("osrm-slot"))
    if any(name in ops for name in ("lock_road", "lock_slot", "clear_road_and_slot")):
        data = step["request"]["json"]
        coords = [resolve(data[k]).coords for k in ("start", "finish")]
        road = "route:" + trip_cache.fingerprint(config.OSRM_BASE_URL, *coords)
        if ops.get("clear_road_and_slot"):
            cache.delete(key(road))
        if ops.get("lock_road"):
            cache.set(key("pending:" + road), 1, ex=50)
        if ops.get("lock_slot"):
            cache.delete(key("pending:" + road))
            cache.set(key("osrm-slot"), 1, ex=5)


def fixed_osrm(step, calls):
    def get(url, **kwargs):
        calls.append({"url": url, **kwargs})
        spec = OSRM[step["osrm"]]
        if "exception" in spec:
            raise getattr(requests.exceptions, spec["exception"])("offline test")
        response = requests.Response()
        response.status_code = spec["status"]
        response.url = url
        response.headers["Content-Type"] = "application/json"
        response.encoding = "utf-8"
        content = json.dumps(spec["json"]) if "json" in spec else spec["text"]
        response._content = content.encode()
        return response

    return get


@contextmanager
def failures(fault, db, monkeypatch):
    def fail_cache(*args, **kwargs):
        raise redis.ConnectionError("Test cache failure")

    def fail_db(*args):
        raise OperationalError("Test database failure", None, None)

    if fault in ("redis_get", "both"):
        monkeypatch.setattr(cache, "get", fail_cache)
    if fault == "price_version":
        monkeypatch.setattr(trip_cache, "price_version", fail_cache)
    if fault not in ("postgres", "both"):
        yield
        return
    event.listen(db, "before_cursor_execute", fail_db)
    try:
        yield
    finally:
        event.remove(db, "before_cursor_execute", fail_db)


def send(request, maps):
    path = request["path"]
    if path.startswith("@"):
        path = maps[path[1:]]
    if "json" in request:
        raw = json.dumps(
            request["json"], ensure_ascii=False, separators=(",", ":")
        ).encode()
    elif "repeat_space" in request:
        raw = b" " * request["repeat_space"]
    else:
        raw = request.get("text", "").encode()
    headers = dict(request.get("headers", {}))
    if raw and request.get("content_type", "application/json"):
        headers["Content-Type"] = request.get("content_type", "application/json")
    host = request.get("host", DEFAULTS["host"])
    ip = request.get("ip", DEFAULTS["ip"])
    client = TestClient(
        app, base_url="http://" + host, client=(ip, 50000), follow_redirects=False
    )
    try:
        return client.request(request["method"], path, headers=headers, content=raw)
    finally:
        client.close()


MISSING_FIELDS = {
    "start": ["This field is required."],
    "finish": ["This field is required."],
}


def check_response(name, response, expected, maps):
    assert response.status_code == expected["status"], (name, response.text[:250])
    # Only these headers carry client actions. Ignore transport and rendering details.
    for header in ("Retry-After", "Location"):
        if header in expected["headers"]:
            assert response.headers[header] == expected["headers"][header], name

    if name == "query_too_many":
        assert response.json() == MISSING_FIELDS
        return
    if name == "schema":
        assert response.json() == app.openapi()
        return
    if expected["body_kind"] != "json":
        assert response.text == expected["body"], name
        return
    actual = response.json()
    baseline = expected["body"]
    if "map_url" in baseline:
        link = urlsplit(actual["map_url"])
        maps[name] = link.path + ("?" + link.query if link.query else "")
        measured = actual["metadata"].pop("time_ms")
        assert type(measured) is float and measured >= 0
        baseline = {**baseline, "metadata": baseline["metadata"].copy()}
        baseline["metadata"].pop("time_ms")
    # Fixed hosts, IDs, order of purchases, all fields and numeric values must agree.
    assert actual == baseline, name


@pytest.mark.parametrize("group", INPUTS["groups"], ids=lambda group: group["name"])
def test_api_contract(group, db, isolated_cache, tmp_path, monkeypatch):
    prepare(group, monkeypatch)
    maps = {}
    reference = read("responses/" + group["name"] + ".json")
    assert list(reference) == [step["id"] for step in group["steps"]]
    for step in group["steps"]:
        name = step["id"]
        expected = reference[name]
        calls = []
        with monkeypatch.context() as patch:
            before_request(step, maps, tmp_path, patch)
            now = step.get("now", DEFAULTS["now"])
            patch.setattr(throttle, "time", lambda now=now: now)
            patch.setattr(routing.requests, "get", fixed_osrm(step, calls))
            with count_queries(db) as queries, failures(step.get("fault"), db, patch):
                response = send(step["request"], maps)
        check_response(name, response, expected, maps)
        assert len(queries) == expected["sql_count"], name
        assert json.loads(json.dumps(calls)) == expected["osrm_calls"], name
        assert cache.get(key("prices-version")).decode() == expected["price_version"], (
            name
        )


def test_generated_schema_preserves_the_public_fields():
    original = read("responses/20_routes_and_maps.json")["schema"]["body"]
    spec = app.openapi()
    assert spec["openapi"].startswith("3.1.")
    assert spec["paths"].keys() == original["paths"].keys()
    models = spec["components"]["schemas"]
    for name, previous in original["components"]["schemas"].items():
        assert models[name]["properties"].keys() == previous["properties"].keys()
        assert set(models[name]["required"]) == set(previous["required"])
    post = spec["paths"]["/api/route/"]["post"]
    assert post["requestBody"]["content"]["application/json"]["schema"][
        "$ref"
    ].endswith("/Trip")
    assert models["Trip"]["additionalProperties"] is False
    for field in ("mpg", "max_extra_cost"):
        schema = models["Trip"]["properties"][field]
        numeric = next(item for item in schema["anyOf"] if item["type"] == "number")
        old = original["components"]["schemas"]["Trip"]["properties"][field]
        for limit in ("minimum", "maximum", "multipleOf"):
            assert numeric[limit] == old[limit]
        assert Decimal(schema["default"]) == old["default"]
    assert {"200", "400", "404", "405", "406", "415", "422", "429", "503"} <= post[
        "responses"
    ].keys()
    errors = post["responses"]["422"]["content"]["application/json"]["schema"]["anyOf"]
    assert {m["$ref"].split("/")[-1] for m in errors} == {
        "NoRouteError",
        "FuelGapError",
    }
    assert "HTTPValidationError" not in models


@pytest.mark.parametrize("case", read("transport.json"), ids=["plain-json", "utf8"])
def test_long_query_uses_normal_body_validation(case, isolated_cache):
    result = send(case["request"], {})
    assert result.status_code == 400
    assert result.json() == MISSING_FIELDS
