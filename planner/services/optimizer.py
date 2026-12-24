"""Minimum fuel cost on a fixed line. All distances include the same mile zero."""

from dataclasses import dataclass
from decimal import Decimal

RANGE = Decimal(500)
MPG = Decimal(10)


@dataclass(frozen=True)
class Offer:
    mile: Decimal
    price: Decimal
    station_id: int | None  # None means estimated fuel at the origin


@dataclass(frozen=True)
class Purchase:
    offer: Offer
    gallons: Decimal


class FuelGap(ValueError):
    def __init__(self, start, end):
        self.start, self.end = start, end
        super().__init__(f"No fuel between mile {start} and {end} (500-mile range).")


def optimize(offers: list[Offer], distance: Decimal) -> list[Purchase]:
    """Start empty, arrive empty. Positions need not be sorted or unique."""
    if distance < 0:
        raise ValueError("Negative trip distance")
    if distance == 0:
        return []

    # At a shared mile only the cheapest pump can improve the answer.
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
    stops = [best[mile] for mile in sorted(best)]
    # A free destination makes 'just enough to finish' the cheaper-stop case.
    stops.append(Offer(distance, Decimal(0), None))

    purchases = []
    i = 0
    fuel_miles = Decimal(0)
    while i < len(stops) - 1:
        here = stops[i]
        target = None
        for j in range(i + 1, len(stops)):
            candidate = stops[j]
            if candidate.mile - here.mile > RANGE:
                break
            if candidate.price < here.price:
                target = j
                break
            if target is None or candidate.price <= stops[target].price:
                target = j

        if target is None:
            raise FuelGap(here.mile, stops[i + 1].mile)
        next_stop = stops[target]
        leg = next_stop.mile - here.mile
        desired = leg if next_stop.price < here.price else RANGE
        bought = max(Decimal(0), desired - fuel_miles)
        if bought:
            purchases.append(Purchase(here, bought / MPG))
        fuel_miles += bought - leg
        i = target

    return purchases
