"""Translate invalid requests to the public API's 400 and 415 responses."""

import codecs
import json
from email.message import Message

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse

from app.schemas import InvalidTrip, field_messages, resolve_places

MAX_BODY = 2_621_440


def error_page(status: int) -> HTMLResponse:
    title = "Not Found" if status == 404 else "Bad Request (400)"
    message = (
        "The requested resource was not found on this server." if status == 404 else ""
    )
    return HTMLResponse(
        f"""
<!doctype html>
<html lang="en">
<head>
  <title>{title}</title>
</head>
<body>
  <h1>{title}</h1><p>{message}</p>
</body>
</html>
""",
        status_code=status,
    )


def route_json(data: dict, status: int = 200, retry: int | None = None) -> JSONResponse:
    headers = {"Allow": "OPTIONS, POST"}
    if retry:
        headers["Retry-After"] = str(retry)
    return JSONResponse(data, status, headers=headers)


def accepts_json(request: Request) -> bool:
    for entry in request.headers.get("accept", "*/*").split(","):
        if entry.partition(";")[0].strip().lower() in (
            "*/*",
            "application/*",
            "application/json",
        ):
            return True
    return False


def reject_constant(value: str) -> None:
    raise ValueError(f"Out of range float values are not JSON compliant: {value!r}")


async def check_body(request: Request) -> Response | None:
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_BODY:
        return error_page(400)
    raw = await request.body()
    if len(raw) > MAX_BODY:
        return error_page(400)
    if not raw:
        return route_json(
            {
                "start": ["This field is required."],
                "finish": ["This field is required."],
            },
            400,
        )
    media = request.headers.get("content-type", "")
    if (
        len(media) > 256
        or media.partition(";")[0].strip().lower() != "application/json"
    ):
        return route_json(
            {"detail": f'Unsupported media type "{media}" in request.'}, 415
        )
    message = Message()
    message["Content-Type"] = media
    encoding = message.get_param("charset", "utf-8")
    try:
        codecs.lookup(encoding)
    except (LookupError, TypeError):
        encoding = "utf-8"
    try:
        "".encode(encoding)
    except (LookupError, UnicodeError):
        return route_json(
            {
                "detail": f'Unsupported charset "{encoding}" in request Content-Type header.'
            },
            400,
        )

    # Python's JSON decoder accepts NaN and Infinity. Reject those tokens without
    # rejecting legitimate strings containing the same words.
    if b"NaN" in raw or b"Infinity" in raw:
        try:
            json.loads(raw, parse_constant=reject_constant)
        except ValueError as exc:
            return route_json({"detail": f"JSON parse error - {exc}"}, 400)
    return None


def validation_error(request: Request, exc: RequestValidationError) -> Response:
    errors = exc.errors()
    if request.url.path != "/api/route/":
        if any(error["loc"][0] == "path" for error in errors):
            return error_page(404)
        return JSONResponse({"detail": "Use cheapest or balanced."}, 400)
    if errors[0]["type"] == "json_invalid":
        return route_json({"detail": f"JSON parse error - {exc.__cause__}"}, 400)
    if not isinstance(exc.body, dict):
        message = (
            "No data provided"
            if exc.body is None
            else (
                f"Invalid data. Expected a dictionary, but got {type(exc.body).__name__}."
            )
        )
        return route_json({"non_field_errors": [message]}, 400)

    # Scalar errors have priority. Unknown keys and invalid cities are reported together.
    fields = {
        e["loc"][-1]: field_messages(e)
        for e in errors
        if e["type"] != "extra_forbidden"
    }
    if not fields:
        try:
            resolve_places(exc.body.copy(), [e["loc"][-1] for e in errors])
        except InvalidTrip as invalid:
            fields = invalid.errors
    return route_json(fields, 400)
