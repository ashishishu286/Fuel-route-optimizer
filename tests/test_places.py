import pytest

from planner.services.places import resolve


@pytest.mark.parametrize(
    "a,b",
    [
        ("   CHICAGO,  il", "Chicago, IL"),
        ("St Louis, mo", "Saint Louis, MO"),
        ("New York, NY", "NYC, NY"),
        ("Ft. Worth, TX", "Fort Worth, TX"),
    ],
)
def test_normalized(a, b):
    assert resolve(a) == resolve(b)


@pytest.mark.parametrize(
    "value",
    [
        "Toronto, ON",
        "No such town, IL",
        "91,0",
        "NaN,-87",
        "41,inf",
        "43.65,-79.38",
        "32,-117.02",
        "0,0",
        "San Diego",
        "1,2,3",
    ],
)
def test_reject_outside_or_bad(value):
    with pytest.raises(ValueError):
        resolve(value)


def test_coordinates():
    assert resolve("41.88, -87.63").coords == (-87.63, 41.88)
    assert resolve("21.3099, -157.8581").lat == 21.3099
    assert resolve("61.2181, -149.9").lat == 61.2181


def test_typos_are_suggested_never_silently_substituted():
    with pytest.raises(ValueError, match="Did you mean Chicago, IL"):
        resolve("Chicagoo, IL")


def test_state_lookup_for_regional_prices():
    assert resolve("41.88,-87.63").state == "IL"
    assert resolve("Chicago, IL").state == "IL"


def test_reviewed_localities():
    # Independent geographic checks, roughly 3 miles of tolerance for city centers.
    for name, lat, lng in [
        ("Fairfield, IL", 38.38, -88.37),
        ("Morehead, KY", 38.19, -83.45),
        ("Holly Springs, MS", 34.78, -89.45),
        ("Lawrenceville, PA", 42, -77.13),
        ("Georgetown, IN", 38.30, -85.96),
        ("Belmont, OH", 40.03, -81.04),
        ("Geneva, OH", 41.80, -80.95),
        ("Liberty, PA", 41.56, -77.11),
        ("Midway, FL", 30.50, -84.46),
        ("Coldwater, MS", 34.69, -89.98),
        ("Clay Center, KS", 39.38, -97.13),
        ("Pleasant Hill, NC", 36.52, -77.52),
        ("Lake Butler, FL", 30.02, -82.34),
        ("Genoa, OH", 41.52, -83.36),
        ("Centerville, IA", 40.73, -92.87),
        ("Troy, PA", 41.78, -76.79),
        ("Oak Grove, KY", 36.67, -87.42),
        ("Mount Vernon, KY", 37.36, -84.33),
        ("Evergreen, NC", 34.41, -78.91),
        ("Ridgeway, VA", 36.58, -79.86),
        ("Elgin, SC", 34.17, -80.79),
        ("San Simon, AZ", 32.27, -109.23),
    ]:
        assert resolve(name).coords == pytest.approx((lng, lat), abs=0.05), name


def test_every_city_center_is_in_its_declared_state():
    import shapely

    from planner.services.places import cities, state_shapes

    for state, polygon in state_shapes().items():
        places = [p for p in cities().values() if p.state == state]
        assert places
        assert shapely.intersects_xy(
            polygon, [p.lng for p in places], [p.lat for p in places]
        ).all(), state
    with pytest.raises(ValueError):
        resolve("Wake Island, HI")


def test_williams_arizona_uses_town_not_distant_postal_center():
    assert resolve("Williams, AZ").coords == pytest.approx(
        (-112.183296, 35.24664), abs=0.015
    )
