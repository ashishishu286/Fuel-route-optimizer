"""FastAPI application and the HTTP rules shared by the pages and API."""

import logging
import re
import sys
from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import config
from .database import engine
from .routers import pages, routes
from .routers.http import error_page, validation_error
from .services.places import cities
from .services.trip_cache import cache

logger = logging.getLogger("fuel")
logger.setLevel(logging.INFO)
logger.propagate = False
logger.addHandler(logging.StreamHandler(sys.stdout))

MAP = re.compile(r"/api/route/[a-f0-9]{64}/map/")
SLASH_PATHS = {"/api/docs", "/api/schema", "/api/health", "/api/route"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    cities()
    yield
    cache.close()
    engine.dispose()


app = FastAPI(
    title="Fuel Route",
    version="2.2.0",
    description="Compare fuel purchases on a US driving route. Prices are a snapshot and locations are city estimates.",
    lifespan=lifespan,
    redirect_slashes=False,
    openapi_url="/api/schema/",
    docs_url=None,
    redoc_url=None,
)

app.add_exception_handler(RequestValidationError, validation_error)
app.include_router(routes.router)
app.include_router(pages.router)

public = config.BASE_DIR / "public"
for folder in ("leaflet", "swagger"):
    app.mount(f"/{folder}", StaticFiles(directory=public / folder), name=folder)
app.add_route("/home.css", StaticFiles(directory=public), methods=["GET", "HEAD"])


def valid_host(value: str) -> bool:
    match = re.fullmatch(r"([a-z0-9.-]+|\[[a-f0-9.:]+\])(?::[0-9]+)?", value.lower())
    if not match:
        return False
    host = match[1].removesuffix(".")
    for allowed in config.ALLOWED_HOSTS:
        if allowed in ("*", host) or (
            allowed.startswith(".") and (host.endswith(allowed) or host == allowed[1:])
        ):
            return True
    return False


@app.middleware("http")
async def http_rules(request: Request, call_next: Callable) -> Response:
    path = request.scope["path"]
    if not valid_host(request.headers.get("host", "")):
        return error_page(400)
    if path in SLASH_PATHS or MAP.fullmatch(path + "/"):
        query = request.url.query
        location = path + "/" + ("?" + query if query else "")
        return RedirectResponse(location, status_code=301)

    # The read-only API endpoints only support GET, including the schema.
    if (
        path in ("/api/schema/", "/api/health/") or MAP.fullmatch(path)
    ) and request.method != "GET":
        return HTMLResponse("", 405, headers={"Allow": "GET"})
    if path == "/api/route/":
        rejection = await routes.check_request(request)
        if rejection is not None:
            return rejection
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    return response


@app.exception_handler(404)
def missing(request: Request, exc: HTTPException) -> Response:
    return error_page(404)


@app.exception_handler(405)
def wrong_method(request: Request, exc: HTTPException) -> Response:
    allow = "GET, HEAD, OPTIONS" if request.url.path in ("/", "/api/docs/") else "GET"
    return HTMLResponse("", 405, headers={"Allow": allow})
