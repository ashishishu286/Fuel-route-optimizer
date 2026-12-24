"""Search by number of purchases. No discretization of route miles or prices."""

from bisect import bisect_left
from collections import defaultdict

from .optimizer import ZERO, Purchase, ordered_stops, total


def useful_arrivals(states, price):
    """Which arrivals could win if we buy here?

    For departure range D, the cost after buying is spent + (D - fuel)*price,
    expressed in USD times mpg. The D*price term is common. In fuel order,
    keep only new lows of spent - fuel*price. A later arrival with more fuel
    can only buy here for a smaller set of departure choices.
    """
    levels, options = [], []
    for fuel, (spent, path) in sorted(states.items()):
        adjusted = spent - fuel * price
        if not options or adjusted < options[-1][0]:
            levels.append(fuel)
            options.append((adjusted, path))
    return levels, options


def balance(offers, distance, cheapest, range_miles, mpg, extra):
    """Return a shorter feasible plan under both raw and receipt budgets."""
    if len(cheapest) < 2:
        return cheapest
    stops = ordered_stops(offers, distance)
    finish = len(stops) - 1
    # Store spend multiplied by mpg to avoid dividing at every transition.
    limit = sum(p.miles_bought * p.offer.price for p in cheapest) + extra * mpg
    receipt_limit = total(cheapest) + extra

    # For a fixed purchase count, keep the cheapest path to each (pump, fuel).
    layer = {0: {ZERO: (ZERO, ())}}
    for _ in range(1, len(cheapest)):
        following = defaultdict(dict)
        for i, states in layer.items():
            here = stops[i]
            levels, options = useful_arrivals(states, here.price)
            for j in range(i + 1, len(stops)):
                target = stops[j]
                leg = target.mile - here.mile
                if leg > range_miles:
                    break
                # For any chosen pair of consecutive purchases, postpone
                # extra gallons to a cheaper pump. Otherwise fill here.
                desired = leg if target.price < here.price else range_miles
                if desired > distance - here.mile:
                    continue
                # Only positive purchases count. Skips are direct edges.
                pos = bisect_left(levels, desired) - 1
                if pos < 0:
                    continue
                adjusted, path = options[pos]
                cost = adjusted + desired * here.price
                if cost > limit:
                    continue
                remaining = desired - leg
                previous = following[j].get(remaining)
                if previous is None or cost < previous[0]:
                    purchase = Purchase(here, desired - levels[pos], mpg)
                    following[j][remaining] = (cost, (*path, purchase))
        arrival = following.pop(finish, {}).get(ZERO)
        if arrival and total(arrival[1]) <= receipt_limit:
            return list(arrival[1])
        layer = following
        if not layer:
            break
    return cheapest
