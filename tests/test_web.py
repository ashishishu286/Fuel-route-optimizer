"""Behavior specific to the FastAPI web layer."""

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import app

SAME = {"start": "Chicago, IL", "finish": "Chicago, IL"}


@pytest.fixture
def web(isolated_cache):
    with TestClient(app, base_url="http://localhost:8000") as client:
        yield client


@pytest.mark.parametrize(
    "content_type", ["application/json", "application/json; charset=utf-8"]
)
def test_valid_trip_ignores_many_query_fields(web, content_type):
    path = "/api/route/?" + "&".join(["a=b"] * 1001)
    response = web.post(path, json=SAME, headers={"Content-Type": content_type})
    assert response.status_code == 200
    assert response.json()["total_cost"] == 0


@pytest.mark.parametrize(
    "accept",
    [
        "application/json; indent=3",
        "application/json; extension=" + "x" * 300,
        "text/html," * 900 + "application/json",
    ],
    ids=["ignore-indent", "long-parameter", "json-after-many-media-types"],
)
def test_json_accept_parameters_do_not_change_the_response(web, accept):
    result = web.post("/api/route/", json=SAME, headers={"Accept": accept})
    assert result.status_code == 200
    assert result.json()["stops"] == []
    assert "\n" not in result.text


def test_static_assets_and_byte_ranges(web):
    root = config.BASE_DIR / "public"
    for asset in root.rglob("*"):
        if not asset.is_file():
            continue
        path = "/" + asset.relative_to(root).as_posix()
        expected = asset.read_bytes()
        response = web.get(path)
        assert response.status_code == 200, path
        assert response.content == expected, path
        part = web.get(path, headers={"Range": "bytes=2-7"})
        assert part.status_code == 206 and part.content == expected[2:8], path
        unchanged = web.get(path, headers={"If-None-Match": response.headers["etag"]})
        assert unchanged.status_code == 304 and not unchanged.content, path
