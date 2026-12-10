import pandas as pd
import pgeocode
from django.core.management.base import BaseCommand
from routing.models import FuelStation


class Command(BaseCommand):
    help = "Deduplicates fuel CSV, geocodes offline via pgeocode, and saves to SQLite"

    def add_arguments(self, parser):
        parser.add_argument(
            "--csv",
            type=str,
            default="fuel-prices-for-be-assessment.csv",
            help="Path to the fuel prices CSV file",
        )

    def handle(self, *args, **options):
        csv_path = options["csv"]
        self.stdout.write(f"Reading {csv_path}...")
        df = pd.read_csv(csv_path)

        # 1. Deduplicate by OPIS Truckstop ID keeping lowest price (8,151 -> 6,738 rows)
        df = (
            df.sort_values("Retail Price")
            .drop_duplicates(subset=["OPIS Truckstop ID"], keep="first")
            .copy()
        )

        # 2. Load offline US GeoNames city/postal dataset (downloads ~1MB once, cached locally)
        self.stdout.write("Building offline US (City, State) coordinate lookup...")
        nomi = pgeocode.Nominatim("us")
        geo_df = nomi._data.dropna(subset=["place_name", "state_code", "latitude", "longitude"]).copy()
        geo_df["city_key"] = geo_df["place_name"].str.strip().str.lower()
        geo_df["state_key"] = geo_df["state_code"].str.strip().str.upper()

        city_coords = (
            geo_df.groupby(["city_key", "state_key"])[["latitude", "longitude"]]
            .mean()
            .to_dict("index")
        )

        # Also build a state centroid fallback just in case a small town spelling differs
        state_coords = (
            geo_df.groupby("state_key")[["latitude", "longitude"]]
            .mean()
            .to_dict("index")
        )

        stations_to_create = []
        exact_city_matches = 0
        fallback_matches = 0

        for _, row in df.iterrows():
            c_key = str(row["City"]).strip().lower()
            s_key = str(row["State"]).strip().upper()

            match = city_coords.get((c_key, s_key))
            if match:
                exact_city_matches += 1
            else:
                match = state_coords.get(s_key)
                if not match:
                    continue
                fallback_matches += 1

            stations_to_create.append(
                FuelStation(
                    opis_id=int(row["OPIS Truckstop ID"]),
                    name=str(row["Truckstop Name"]).strip(),
                    address=str(row["Address"]).strip(),
                    city=str(row["City"]).strip(),
                    state=s_key,
                    rack_id=int(row["Rack ID"]),
                    retail_price=float(row["Retail Price"]),
                    lat=round(float(match["latitude"]), 6),
                    lon=round(float(match["longitude"]), 6),
                )
            )

        FuelStation.objects.all().delete()
        FuelStation.objects.bulk_create(stations_to_create, batch_size=1000)

        self.stdout.write(
            self.style.SUCCESS(
                f"Done! Saved {len(stations_to_create)} stations to db.sqlite3 "
                f"({exact_city_matches} city matches, {fallback_matches} state fallbacks)."
            )
        )