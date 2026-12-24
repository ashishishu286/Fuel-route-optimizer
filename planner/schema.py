"""Self-contained OpenAPI 3 document for the public API."""

from django.http import JsonResponse
from django.views.decorators.http import require_GET


def obj(**fields):
    return {"type": "object", "properties": fields, "required": list(fields)}


def ref(name):
    return {"$ref": "#/components/schemas/" + name}


def response(description, schema):
    return {
        "description": description,
        "content": {"application/json": {"schema": schema}},
    }


num = {"type": "number"}
integer = {"type": "integer"}
string = {"type": "string"}
boolean = {"type": "boolean"}
optional_text = {**string, "nullable": True}
mode = {"type": "string", "enum": ["cheapest", "balanced"], "default": "cheapest"}
location = {
    **string,
    "maxLength": 120,
    "description": "City, ST or latitude,longitude in a US state or DC.",
}
trip = {
    "type": "object",
    "additionalProperties": False,
    "required": ["start", "finish"],
    "properties": {
        "start": location,
        "finish": location,
        "optimization": mode,
        "max_extra_cost": {
            **num,
            "minimum": 0,
            "maximum": 1000,
            "multipleOf": 0.01,
            "default": 3,
            "description": "Maximum extra USD over cheapest for the balanced plan.",
        },
        "range_miles": {**integer, "minimum": 50, "maximum": 1500, "default": 500},
        "mpg": {**num, "minimum": 1, "maximum": 100, "multipleOf": 0.01, "default": 10},
    },
    "example": {
        "start": "Chicago, IL",
        "finish": "Los Angeles, CA",
        "optimization": "balanced",
        "max_extra_cost": 3,
        "range_miles": 500,
        "mpg": 10,
    },
}
stop = obj(
    stop_number=integer,
    station_id={**integer, "nullable": True},
    name=string,
    address=optional_text,
    city=optional_text,
    state=string,
    latitude=num,
    longitude=num,
    mile_marker=num,
    miles_off_route={**num, "nullable": True},
    price_per_gallon=num,
    gallons_bought=num,
    cost=num,
    estimated_price=boolean,
    price_source={**string, "enum": ["station", "nearby", "state", "national"]},
    lowest_price=boolean,
    arrival_gallons=num,
    departure_gallons=num,
    miles_to_next_stop=num,
    reason=string,
)
summary = obj(total_cost=num, total_stops=integer)
coordinate = {"type": "array", "minItems": 2, "maxItems": 2, "items": num}
plan = obj(
    map_url={**string, "format": "uri"},
    start=string,
    finish=string,
    optimization=mode,
    metadata=obj(cache_hit=boolean, external_calls=integer, time_ms=num),
    comparison=obj(
        cheapest=summary, balanced=summary, stops_saved=integer, extra_cost=num
    ),
    range_miles=integer,
    mpg=num,
    tank_capacity_gallons=num,
    coordinate_accuracy=string,
    max_extra_cost=num,
    distance_miles=num,
    duration_hours=num,
    total_gallons=num,
    currency=string,
    total_cost=num,
    total_stops=integer,
    stops={"type": "array", "items": ref("Stop")},
    assumptions={"type": "array", "items": string},
    attribution=string,
    route_geojson=obj(
        type={**string, "enum": ["LineString", "Point"]},
        coordinates={
            "oneOf": [coordinate, {"type": "array", "items": coordinate, "minItems": 2}]
        },
    ),
)
health = obj(status=string, postgresql=string, redis=string)
spec = {
    "openapi": "3.0.3",
    "info": {
        "title": "Fuel Route",
        "version": "2.1.0",
        "description": "Plan fuel purchases on a US driving route. Select Try it out to send a request. Prices come from a CSV snapshot. Locations are city estimates. Allow at least one second between new routes.",
    },
    "paths": {
        "/api/route/": {
            "post": {
                "summary": "Calculate a route and compare two purchase plans",
                "description": "Cheapest minimizes unrounded fuel cost. Balanced seeks fewer purchases under the supplied budget. Both share one cached map. Trip duration excludes stops and detours.",
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {"schema": ref("Trip")}},
                },
                "responses": {
                    "200": response("Selected plan and comparison", ref("Plan")),
                    "400": {
                        "description": "Invalid input, unknown place or out-of-US coordinate"
                    },
                    "415": {"description": "JSON required"},
                    "422": {
                        "description": "No road route or insufficient range between stations"
                    },
                    "429": {
                        "description": "Client limit reached or routing slot busy. Observe Retry-After."
                    },
                    "503": {
                        "description": "Routing, cache or station data unavailable"
                    },
                },
            }
        },
        "/api/route/{plan_id}/map/": {
            "get": {
                "summary": "Open a cached map in your browser",
                "parameters": [
                    {
                        "name": "plan_id",
                        "in": "path",
                        "required": True,
                        "schema": {**string, "pattern": "^[0-9a-f]{64}$"},
                    },
                    {"name": "optimization", "in": "query", "schema": mode},
                ],
                "responses": {
                    "200": {
                        "description": "Interactive itinerary",
                        "content": {"text/html": {"schema": string}},
                    },
                    "400": {"description": "Invalid mode"},
                    "404": {"description": "Unknown or expired plan"},
                    "503": {"description": "Redis unavailable"},
                },
            }
        },
        "/api/health/": {
            "get": {
                "summary": "Check the station table and Redis",
                "responses": {
                    "200": response("Ready", health),
                    "503": response("Unavailable", health),
                },
            }
        },
    },
    "components": {"schemas": {"Trip": trip, "Plan": plan, "Stop": stop}},
}


@require_GET
def schema(request):
    return JsonResponse(spec)
