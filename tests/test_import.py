from decimal import Decimal
from io import StringIO

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError

from planner.models import Station

pytestmark = pytest.mark.usefixtures("isolated_cache")


@pytest.mark.django_db(transaction=True)
def test_supplied_data_reload():
    for _ in range(2):
        out = StringIO()
        before = cache.get("prices-version")
        call_command("load_fuel_data", stdout=out)
        assert before != cache.get("prices-version")
        assert (
            "Non-US rows: 620. Duplicate US rows: 905. Unmatched stations: 0"
            in out.getvalue()
        )
        assert Station.objects.count() == 6626
        assert not Station.objects.filter(state="ON").exists()
        assert Station.objects.get(pk=1653).price == Decimal("3.569")


@pytest.mark.django_db
def test_bad_load_preserves_data_and_reports_unknown(tmp_path):
    header = (
        "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"
    )
    path = tmp_path / "sample.csv"
    path.write_text(
        header + "1,First,US-50, Chicago ,IL,0,3\n2,Other,US-50,Unknownville,IL,0,3\n"
    )
    err = StringIO()
    call_command("load_fuel_data", file=str(path), stderr=err)
    assert "Unknownville" in err.getvalue()
    path.write_text(header + "3,Invalid,US-50,Chicago,IL,0,NaN\n")
    with pytest.raises(CommandError):
        call_command("load_fuel_data", file=str(path))
    assert Station.objects.get().opis_id == 1


@pytest.mark.django_db(transaction=True)
def test_upgrade_corrects_v1_station_preserving_custom_price():
    s = Station.objects.create(
        pk=69057,
        city="Fairfield",
        state="IL",
        price="4.179",
        latitude=42.21919,
        longitude=-88.06147,
    )
    call_command("load_fuel_data", bootstrap=True)
    s.refresh_from_db()
    assert abs(s.latitude - 38.38) < 0.05 and s.price == Decimal("4.179")
    version = cache.get("prices-version")
    assert version
    call_command("load_fuel_data", bootstrap=True)
    assert cache.get("prices-version") == version and Station.objects.count() == 1
