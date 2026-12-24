"""Fuel math on a fixed route. Distances and tank contents are in miles of range."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

RANGE = Decimal(500)
MPG = Decimal(10)
ZERO = Decimal(0)


@dataclass(frozen=True)
class Offer:
    mile: Decimal
    price: Decimal
    station_id: int | None
    miles_off_route: float | None = None
    price_source: str = "station"


@dataclass(frozen=True)
class Purchase:
    offer: Offer
    miles_bought: Decimal
    mpg: Decimal

    @property
    def gallons(self):
        return self.miles_bought / self.mpg

    @property
    def cost(self):
        value = self.miles_bought * self.offer.price / self.mpg
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def total(plan):
    return sum((p.cost for p in plan), ZERO)


class FuelGap(ValueError):
    def __init__(self, start, end, range_miles):
        self.start, self.end = start, end
        super().__init__(
            f"No fuel between mile {start} and {end} ({range_miles}-mile range)."
        )


def ordered_stops(offers, distance):
    """One price per mile. A free finish prevents overbuying."""
    best = {}
    for offer in offers:
        if offer.price <= 0 or offer.mile < 0:
            raise ValueError("Invalid fuel offer")
        if offer.mile < distance and (
            offer.mile not in best or offer.price < best[offer.mile].price
        ):
            best[offer.mile] = offer
    if 0 not in best:
        raise ValueError("A starting price is required")
    return [best[mile] for mile in sorted(best)] + [Offer(distance, ZERO, None)]


def optimize(
    offers: list[Offer], distance: Decimal, range_miles=RANGE, mpg=MPG
) -> list[Purchase]:
    """Start empty, arrive empty. Buy at the first cheaper pump or fill here."""
    if distance < 0 or range_miles <= 0 or mpg <= 0:
        raise ValueError("Invalid distance or vehicle")
    if distance == 0:
        return []

    stops = ordered_stops(offers, distance)
    purchases = []
    i = 0
    fuel_miles = ZERO
    while i < len(stops) - 1:
        here = stops[i]
        target = None
        for j in range(i + 1, len(stops)):
            candidate = stops[j]
            if candidate.mile - here.mile > range_miles:
                break
            if candidate.price < here.price:
                target = j
                break
            if target is None or candidate.price <= stops[target].price:
                target = j

        if target is None:
            raise FuelGap(here.mile, stops[i + 1].mile, range_miles)
        next_stop = stops[target]
        leg = next_stop.mile - here.mile
        desired = leg if next_stop.price < here.price else range_miles
        bought = max(ZERO, desired - fuel_miles)
        if bought:
            purchases.append(Purchase(here, bought, mpg))
        fuel_miles += bought - leg
        i = target
    return purchases
