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
    """Sum the cent-rounded receipts, including the first fill."""
    return sum((purchase.cost for purchase in plan), ZERO)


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
        if offer.mile >= distance:
            continue
        previous = best.get(offer.mile)
        if previous is None or offer.price < previous.price:
            best[offer.mile] = offer
    if 0 not in best:
        raise ValueError("A starting price is required")

    stops = [best[mile] for mile in sorted(best)]
    stops.append(Offer(distance, ZERO, None))
    return stops


def optimize(
    offers: list[Offer], distance: Decimal, range_miles=RANGE, mpg=MPG
) -> list[Purchase]:
    """Choose a target, buy only the shortfall, then drive to that target."""
    if distance < 0 or range_miles <= 0 or mpg <= 0:
        raise ValueError("Invalid distance or vehicle")
    if distance == 0:
        return []

    stops = ordered_stops(offers, distance)
    purchases = []
    current_index = 0
    fuel_miles = ZERO
    while current_index < len(stops) - 1:
        next_index = choose_next_stop(stops, current_index, range_miles)
        current = stops[current_index]
        target = stops[next_index]
        leg = target.mile - current.mile

        # Any extra gallon is cheaper at the target if its price is lower.
        # Otherwise fill here. The free finish makes the last leg exact.
        departure_goal = leg if target.price < current.price else range_miles
        buy_miles = max(ZERO, departure_goal - fuel_miles)
        if buy_miles > 0:
            purchases.append(Purchase(current, buy_miles, mpg))
        fuel_miles += buy_miles - leg
        current_index = next_index
    return purchases


def choose_next_stop(stops, current_index, range_miles):
    """Return the first cheaper stop, or the cheapest stop within a full tank."""
    current = stops[current_index]
    cheapest_index = None
    for index in range(current_index + 1, len(stops)):
        candidate = stops[index]
        if candidate.mile - current.mile > range_miles:
            break
        if candidate.price < current.price:
            return index

        # On equal prices prefer the farther reachable stop.
        if cheapest_index is None or candidate.price <= stops[cheapest_index].price:
            cheapest_index = index

    if cheapest_index is None:
        raise FuelGap(current.mile, stops[current_index + 1].mile, range_miles)
    return cheapest_index
