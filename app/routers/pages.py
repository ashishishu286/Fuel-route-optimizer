"""The web pages, published API contract and readiness probe."""

import html
import json
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from fastapi import APIRouter, Path, Request, Response
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import BASE_DIR
from app.database import SessionLocal
from app.models import Station
from app.schemas import Detail, Health, Mode
from app.services import trip_cache
from app.services.planning import cached_plan

router = APIRouter()


def floatformat(value: float, places: int | str) -> str:
    """Display values with half-up rounding and optional thousands separators."""
    number = Decimal(str(value))
    digits = int(str(places).removesuffix("g"))
    if digits < 0 and number == int(number):
        return str(int(number))
    rounded = number.quantize(Decimal(1).scaleb(-abs(digits)), rounding=ROUND_HALF_UP)
    return format(rounded, ",f" if str(places).endswith("g") else "f")


def script_json(plan: dict) -> Markup:
    # Untrusted station text must never terminate the application/json script.
    escaped = json.dumps(plan).translate({60: r"\u003C", 62: r"\u003E", 38: r"\u0026"})
    return Markup(escaped)


def escape_text(value: object) -> object:
    if isinstance(value, str) and not isinstance(value, Markup):
        return Markup(html.escape(value))
    return value


templates = Environment(
    loader=FileSystemLoader(BASE_DIR / "app/templates"),
    autoescape=True,
    keep_trailing_newline=True,
    finalize=escape_text,
)
templates.filters.update(
    floatformat=floatformat,
    pluralize=lambda n: "" if n == 1 else "s",
    capfirst=lambda text: text[:1].upper() + text[1:],
    script_json=script_json,
)


@router.api_route("/", methods=["GET", "HEAD", "OPTIONS"], include_in_schema=False)
@router.api_route(
    "/api/docs/", methods=["GET", "HEAD", "OPTIONS"], include_in_schema=False
)
def page(request: Request) -> HTMLResponse:
    if request.method == "OPTIONS":
        return HTMLResponse("", headers={"Allow": "GET, HEAD, OPTIONS"})
    name = "home" if request.url.path == "/" else "docs"
    return HTMLResponse(templates.get_template(name + ".html").render())


@router.get(
    "/api/health/",
    response_model=Health,
    responses={503: {"model": Health}},
    summary="Check the station table and Redis",
)
def health(response: Response) -> Health:
    try:
        with SessionLocal() as db:
            present = db.scalar(select(Station.opis_id).limit(1)) is not None
        postgres = "ok" if present else "empty"
    except SQLAlchemyError:
        postgres = "unavailable"
    try:
        # A missing version key is fine. Only connectivity matters here.
        trip_cache.cache.get(trip_cache.key(trip_cache.PRICE_VERSION_KEY))
        redis = "ok"
    except RedisError:
        redis = "unavailable"
    ready = postgres == redis == "ok"
    if not ready:
        response.status_code = 503
    return Health(
        status="ok" if ready else "unavailable", postgresql=postgres, redis=redis
    )


@router.get(
    "/api/route/{plan_id}/map/",
    name="route-map",
    response_class=HTMLResponse,
    summary="Open a cached itinerary",
    responses={
        400: {
            "description": "Unknown optimization mode",
            "content": {"application/json": {"schema": Detail.model_json_schema()}},
        },
        404: {"description": "Unknown or expired map"},
        503: {"description": "Cache unavailable"},
        "4XX": {"description": "Other client errors"},
    },
)
def route_map(
    plan_id: Annotated[str, Path(pattern="^[0-9a-f]{64}$")],
    optimization: Mode = "cheapest",
) -> HTMLResponse:
    try:
        plan = cached_plan(plan_id, optimization)
    except RedisError:
        return map_error(503, "Cache unavailable. Try again later.")
    if plan is None:
        return map_error(404, "Map expired or unknown. Submit the route again.")
    return HTMLResponse(templates.get_template("map.html").render(plan=plan))


def map_error(status: int, message: str) -> HTMLResponse:
    return HTMLResponse(
        templates.get_template("error.html").render(message=message), status
    )
