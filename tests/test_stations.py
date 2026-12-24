from decimal import Decimal

import numpy as np
import pytest

from planner.models import Station
from planner.services.routing import Route
from planner.services.stations import find_offers, haversine, project


def test_projection_inside_long_segment_and_repeated_point():
    line = np.array([[-88.0, 41], [-88, 41], [-86, 41], [-86, 42]])
    distances, markers = project(line, np.array([[-87, 41.1], [-86, 41.5]]), 200)
    assert distances == pytest.approx([6.91, 0], abs=0.02)
    assert markers == pytest.approx([60, 160], abs=0.5)
    assert haversine(line[0], line[1]) == 0


def test_projection_across_blocks():
    points = np.column_stack([np.linspace(-95, -85, 601), np.full(601, 40.0)])
    d, markers = project(points, np.array([[-87, 40.0], [-92, 40.1], [-92, 40.2]]), 500)
    assert markers[:2] == pytest.approx([400, 150], abs=0.01)
    assert d[0] == 0 and 0 < d[1] < 10 and d[2] > 10


@pytest.mark.django_db
def test_one_bounding_query_and_no_query_per_stop(django_assert_num_queries):
    for pk, lon, lat, price in [
        (1, -88, 41, 4),
        (2, -88, 41, 3),
        (3, -87, 41.1, 2),
        (4, -87, 41.2, 1),
    ]:
        Station.objects.create(pk=pk, longitude=lon, latitude=lat, price=price)
    with django_assert_num_queries(1):
        offers, stations = find_offers(
            Route(Decimal(200), np.array([[-88, 41], [-86, 41], [-86, 42]]))
        )
        assert set(stations) == {2, 3}
        assert sorted(o.price for o in offers) == [2, 3]
