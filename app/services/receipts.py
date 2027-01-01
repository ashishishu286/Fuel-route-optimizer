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
    previous_mile = ZERO
    departure_range = ZERO
    lowest = min(
        (p.offer.price for p in plan if p.offer.station_id is not None), default=None
    )
    for index, purchase in enumerate(plan):
        offer = purchase.offer
        station = stations.get(offer.station_id)
        # Track range in miles until the JSON boundary. Rounding gallons
        # between stops would change the fuel carried into the next leg.
        arrival_range = departure_range - (offer.mile - previous_mile)
        departure_range = arrival_range + purchase.miles_bought
        previous_mile = offer.mile

        following = plan[index + 1] if index + 1 < len(plan) else None
        target = following.offer.mile if following else distance
        rows.append(
            {
                "stop_number": index + 1,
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
                "arrival_gallons": float(arrival_range / mpg),
                "departure_gallons": float(departure_range / mpg),
                "miles_to_next_stop": float(target - offer.mile),
                "reason": reason(following, departure_range == range_miles),
            }
        )
    return {"total_cost": float(total(plan)), "total_stops": len(plan), "stops": rows}


def plan_assumptions(purchases, state):
    if not purchases:
        return ["Same start and finish. No driving or fuel purchase needed."]

    notes = [
        "Start empty. Stations within 10 miles of the route origin count as mile zero.",
        "City-level positions within 10 miles of the route. Detours, reserves and stop time excluded.",
        "Fixed route. USD costs rounded per purchase. Duration is driving time only.",
    ]
    source = purchases[0].offer.price_source
    estimates = {
        "nearby": "mean price within 50 miles",
        "state": f"mean price in {state}",
        "national": "mean US station price",
    }
    if source in estimates:
        notes.append(
            f"No starting station found. Origin fuel uses the {estimates[source]}."
        )
    return notes
