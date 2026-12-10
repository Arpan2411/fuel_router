import io
import time
import pandas as pd
import requests

df = pd.read_csv("fuel-prices-for-be-assessment.csv")
df = df.sort_values("Retail Price").drop_duplicates(subset=["OPIS Truckstop ID"], keep="first").copy()

# Filter out obvious non-street highway exits (like "I-44, EXIT 283") so Census doesn't stall on them
has_street_num = df["Address"].str.match(r"^\d+\s+", na=False)
street_df = df[has_street_num].copy()

coords = {}
CHUNK_SIZE = 500
url = "https://geocoding.geo.census.gov/geocoder/locations/addressbatch"
headers = {"User-Agent": "FuelOptimizerAssessment/1.0"}

for start in range(0, len(street_df), CHUNK_SIZE):
    chunk = street_df.iloc[start : start + CHUNK_SIZE]
    batch_df = pd.DataFrame({
        "id": chunk["OPIS Truckstop ID"],
        "street": chunk["Address"].str.replace(",", " ", regex=False),
        "city": chunk["City"],
        "state": chunk["State"],
        "zip": "",
    })

    csv_buffer = io.StringIO()
    batch_df.to_csv(csv_buffer, index=False, header=False)
    csv_buffer.seek(0)

    print(f"Sending rows {start} to {start + len(chunk)}...")
    try:
        resp = requests.post(
            url,
            files={"addressFile": ("addresses.csv", csv_buffer, "text/csv")},
            data={"benchmark": "Public_AR_Current"},
            headers=headers,
            timeout=(15, 180),  # 15s connect, 180s read
        )
        resp.raise_for_status()
        for line in resp.text.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) >= 6 and parts[2] == "Match":
                opis_id = int(parts[0])
                lon, lat = map(float, parts[5].split(","))
                coords[opis_id] = (lat, lon)
    except requests.RequestException as e:
        print(f"Chunk {start} failed: {e}")

    time.sleep(1)

print(f"Matched {len(coords)} exact street addresses.")