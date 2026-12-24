"""Cross-check the continuous planner with exhaustive integer fuel purchases."""

from decimal import Decimal as D
from random import Random

from planner.services.balanced import balance
from planner.services.optimizer import Offer, optimize, total


def exhaustive(prices, finish, capacity):
    # Each unit is one gallon and one mile. Consider every buy, including zero.
    states = {(0, 0): 0}
    for mile in range(finish):
        after = {}
        for (fuel, count), spent in states.items():
            maximum = capacity - fuel if mile in prices else 0
            for buy in range(maximum + 1):
                if fuel + buy < 1:
                    continue
                key = (fuel + buy - 1, count + int(buy > 0))
                after[key] = min(
                    after.get(key, float("inf")), spent + buy * prices.get(mile, 0)
                )
        states = after
    return {count: cost for (fuel, count), cost in states.items() if fuel == 0}


def test_balanced_against_2000_random_budgets():
    rng = Random(25)
    for _ in range(2000):
        finish = rng.randint(1, 20)
        capacity = rng.randint(2, 9)
        prices = {0: rng.randint(1, 7)}
        # Guarantee at least one feasible path and allow many alternatives.
        for m in range(1, finish):
            if m % capacity == 0 or rng.random() < 0.48:
                prices[m] = rng.randint(1, 7)
        offers = [Offer(D(m), D(p), m) for m, p in prices.items()]
        reference = exhaustive(prices, finish, capacity)
        cheap = optimize(offers, D(finish), D(capacity), D(1))
        extra = D(rng.randint(0, 15))
        expected = min(
            k for k, c in reference.items() if c <= min(reference.values()) + extra
        )
        result = balance(offers, D(finish), cheap, D(capacity), D(1), extra)
        assert total(cheap) == min(reference.values())
        assert len(result) == expected and total(result) == reference[expected]
        left = last = 0
        for p in result:
            left -= p.offer.mile - last
            assert left >= 0 and p.gallons > 0
            left += p.gallons
            assert left <= capacity
            last = p.offer.mile
        assert left == finish - last


def test_fractional_trip_cheapest_and_balanced():
    offers = [Offer(D(0), D("3.01"), 1), Offer(D("10.5"), D("3"), 2)]
    cheap = optimize(offers, D("110.5"))
    assert len(cheap) == 2
    assert balance(offers, D("110.5"), cheap, D(500), D(10), D("0.09")) == cheap
    plan = balance(offers, D("110.5"), cheap, D(500), D(10), D("0.10"))
    assert len(plan) == 1 and plan[0].gallons == D("11.05")
