"""Serve the API reference used by the local Swagger page."""

import json
from pathlib import Path

from django.http import JsonResponse
from django.views.decorators.http import require_GET

# Read the static contract once at startup, outside the route request path.
SPEC = json.loads(Path(__file__).with_name("openapi.json").read_text(encoding="utf-8"))


@require_GET
def schema(request):
    return JsonResponse(SPEC)
