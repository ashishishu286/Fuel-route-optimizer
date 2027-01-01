"""Scalar validation runs before both place lookups and the unknown-key check."""

import re
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
)

from .services.places import resolve


class InvalidTrip(ValueError):
    def __init__(self, errors: dict[str, list[str]]):
        self.errors = errors
        super().__init__(errors)


Mode = Literal["cheapest", "balanced"]


class Trip(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "start": "Chicago, IL",
                "finish": "Los Angeles, CA",
                "optimization": "balanced",
                "max_extra_cost": 3,
                "range_miles": 500,
                "mpg": 10,
            }
        },
    )

    start: str = Field(max_length=120, description="US city, ST or latitude,longitude")
    finish: str = Field(max_length=120, description="US city, ST or latitude,longitude")
    optimization: Mode = "cheapest"
    max_extra_cost: Decimal = Field(
        default=Decimal("3.00"),
        multiple_of=Decimal("0.01"),
        ge=0,
        le=1000,
        description="Extra USD allowed for fewer purchases, up to two decimal places.",
    )
    range_miles: int = Field(default=500, ge=50, le=1500)
    mpg: Decimal = Field(
        default=Decimal("10.00"),
        multiple_of=Decimal("0.01"),
        ge=1,
        le=100,
        description="Miles per US gallon, up to two decimal places.",
    )

    @field_validator("start", "finish", mode="before")
    @classmethod
    def endpoint(cls, value: object) -> str:
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError("Not a valid string.")
        text = str(value).strip()
        if not text:
            raise ValueError("This field may not be blank.")
        errors = []
        if len(text) > 120:
            errors.append("Ensure this field has no more than 120 characters.")
        if "\x00" in text:
            errors.append("Null characters are not allowed.")
        if match := re.search(r"[\ud800-\udfff]", text):
            errors.append(f"Surrogate characters are not allowed: U+{ord(match[0]):X}.")
        if errors:
            raise ValueError(*errors)
        return text

    @field_validator("range_miles", mode="before")
    @classmethod
    def integer_range(cls, value: object) -> int:
        if isinstance(value, str) and len(value) > 1000:
            raise ValueError("String value too large.")
        try:
            # The endpoint accepts "500.00", but rejects "500.01".
            return int(re.sub(r"\.0*\s*$", "", str(value)))
        except ValueError:
            raise ValueError("A valid integer is required.") from None

    @field_validator("mpg", "max_extra_cost", mode="before")
    @classmethod
    def decimal_option(cls, value: object, info: ValidationInfo) -> Decimal:
        text = str(value).strip()
        if len(text) > 1000:
            raise ValueError("String value too large.")
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise ValueError("A valid number is required.") from None
        if not number.is_finite():
            raise ValueError("A valid number is required.")

        # Count trailing zeroes before quantizing. Both options enter the cache
        # fingerprint as two-place Decimals, even for integral inputs.
        limit = 5 if info.field_name == "mpg" else 6
        _, digits, exponent = number.as_tuple()
        whole = max(0, len(digits) + exponent)
        places = max(0, -exponent)
        if whole + places > limit:
            raise ValueError(
                f"Ensure that there are no more than {limit} digits in total."
            )
        if places > 2:
            raise ValueError("Ensure that there are no more than 2 decimal places.")
        if whole > limit - 2:
            raise ValueError(
                f"Ensure that there are no more than {limit - 2} digits before the decimal point."
            )
        return number.quantize(Decimal("0.01"))


def field_messages(error: dict) -> list[str]:
    kind = error["type"]
    value = error["input"]
    if kind == "missing":
        return ["This field is required."]
    if value is None:
        return ["This field may not be null."]
    if kind == "literal_error":
        return [f'"{value}" is not a valid choice.']
    ctx = error.get("ctx", {})
    if "ge" in ctx:
        return [f"Ensure this value is greater than or equal to {ctx['ge']}."]
    if "le" in ctx:
        return [f"Ensure this value is less than or equal to {ctx['le']}."]
    if "error" in ctx:
        return list(ctx["error"].args)
    return [error["msg"]]


def resolve_places(options: dict, unknown: list[str] | None = None) -> dict:
    """Report both place errors and misspelled options in a single response."""
    errors = {}
    for name in ("start", "finish"):
        try:
            options[name] = resolve(str(options[name]).strip())
        except ValueError as exc:
            errors[name] = [str(exc)]
    for name in unknown or []:
        errors[name] = ["Unknown field."]
    if errors:
        raise InvalidTrip(errors)
    return options


class Stop(BaseModel):
    stop_number: int
    station_id: int | None
    name: str
    address: str | None
    city: str | None
    state: str | None
    latitude: float
    longitude: float
    mile_marker: float
    miles_off_route: float | None
    price_per_gallon: float
    gallons_bought: float
    cost: float
    estimated_price: bool
    price_source: Literal["station", "nearby", "state", "national"]
    lowest_price: bool
    arrival_gallons: float
    departure_gallons: float
    miles_to_next_stop: float
    reason: str


class Metadata(BaseModel):
    cache_hit: bool
    external_calls: int
    time_ms: float


class Summary(BaseModel):
    total_cost: float
    total_stops: int


class Comparison(BaseModel):
    cheapest: Summary
    balanced: Summary
    stops_saved: int
    extra_cost: float


class Geometry(BaseModel):
    type: Literal["LineString", "Point"]
    coordinates: list[tuple[float, float]] | tuple[float, float]


class Plan(BaseModel):
    map_url: str
    metadata: Metadata
    optimization: Mode
    total_cost: float = Field(
        description="Sum of individually rounded purchase costs in USD."
    )
    total_stops: int = Field(
        description="Positive fuel purchases, including the first fill."
    )
    stops: list[Stop]
    start: str
    finish: str
    distance_miles: float
    duration_hours: float
    total_gallons: float
    currency: Literal["USD"]
    range_miles: int
    mpg: float
    tank_capacity_gallons: float
    coordinate_accuracy: Literal["city_level"]
    max_extra_cost: float
    comparison: Comparison
    assumptions: list[str]
    attribution: str
    route_geojson: Geometry


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    postgresql: Literal["ok", "empty", "unavailable"]
    redis: Literal["ok", "unavailable"]


class Detail(BaseModel):
    detail: str


class FuelGapError(BaseModel):
    code: Literal["fuel_gap"]
    detail: str
    from_mile: float
    to_mile: float


class NoRouteError(BaseModel):
    code: Literal["no_route"]
    detail: str


class BusyError(BaseModel):
    code: Literal["busy"]
    detail: str


class ServiceError(BaseModel):
    code: Literal["routing_unavailable", "data_unavailable"]
    detail: str
