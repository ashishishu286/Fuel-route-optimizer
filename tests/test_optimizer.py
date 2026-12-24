from decimal import Decimal as D
from random import Random

import pytest

from planner.services.optimizer import FuelGap, Offer, optimize


def offer(mile, price, ident=1):
    return Offer(D(mile), D(price), ident)


def test_cheaper_then_carry_leftovers():
    plan = optimize([offer(500, 4), offer(0, 3), offer(200, 2)], D(800))
    assert [(p.offer.mile, p.gallons) for p in plan] == [(0, 20), (200, 50), (500, 10)]
    assert sum(p.gallons * p.offer.price for p in plan) == 200


def test_exact_range_shared_mile_and_fraction():
    plan = optimize([offer(0, 5), offer(0, 4, 2), offer(500, 6)], D("500.25"))
    assert [(p.offer.station_id, p.gallons) for p in plan] == [(2, 50), (1, D("0.025"))]


def test_gap_and_bad_input():
    with pytest.raises(FuelGap) as gap:
        optimize([offer(0, 3), offer(400, 2)], D("900.001"))
    assert (gap.value.start, gap.value.end) == (400, D("900.001"))
    with pytest.raises(ValueError, match="starting"):
        optimize([offer(10, 2)], D(499))
    assert optimize([], D(0)) == []


def exhaustive_cost(prices, finish):
    """Independent DP. One unit is 50 miles (5 gallons), capacity 10 units."""
    arrivals = {0: 0}
    previous = 0
    for pos in sorted(prices) + [finish]:
        remaining = {}
        for fuel, cost in arrivals.items():
            left = fuel - (pos - previous)
            if left >= 0:
                remaining[left] = min(remaining.get(left, float("inf")), cost)
        if pos == finish:
            return remaining.get(0)
        arrivals = {}
        for fuel, cost in remaining.items():
            for buy in range(11 - fuel):
                new_cost = cost + buy * 5 * prices[pos]
                arrivals[fuel + buy] = min(
                    arrivals.get(fuel + buy, float("inf")), new_cost
                )
        previous = pos


def test_greedy_matches_exhaustive_dp_on_5000_trips():
    rng = Random(627)
    for _ in range(5000):
        finish = rng.randint(1, 42)
        positions = [0] + rng.sample(
            range(1, finish), rng.randint(0, min(14, finish - 1))
        )
        prices = {p: rng.randint(2, 8) for p in positions}
        expected = exhaustive_cost(prices, finish)
        offers = [offer(p * 50, price, p) for p, price in prices.items()]
        if expected is None:
            with pytest.raises(FuelGap):
                optimize(offers, D(finish * 50))
            continue
        plan = optimize(offers, D(finish * 50))
        assert sum(p.gallons * p.offer.price for p in plan) == expected
        fuel = last = 0
        for p in plan:
            fuel -= (p.offer.mile - last) / 10
            assert fuel >= 0 and p.gallons > 0
            fuel += p.gallons
            assert fuel <= 50
            last = p.offer.mile
        assert fuel == (finish * 50 - last) / 10
