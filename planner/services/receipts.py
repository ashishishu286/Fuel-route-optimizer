"""Report the actual fuel carried between purchases and the reason for each buy."""

from .optimizer import ZERO, total


def reason(next_purchase, full):
    if next_purchase is None:
        return "Buy enough to finish with an empty tank."
    if full:
        return "Fill the tank before the next planned purchase."
    return "Buy enough to reach a lower-priced stop."


def describe(plan, stations, start, distance, range_miles, mpg):
    rows = []
    remaining = previous = ZERO
    lowest = min(
        (p.offer.price for p in plan if p.offer.station_id is not None), default=None
    )
    for i, purchase in enumerate(plan):
        offer = purchase.offer
        station = stations.get(offer.station_id)
        arrival = remaining - (offer.mile - previous)
        remaining = arrival + purchase.miles_bought
        previous = offer.mile
        following = plan[i + 1] if i + 1 < len(plan) else None
        target = following.offer.mile if following else distance
        rows.append(
            {
                "stop_number": i + 1,
                "station_id": offer.station_id,
                "name": station.name if station else "Estimated origin fuel",
                "address": station.address if station else None,
                "city": station.city if station else None,
                "state": station.state if station else start.state,
                "latitude": station.latitude if station else start.lat,
                "longitude": station.longitude if station else start.lng,
                "mile_marker": float(offer.mile),
                "miles_off_route": offer.miles_off_route,
                "price_per_gallon": float(offer.price),
                "gallons_bought": float(purchase.gallons),
                "cost": float(purchase.cost),
                "estimated_price": station is None,
                "price_source": offer.price_source,
                "lowest_price": station is not None and offer.price == lowest,
                "arrival_gallons": float(arrival / mpg),
                "departure_gallons": float(remaining / mpg),
                "miles_to_next_stop": float(target - offer.mile),
                "reason": reason(following, remaining == range_miles),
            }
        )
    return {"total_cost": float(total(plan)), "total_stops": len(plan), "stops": rows}
