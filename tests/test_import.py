from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Station
from app.services.trip_cache import cache, key
from scripts.load_fuel_data import CommandError, load_fuel_data

pytestmark = pytest.mark.usefixtures("db", "isolated_cache")


def test_supplied_data_reload(capsys):
    for _ in range(2):
        before = cache.get(key("prices-version"))
        load_fuel_data()
        assert before != cache.get(key("prices-version"))
        assert (
            "Non-US rows: 620. Duplicate US rows: 905. Unmatched stations: 0"
            in capsys.readouterr().out
        )
        with SessionLocal() as session:
            assert session.scalar(select(func.count()).select_from(Station)) == 6626
            assert session.scalar(select(Station).filter_by(state="ON")) is None
            assert session.get(Station, 1653).price == Decimal("3.569")


def test_bad_load_preserves_data_and_reports_unknown(tmp_path, capsys):
    header = (
        "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"
    )
    path = tmp_path / "sample.csv"
    path.write_text(
        header + "1,First,US-50, Chicago ,IL,0,3\n2,Other,US-50,Unknownville,IL,0,3\n"
    )
    load_fuel_data(file=path)
    assert "Unknownville" in capsys.readouterr().err
    path.write_text(header + "3,Invalid,US-50,Chicago,IL,0,NaN\n")
    with pytest.raises(CommandError):
        load_fuel_data(file=path)
    with SessionLocal() as session:
        assert session.scalars(select(Station.opis_id)).one() == 1


def test_upgrade_corrects_v1_station_preserving_custom_price(add_station):
    add_station(
        opis_id=69057,
        city="Fairfield",
        state="IL",
        price=Decimal("4.179"),
        latitude=42.21919,
        longitude=-88.06147,
    )
    load_fuel_data(bootstrap=True)
    with SessionLocal() as session:
        s = session.get(Station, 69057)
        assert abs(s.latitude - 38.38) < 0.05 and s.price == Decimal("4.179")
    version = cache.get(key("prices-version"))
    assert version
    load_fuel_data(bootstrap=True)
    with SessionLocal() as session:
        assert (
            cache.get(key("prices-version")) == version
            and session.scalar(select(func.count()).select_from(Station)) == 1
        )
