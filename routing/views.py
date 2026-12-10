# routing/views.py
import json
from functools import lru_cache
import requests
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from .optimizer import engine


def custom_404(request, exception=None):
    return JsonResponse(
        {
            "error": "Endpoint not found.",
            "requested_path": request.path,
            "available_endpoints": {
                "route_optimizer": "/api/route/?start=<City, ST>&end=<City, ST>"
            },
        },
        status=404,
    )


def custom_500(request):
    return JsonResponse(
        {"error": "Internal server error. Please try again."},
        status=500,
    )

def validate_us_coords(lat: float, lon: float, label: str):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"Invalid latitude/longitude values for '{label}'.")
    if not (24.0 <= lat <= 50.0 and -125.0 <= lon <= -66.0):
        raise ValueError(f"Location '{label}' must be within the contiguous USA.")


@lru_cache(maxsize=512)
def resolve_location(query: str) -> tuple[float, float]:
    """Resolves 'lat,lon' or 'City, ST' from RAM first, falling back to Nominatim once."""
    q = query.strip()

    if "," in q:
        parts = [p.strip() for p in q.split(",")]
        if len(parts) == 2:
            try:
                return float(parts[0]), float(parts[1])
            except ValueError:
                key = f"{parts[0].lower()}, {parts[1].lower()}"
                if key in engine.city_lookup:
                    return engine.city_lookup[key]

    resp = requests.get(
        "https://nominatim.openstreetmap.org/search",
        params={"q": f"{q}, USA", "format": "json", "limit": 1},
        headers={"User-Agent": "FuelRouteOptimizer/1.0"},
        timeout=5,
    )
    resp.raise_for_status()
    results = resp.json()
    if not results:
        raise ValueError(f"Location not found in USA: {query}")
    return float(results[0]["lat"]), float(results[0]["lon"])


@lru_cache(maxsize=256)
def cached_osrm_route(start_coords: tuple[float, float], end_coords: tuple[float, float]):
    return engine.get_osrm_route(start_coords, end_coords)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def route_plan(request):
    if request.method == "POST":
        try:
            body = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON body."}, status=400)
        start_param = str(body.get("start", "")).strip()
        end_param = str(body.get("end", "")).strip()
    else:
        start_param = request.GET.get("start", "").strip()
        end_param = request.GET.get("end", "").strip()

    if not start_param or not end_param:
        return JsonResponse(
            {"error": "Provide 'start' and 'end' (e.g. ?start=Dallas, TX&end=Chicago, IL)"},
            status=400,
        )

    try:
        start_coords = resolve_location(start_param)
        end_coords = resolve_location(end_param)

        validate_us_coords(*start_coords, start_param)
        validate_us_coords(*end_coords, end_param)

        _, encoded_poly, route_points = cached_osrm_route(start_coords, end_coords)

        candidates, total_miles = engine.find_candidate_stations(route_points, corridor_miles=15.0)
        summary = engine.optimize_fuel_stops(candidates, total_miles)

        geojson_features = [
            {
                "type": "Feature",
                "properties": {"type": "route", "distance_miles": summary["total_distance_miles"]},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[lon, lat] for lat, lon in route_points],
                },
            }
        ]
        for idx, stop in enumerate(summary["fuel_stops"], start=1):
            geojson_features.append({
                "type": "Feature",
                "properties": {
                    "stop_number": idx,
                    "name": stop["truckstop_name"],
                    "price_per_gallon": stop["price_per_gallon"],
                    "gallons_purchased": stop["gallons_purchased"],
                    "cost_usd": stop["cost"],
                },
                "geometry": {
                    "type": "Point",
                    "coordinates": [stop["lon"], stop["lat"]],
                },
            })

        return JsonResponse({
            "start": start_param,
            "end": end_param,
            **summary,
            "encoded_polyline": encoded_poly,
            "map_geojson": {
                "type": "FeatureCollection",
                "features": geojson_features,
            },
        })

    except ValueError as e:
        return JsonResponse({"error": str(e)}, status=400)
    except Exception as e:
        return JsonResponse({"error": f"Routing failed: {str(e)}"}, status=502)