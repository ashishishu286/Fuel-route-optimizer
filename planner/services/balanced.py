"""Try fewer purchases than the greedy plan while respecting the extra budget.

A layer contains all retained arrivals after exactly k purchases.
layer[stop_index][fuel_miles] = (scaled_cost, purchase_history)
Scaled cost is unrounded dollars times mpg, so each transition uses
miles bought × price per gallon. Only the receipt check rounds to cents.
"""

from bisect import bisect_left
from collections import defaultdict

from .optimizer import ZERO, Purchase, ordered_stops, total


def balance(offers, distance, cheapest, range_miles, mpg, extra):
    """Search in order of purchase count. Keep the original plan as a fallback."""
    if len(cheapest) < 2:
        return cheapest

    stops = ordered_stops(offers, distance)
    finish_index = len(stops) - 1
    baseline = sum(buy.miles_bought * buy.offer.price for buy in cheapest)
    scaled_limit = baseline + extra * mpg
    receipt_limit = total(cheapest) + extra

    # Start at stop 0 with no fuel, no cost and an empty purchase history.
    layer = {0: {ZERO: (ZERO, ())}}
    for _ in range(1, len(cheapest)):
        layer = advance_layer(layer, stops, range_miles, mpg, scaled_limit)
        finish = layer.pop(finish_index, {}).get(ZERO)
        if finish is not None:
            _, purchases = finish
            # Rounding each purchase can push the total over the USD budget.
            if total(purchases) <= receipt_limit:
                return list(purchases)
        if not layer:
            break
    return cheapest


def advance_layer(layer, stops, range_miles, mpg, scaled_limit):
    """Take one positive purchase, then drive to any reachable next stop."""
    next_layer = defaultdict(dict)
    finish_mile = stops[-1].mile
    for index, arrivals in layer.items():
        current = stops[index]
        miles_to_finish = finish_mile - current.mile
        fuel_levels, options = useful_arrivals(arrivals, current.price)
        for next_index in range(index + 1, len(stops)):
            target = stops[next_index]
            leg = target.mile - current.mile
            if leg > range_miles:
                break

            # For this chosen pair the greedy fuel rule still applies.
            departure = leg if target.price < current.price else range_miles
            if departure > miles_to_finish:
                continue  # A full tank would leave unused fuel at the finish.

            # A purchase requires arrival fuel < departure. Skipping this pump
            # is already covered by a direct edge from the earlier purchase.
            best = bisect_left(fuel_levels, departure) - 1
            if best < 0:
                continue
            adjusted_cost, history = options[best]
            scaled_cost = adjusted_cost + departure * current.price
            if scaled_cost > scaled_limit:
                continue

            fuel_left = departure - leg
            arrivals_at_target = next_layer[next_index]
            previous = arrivals_at_target.get(fuel_left)
            if previous is not None and previous[0] <= scaled_cost:
                continue
            buy = Purchase(current, departure - fuel_levels[best], mpg)
            arrivals_at_target[fuel_left] = (scaled_cost, (*history, buy))
    return next_layer


def useful_arrivals(arrivals, price):
    """Build prefix minima for a binary search over feasible arrivals.

    At this pump let F be arrival range, D departure range and P unit price.
    For each arrival the new scaled cost is

        spent + (D - F) * P = (spent - F * P) + D * P

    For a fixed D, every arrival adds the same D * P. We only need to
    minimize the bracketed term over F < D. Scan F in ascending order.
    If a smaller F was already as cheap, it also fits every departure
    this arrival could make. Retain only strict improvements.
    """
    fuel_levels, options = [], []
    for fuel, (spent, history) in sorted(arrivals.items()):
        adjusted_cost = spent - fuel * price
        if not options or adjusted_cost < options[-1][0]:
            fuel_levels.append(fuel)
            options.append((adjusted_cost, history))
    return fuel_levels, options
