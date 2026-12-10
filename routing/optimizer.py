# routing/optimizer.py
import json
import math
import numpy as np
import polyline
import requests
from scipy.spatial import cKDTree
from pathlib import Path

EARTH_RADIUS_MILES = 3958.8
MAX_RANGE_MILES = 500.0
MPG = 10.0
TANK_GALLONS = MAX_RANGE_MILES / MPG  # 50.0 gallons

class FuelRouteEngine:
    def __init__(self):
        self.stations = []
        self.tree = None
        self.city_lookup = {}

    def load_from_db(self):
        from .models import FuelStation

        qs = FuelStation.objects.all().values(
            "opis_id", "name", "address", "city", "state", "retail_price", "lat", "lon"
        )
        self.stations = list(qs)
        if not self.stations:
            return

        coords_rad = np.radians([[s["lat"], s["lon"]] for s in self.stations])
        x = np.cos(coords_rad[:, 0]) * np.cos(coords_rad[:, 1])
        y = np.cos(coords_rad[:, 0]) * np.sin(coords_rad[:, 1])
        z = np.sin(coords_rad[:, 0])
        self.tree = cKDTree(np.column_stack([x, y, z]))

        for s in self.stations:
            key = f"{s['city'].lower()}, {s['state'].lower()}"
            self.city_lookup[key] = (s["lat"], s["lon"])

    @staticmethod
    def _latlon_to_xyz(lat, lon):
        lat_r, lon_r = math.radians(lat), math.radians(lon)
        return [
            math.cos(lat_r) * math.cos(lon_r),
            math.cos(lat_r) * math.sin(lon_r),
            math.sin(lat_r),
        ]

    @staticmethod
    def _haversine(lat1, lon1, lat2, lon2):
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(math.radians(lat1))
            * math.cos(math.radians(lat2))
            * math.sin(dlon / 2) ** 2
        )
        return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))

    def get_osrm_route(self, start_coords, end_coords):
        """
        Single external API call to OSRM.
        start_coords, end_coords: (lat, lon)
        """
        url = (
            f"http://router.project-osrm.org/route/v1/driving/"
            f"{start_coords[1]},{start_coords[0]};{end_coords[1]},{end_coords[0]}"
            f"?overview=full&geometries=polyline"
        )
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        route = data["routes"][0]
        total_miles = route["distance"] * 0.000621371
        points = polyline.decode(route["geometry"])  # list of (lat, lon)
        return total_miles, route["geometry"], points

    def find_candidate_stations(self, route_points, corridor_miles=10.0):
        """
        Samples route points every ~5 miles, queries KDTree for stations within corridor_miles,
        and maps each candidate station to its exact mile marker along the route.
        """

        if self.tree is None:
            self.load_from_db()
        # Build cumulative mile markers for route points
        cum_miles = [0.0]
        sampled_indices = [0]
        last_sampled_mile = 0.0

        for i in range(1, len(route_points)):
            d = self._haversine(*route_points[i - 1], *route_points[i])
            curr_mile = cum_miles[-1] + d
            cum_miles.append(curr_mile)
            if curr_mile - last_sampled_mile >= 5.0 or i == len(route_points) - 1:
                sampled_indices.append(i)
                last_sampled_mile = curr_mile

        total_route_miles = cum_miles[-1]

        # Query KDTree in batch for all sampled route points
        query_xyz = [self._latlon_to_xyz(*route_points[idx]) for idx in sampled_indices]
        chord_radius = 2 * math.sin(corridor_miles / (2 * EARTH_RADIUS_MILES))
        matches = self.tree.query_ball_point(query_xyz, r=chord_radius)

        # Map each unique station to its closest mile marker on the route
        station_mile_map = {}
        for sample_pos, station_indices in enumerate(matches):
            route_idx = sampled_indices[sample_pos]
            mile_marker = cum_miles[route_idx]
            r_lat, r_lon = route_points[route_idx]

            for s_idx in station_indices:
                dist_off_route = self._haversine(
                    r_lat, r_lon, self.stations[s_idx]["lat"], self.stations[s_idx]["lon"]
                )
                if s_idx not in station_mile_map or dist_off_route < station_mile_map[s_idx]["detour_miles"]:
                    station_mile_map[s_idx] = {
                        **self.stations[s_idx],
                        "mile_marker": round(mile_marker, 2),
                        "detour_miles": round(dist_off_route, 2),
                    }

        candidates = sorted(station_mile_map.values(), key=lambda x: x["mile_marker"])
        return candidates, total_route_miles

    def optimize_fuel_stops(self, candidates, total_miles):
        stops_selected = []
        current_mile = 0.0
        fuel_in_tank_miles = MAX_RANGE_MILES
        total_cost = 0.0
        idx = 0
        n = len(candidates)

        while current_mile + fuel_in_tank_miles < total_miles:
            reachable = []
            scan = idx
            while scan < n and candidates[scan]["mile_marker"] <= current_mile + MAX_RANGE_MILES:
                if candidates[scan]["mile_marker"] > current_mile:
                    reachable.append((scan, candidates[scan]))
                scan += 1

            if not reachable:
                raise ValueError(f"No fuel station found within 500 miles after mile {current_mile:.1f}")

            # FIXED: "retail_price" (lowercase) instead of "Retail Price"
            best_idx, best_station = min(reachable, key=lambda item: item[1]["retail_price"])

            dist_driven = best_station["mile_marker"] - current_mile
            fuel_in_tank_miles -= dist_driven
            current_mile = best_station["mile_marker"]
            idx = best_idx + 1

            cheaper_ahead = None
            for future_scan in range(idx, n):
                f_station = candidates[future_scan]
                if f_station["mile_marker"] > current_mile + MAX_RANGE_MILES:
                    break
                # FIXED: "retail_price" (lowercase)
                if f_station["retail_price"] < best_station["retail_price"]:
                    cheaper_ahead = f_station
                    break

            if cheaper_ahead:
                target_range_needed = cheaper_ahead["mile_marker"] - current_mile
            else:
                target_range_needed = min(MAX_RANGE_MILES, total_miles - current_mile)

            miles_to_buy = max(0.0, target_range_needed - fuel_in_tank_miles)
            gallons_bought = miles_to_buy / MPG
            # FIXED: "retail_price" (lowercase)
            cost = gallons_bought * best_station["retail_price"]

            fuel_in_tank_miles += miles_to_buy
            total_cost += cost

            if gallons_bought > 0:
                stops_selected.append({
                    # FIXED: lowercase SQLite field names ("name", "address", "city", "state", "retail_price")
                    "truckstop_name": best_station["name"],
                    "address": f"{best_station['address']}, {best_station['city']}, {best_station['state']}",
                    "lat": best_station["lat"],
                    "lon": best_station["lon"],
                    "mile_marker": best_station["mile_marker"],
                    "price_per_gallon": best_station["retail_price"],
                    "gallons_purchased": round(gallons_bought, 2),
                    "cost": round(cost, 2),
                })

        return {
            "total_distance_miles": round(total_miles, 2),
            "total_fuel_cost_usd": round(total_cost, 2),
            "total_gallons_needed": round(total_miles / MPG, 2),
            "fuel_stops_count": len(stops_selected),
            "fuel_stops": stops_selected,
        }

# Singleton instance loaded once when Django starts
engine = FuelRouteEngine()