# Fuel Route Optimizer API

A fast, low-latency Django REST API that calculates the most cost-effective refueling stops along any driving route within the contiguous USA.

Given a start and end location, the API finds the driving route, identifies fuel stations along the corridor using a 500-mile vehicle range (at 10 MPG), optimizes refueling quantities based on retail fuel prices, and returns the route geometry (GeoJSON + encoded polyline), optimal stops, and total trip fuel cost.

---

## Key Design Choices

- **Minimal External API Calls:** Each uncached request makes **only 1 external routing call** to the public OSRM API (and 0 geocoding calls if the start/end cities exist in the local dataset or are passed as `lat,lon`). Repeated requests are cached in memory via `lru_cache`.
- **Pre-Seeded SQLite + In-Memory Spatial Index:** The raw CSV (`8,151` rows) was deduplicated by OPIS Truckstop ID (`6,626` unique stations) and geocoded offline into `db.sqlite3`. When Django starts up, all stations are loaded into a 3D `scipy.spatial.cKDTree` in RAM, keeping corridor searches and fuel optimization under ~5 ms.
- **Lookahead Fuel Optimization:** Assumes the vehicle starts with a full tank (500 miles / 50 gallons). At each stop, the algorithm checks if a cheaper station is reachable within the next 500 miles—buying just enough fuel to reach that cheaper station, or filling up completely at local price minimums.

---

## Tech Stack

- **Python** 3.12+
- **Django** 6.1.4
- **Routing & Geocoding:** OSRM (public driving API), Nominatim (fallback geocoding), `pgeocode` (offline dataset seeding)
- **Spatial & Math:** `scipy` (`cKDTree`), `numpy`, `polyline`, `pandas`

---

## Local Setup & Running the Server

### 1. Clone the repository
```bash
git clone https://github.com/Arpan2411/fuel_router.gityour-repo-url
or using SSH
git clone git@github.com:Arpan2411/fuel_router.git
cd fuel_router
```

### 2. Create and activate a virtual environment

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Windows (PowerShell):**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Run the development server
The repository already includes the pre-populated `db.sqlite3` database with all geocoded fuel stations, so no extra data import step is required:

```bash
python manage.py runserver
```

*(Optional: If you ever want to rebuild the database from the raw CSV file, run `python manage.py migrate` followed by `python manage.py load_fuel_data`.)*

---

## API Usage

**Endpoint:** `GET` or `POST` `/api/route/`

You can pass locations either as `"City, ST"` (e.g., `"Dallas, TX"`) or as coordinates `"lat,lon"` (e.g., `"32.7767,-96.7970"`).

### Example `GET` Request
```bash
curl "[http://127.0.0.1:8000/api/route/?start=Los%20Angeles,%20CA&end=New%20York,%20NY](http://127.0.0.1:8000/api/route/?start=Los%20Angeles,%20CA&end=New%20York,%20NY)"
```

### Example `POST` Request
```bash
curl -X POST [http://127.0.0.1:8000/api/route/](http://127.0.0.1:8000/api/route/) \
  -H "Content-Type: application/json" \
  -d '{"start": "Dallas, TX", "end": "Chicago, IL"}'
```

### Sample Response
```json
{
  "start": "Dallas, TX",
  "end": "Chicago, IL",
  "total_distance_miles": 967.42,
  "total_fuel_cost_usd": 146.85,
  "total_gallons_needed": 96.74,
  "fuel_stops_count": 2,
  "fuel_stops": [
    {
      "truckstop_name": "LOVES TRAVEL STOP #412",
      "address": "I-44, EXIT 140, Strafford, MO",
      "lat": 37.2711,
      "lon": -93.1182,
      "mile_marker": 462.15,
      "price_per_gallon": 2.989,
      "gallons_purchased": 46.22,
      "cost": 138.15
    }
  ],
  "encoded_polyline": "u{~vFvyys@...",
  "map_geojson": {
    "type": "FeatureCollection",
    "features": []
  }
}
```

---

## Project Structure

```text
fuel_router/
├── manage.py
├── db.sqlite3                              # Pre-populated SQLite DB with geocoded stations
├── requirements.txt
├── fuel-prices-for-be-assessment.csv       # Original fuel dataset
├── fuel_router/
│   ├── settings.py
│   └── urls.py
└── routing/
    ├── apps.py                             # Loads station KDTree into RAM on startup
    ├── models.py                           # FuelStation model
    ├── optimizer.py                        # OSRM client, KDTree filter, and fuel optimizer
    ├── views.py                            # GET/POST endpoint, validation, and GeoJSON builder
    └── management/commands/
        └── load_fuel_data.py               # One-time offline CSV geocoding & DB loader
```