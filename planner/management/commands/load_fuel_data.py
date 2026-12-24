"""Validate the complete file before replacing the current station snapshot."""

import csv
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from planner.models import Station
from planner.services.places import DATA, STATES, find_city
from planner.services.trip_cache import invalidate_plans


def read_prices(path):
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
    return prices.values(), excluded, duplicates


def match_stations(stations):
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


@transaction.atomic
def refresh_coordinates():
    # Existing volumes may contain custom prices. Only update their positions.
    changed = []
    for station in Station.objects.all():
        place = find_city(station.city, station.state)
        if place and (place.lat, place.lng) != (station.latitude, station.longitude):
            station.latitude, station.longitude = place.lat, place.lng
            changed.append(station)
    if changed:
        Station.objects.bulk_update(changed, ["latitude", "longitude"], batch_size=500)
        transaction.on_commit(invalidate_plans)
    return len(changed)


class Command(BaseCommand):
    help = "Replace US stations with the cheapest row per OPIS ID."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file", default=DATA / "fuel-prices-for-be-assessment.csv"
        )
        parser.add_argument(
            "--bootstrap",
            action="store_true",
            help="Initial load or refresh coordinates while preserving existing prices",
        )
        parser.add_argument(
            "--if-empty", action="store_true", help="Skip an already populated table"
        )

    def handle(self, *args, **options):
        if options["bootstrap"] and Station.objects.exists():
            self.stdout.write(
                f"Refreshed {refresh_coordinates()} station coordinates. Prices unchanged."
            )
            return
        if options["if_empty"] and Station.objects.exists():
            self.stdout.write("Stations already loaded.")
            return
        stations, excluded, duplicates = read_prices(options["file"])
        matched, missing = match_stations(stations)
        # Readers see either the old snapshot or the complete replacement.
        # Invalidate cached prices only after PostgreSQL makes the changes visible.
        with transaction.atomic():
            Station.objects.all().delete()
            Station.objects.bulk_create(matched, batch_size=1000)
            transaction.on_commit(invalidate_plans)
        self.stdout.write(
            f"Loaded {len(matched)} stations. Non-US rows: {excluded}. "
            f"Duplicate US rows: {duplicates}. Unmatched stations: {len(missing)}."
        )
        for entry in missing:
            self.stderr.write(entry)
