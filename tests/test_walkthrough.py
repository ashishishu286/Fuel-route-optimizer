"""Short examples for LEARN.md. Run with pytest -v tests/test_walkthrough.py."""

from decimal import Decimal
from unittest.mock import Mock

import numpy as np
import pytest
from django.core.cache import cache, caches
from django.core.management import call_command
from django.db import IntegrityError

from planner.models import Station
from planner.serializers import RouteSerializer
from planner.services import routing, trip_cache
from planner.services.balanced import advance_layer, useful_arrivals
from planner.services.optimizer import Offer, optimize
from planner.services.places import resolve


def test_serializer_turns_strings_into_places_without_sql():
    serializer = RouteSerializer(
        data={"start": " chicago, il ", "finish": "Milwaukee, WI"}
    )
    assert serializer.is_valid(), serializer.errors
    trip = serializer.validated_data

    assert trip["start"].label == "Chicago, IL"
    assert trip["start"].coords == (-87.65005, 41.85003)
    assert trip["range_miles"] == 500
    assert trip["mpg"] == Decimal("10.00")
    assert trip["optimization"] == "cheapest"


@pytest.mark.django_db(transaction=True)
def test_failed_import_keeps_old_station_and_price_version(isolated_cache, tmp_path):
    Station.objects.create(pk=1, latitude=41, longitude=-88, price=3)
    old_version = trip_cache.price_version()
    # The duplicate filter accepts this new ID but the positive integer column
    # rejects it during the SQL insert, after the old rows have been deleted.
    source = tmp_path / "invalid-id.csv"
    source.write_text(
        "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"
        "-1,Example,I-55,Chicago,IL,0,4.00\n"
    )
    with pytest.raises(IntegrityError):
        call_command("load_fuel_data", file=str(source))
    assert Station.objects.get().pk == 1
    assert trip_cache.price_version() == old_version


def test_second_read_catches_another_workers_result(isolated_cache, monkeypatch):
    start, finish = resolve("Chicago, IL"), resolve("Milwaukee, WI")
    road = routing.Route(Decimal(100), points=np.array([start.coords, finish.coords]))
    fetch = Mock()
    monkeypatch.setattr(routing, "get_route", fetch)

    # Simulate a worker publishing the road between our first read and lock.
    original_add = cache.add

    def claim_after_other_worker(key, *args, **kwargs):
        cache.set("route:demo", road)
        return original_add(key, *args, **kwargs)

    monkeypatch.setattr(caches["default"], "add", claim_after_other_worker)
    result, calls = trip_cache.load_route("demo", start, finish)
    assert result.miles == 100 and calls == 0
    assert cache.get("pending:route:demo") is None
    fetch.assert_not_called()


def test_routing_failure_releases_the_per_road_lock(isolated_cache, monkeypatch):
    start, finish = resolve("Chicago, IL"), resolve("Milwaukee, WI")
    fetch = Mock(side_effect=routing.RoutingUnavailable("simulated timeout"))
    monkeypatch.setattr(routing, "get_route", fetch)
    with pytest.raises(routing.RoutingUnavailable):
        trip_cache.load_route("demo", start, finish)
    assert cache.get("pending:route:demo") is None
    assert cache.get("route:demo") is None


def test_greedy_tie_prefers_the_farther_reachable_pump():
    offers = [
        Offer(Decimal(mile), Decimal(price), mile)
        for mile, price in [(0, 3), (200, 4), (400, 4)]
    ]
    purchases = optimize(offers, Decimal(800))
    assert [buy.offer.mile for buy in purchases] == [0, 400]
    assert [buy.gallons for buy in purchases] == [50, 30]


def test_dp_retains_only_improving_adjusted_costs():
    # Fuel left -> (cost times MPG, earlier purchases). At $3 per gallon
    # the adjusted costs are 100, 110 and 90. The middle choice never wins.
    arrivals = {0: (100, ()), 10: (140, ()), 20: (150, ())}
    fuel_levels, options = useful_arrivals(arrivals, price=3)
    assert fuel_levels == [0, 20]
    assert [cost for cost, _ in options] == [100, 90]


def test_dp_does_not_count_a_zero_gallon_purchase():
    stops = [Offer(Decimal(0), Decimal(3), 1), Offer(Decimal(20), Decimal(0), None)]
    # Already enough fuel to reach the finish. The previous layer can reach
    # it directly. This layer must only accept a positive purchase.
    layer = {0: {Decimal(20): (Decimal(50), ())}}
    assert not advance_layer(layer, stops, Decimal(500), Decimal(10), Decimal(100))
