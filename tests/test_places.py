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
