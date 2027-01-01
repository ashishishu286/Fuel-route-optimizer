"""Validate the complete file before replacing the current station snapshot."""

import argparse
import csv
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Station
from app.services.places import DATA, STATES, find_city
from app.services.trip_cache import invalidate_plans


class CommandError(ValueError):
    pass


def read_prices(path: Path) -> tuple[list[Station], int, int]:
    prices = {}
    excluded = duplicates = 0
    with open(path, newline="", encoding="utf-8-sig") as source:
        for line, row in enumerate(csv.DictReader(source), start=2):
            try:
                state = row["State"].strip().upper()
                if state not in STATES:
                    excluded += 1
                    continue
                opis_id = int(row["OPIS Truckstop ID"])
                price = Decimal(row["Retail Price"])
                if (
                    not price.is_finite()
                    or price <= 0
                    or price.as_tuple().exponent < -8
                ):
                    raise ValueError("Invalid retail price")
                if opis_id in prices:
                    duplicates += 1
                    if prices[opis_id].price <= price:
                        continue
                prices[opis_id] = Station(
                    opis_id=opis_id,
                    name=row["Truckstop Name"].strip(),
                    address=row["Address"].strip(),
                    city=" ".join(row["City"].split()),
                    state=state,
                    price=price,
                )
            except (
                KeyError,
                AttributeError,
                TypeError,
                InvalidOperation,
                ValueError,
            ) as exc:
                raise CommandError(f"Invalid CSV row {line}: {exc}") from exc
    return list(prices.values()), excluded, duplicates


def match_stations(stations: list[Station]) -> tuple[list[Station], list[str]]:
    """Resolve each distinct ID once, after duplicate prices have been merged."""
    matched, missing = [], []
    for station in stations:
        place = find_city(station.city, station.state)
        if place is None:
            missing.append(f"{station.opis_id} {station.city}, {station.state}")
            continue
        station.latitude, station.longitude = place.lat, place.lng
        matched.append(station)
    if not matched:
        raise CommandError(
            f"No US stations matched ({len(missing)} unmatched). No changes made."
        )
    return matched, missing


def refresh_coordinates(db: Session) -> int:
    """Preserve prices even on a volume populated from a custom CSV."""
    changes = []
    for row in db.scalars(select(Station)):
        place = find_city(row.city, row.state)
        if place and (place.lat, place.lng) != (row.latitude, row.longitude):
            changes.append(
                dict(opis_id=row.opis_id, latitude=place.lat, longitude=place.lng)
            )
    for i in range(0, len(changes), 500):
        db.execute(update(Station), changes[i : i + 500])
    return len(changes)


def load_fuel_data(
    file: Path = DATA / "fuel-prices-for-be-assessment.csv",
    *,
    bootstrap: bool = False,
    if_empty: bool = False,
) -> None:
    if bootstrap or if_empty:
        with SessionLocal.begin() as db:
            populated = db.scalar(select(Station.opis_id).limit(1)) is not None
            if populated and bootstrap:
                changed = refresh_coordinates(db)
        if populated:
            if not bootstrap:
                print("Stations already loaded.")
                return
            if changed:
                invalidate_plans()
            print(f"Refreshed {changed} station coordinates. Prices unchanged.")
            return

    rows, excluded, duplicates = read_prices(file)
    stations, missing = match_stations(rows)
    # Validate first. A failed insert rolls back the delete in the same transaction.
    with SessionLocal.begin() as db:
        db.execute(delete(Station))
        for i in range(0, len(stations), 1000):
            db.add_all(stations[i : i + 1000])
            db.flush()

    # A new price version must never be visible before the new rows commit.
    invalidate_plans()
    print(
        f"Loaded {len(stations)} stations. Non-US rows: {excluded}. "
        f"Duplicate US rows: {duplicates}. Unmatched stations: {len(missing)}."
    )
    for entry in missing:
        print(entry, file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import US stations at their lowest observed price."
    )
    parser.add_argument(
        "--file", type=Path, default=DATA / "fuel-prices-for-be-assessment.csv"
    )
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="Load once or refresh existing coordinates",
    )
    parser.add_argument(
        "--if-empty", action="store_true", help="Skip an already populated table"
    )
    try:
        load_fuel_data(**vars(parser.parse_args()))
    except (CommandError, OSError) as exc:
        parser.exit(1, f"CommandError: {exc}\n")


if __name__ == "__main__":
    main()
