"""
Route Path Microservice - CS361 Big Pool (Microservice 3)
Map Questers: Kevin McDougal, Suvam Patel

Runs as a standalone HTTP service. Consumers call it over REST/HTTP and receive
JSON. Nothing in this file is imported by consumers, and this file imports
nothing from any consumer's main program or from any sibling microservice.

Endpoints:
    GET /route?start=<lat,lon>&end=<lat,lon>
    GET /health

Run:
    uvicorn main:app --port 8005 --reload
"""

import os
import time

import httpx
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

# ---------------------------------------------------------------------------
# Configuration - the routing engine this service calls.
# Override with environment variables if your Docker ports differ.
# ---------------------------------------------------------------------------
VALHALLA_URL = os.getenv("VALHALLA_URL", "http://localhost:8002")
ENGINE_TIMEOUT = float(os.getenv("ENGINE_TIMEOUT", "8.0"))

# The Inland Empire clip of the SoCal OSM extract is the only region loaded
# into the routing engine. A coordinate outside it is not a routing failure -
# there is simply no map data there - so it is rejected up front with a
# message naming the offending parameter, rather than surfacing later as a
# confusing "no route found".
REGION_MIN_LON, REGION_MIN_LAT = -117.95, 33.65
REGION_MAX_LON, REGION_MAX_LAT = -116.75, 34.35

app = FastAPI(title="Route Path Microservice", version="1.0.0")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def error(status: int, code: str, message: str) -> JSONResponse:
    """Every failure leaves through here, so consumers can branch on status
    code alone and always find an `error` field in the body."""
    return JSONResponse(status_code=status, content={"error": code, "message": message})


def parse_coordinate(raw: str, name: str) -> tuple[float, float]:
    """Parse a 'lat,lon' string. Raises ValueError with a consumer-facing message."""
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 2:
        raise ValueError(f"Parameter '{name}' must be formatted as 'lat,lon'.")
    try:
        lat, lon = float(parts[0]), float(parts[1])
    except ValueError:
        raise ValueError(f"Parameter '{name}' must contain two numbers, e.g. '33.9737,-117.3281'.")
    if not -90.0 <= lat <= 90.0:
        raise ValueError(f"Latitude in '{name}' must be between -90 and 90.")
    if not -180.0 <= lon <= 180.0:
        raise ValueError(f"Longitude in '{name}' must be between -180 and 180.")
    return lat, lon


def check_in_region(lat: float, lon: float, name: str) -> None:
    """Raise ValueError naming the offending coordinate if it falls outside the
    loaded Inland Empire map region."""
    if not (REGION_MIN_LAT <= lat <= REGION_MAX_LAT and REGION_MIN_LON <= lon <= REGION_MAX_LON):
        raise ValueError(
            f"Coordinate '{name}' ({lat},{lon}) is outside the loaded Inland Empire "
            f"region, which spans latitude {REGION_MIN_LAT} to {REGION_MAX_LAT} and "
            f"longitude {REGION_MIN_LON} to {REGION_MAX_LON}. No map data is loaded "
            f"for that location."
        )


def decode_polyline(encoded: str, precision: int = 6) -> list[list[float]]:
    """Decode an encoded polyline into [[lat, lon], ...].

    NOTE: Valhalla encodes shapes at precision 6 (1e-6), not the Google
    default of 5 (1e-5). Using 5 here silently produces coordinates off the
    coast of Africa, so the factor is explicit.
    """
    factor = float(10**precision)
    coordinates: list[list[float]] = []
    index = 0
    lat = 0
    lon = 0
    length = len(encoded)

    while index < length:
        for is_longitude in (False, True):
            result = 0
            shift = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if is_longitude:
                lon += delta
            else:
                lat += delta
        coordinates.append([round(lat / factor, 6), round(lon / factor, 6)])

    return coordinates


@app.middleware("http")
async def log_elapsed(request: Request, call_next):
    """Prints elapsed milliseconds per request. Used to demonstrate the
    Responsiveness non-functional requirement (< 3000 ms) on camera."""
    started = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - started) * 1000
    print(f"[routepath-ms] {request.method} {request.url.path} -> "
          f"{response.status_code} in {elapsed_ms:.0f} ms")
    response.headers["X-Elapsed-Ms"] = f"{elapsed_ms:.0f}"
    return response


# ---------------------------------------------------------------------------
# User Story: Get Route Path
# ---------------------------------------------------------------------------
@app.get("/route")
async def route(
    start: str = Query(default="", description="Start coordinate as 'lat,lon'"),
    end: str = Query(default="", description="End coordinate as 'lat,lon'"),
):
    if not start.strip() or not end.strip():
        return error(400, "missing_parameter", "Parameters 'start' and 'end' are both required.")

    try:
        start_lat, start_lon = parse_coordinate(start, "start")
        end_lat, end_lon = parse_coordinate(end, "end")
    except ValueError as exc:
        # No partial path is returned - the request stops here.
        return error(400, "invalid_coordinate", str(exc))

    try:
        check_in_region(start_lat, start_lon, "start")
        check_in_region(end_lat, end_lon, "end")
    except ValueError as exc:
        return error(400, "out_of_region", str(exc))

    payload = {
        "locations": [
            {"lat": start_lat, "lon": start_lon},
            {"lat": end_lat, "lon": end_lon},
        ],
        "costing": "auto",
        "directions_options": {"units": "kilometers"},
    }

    try:
        async with httpx.AsyncClient(timeout=ENGINE_TIMEOUT) as client:
            resp = await client.post(f"{VALHALLA_URL}/route", json=payload)
    except httpx.HTTPError as exc:
        return error(502, "routing_engine_unavailable", f"Could not reach the routing engine: {exc}")

    if resp.status_code != 200:
        # No connected road path between the two points. No coordinate array
        # is returned alongside this error.
        return error(404, "no_route_found", "The routing engine could not build a route between those points.")

    legs = resp.json().get("trip", {}).get("legs", [])
    if not legs:
        return error(404, "no_route_found", "The routing engine returned no route legs.")

    coordinates: list[list[float]] = []
    for leg in legs:
        points = decode_polyline(leg.get("shape", ""), precision=6)
        # Drop the duplicated join point between consecutive legs.
        coordinates.extend(points[1:] if coordinates else points)

    if len(coordinates) < 2:
        return error(404, "no_route_found", "The routing engine returned a path with fewer than two points.")

    return {
        "start": [start_lat, start_lon],
        "end": [end_lat, end_lon],
        "coordinates": coordinates,
    }


# ---------------------------------------------------------------------------
# Convenience endpoint - not part of the communication contract
# ---------------------------------------------------------------------------
@app.get("/health")
async def health():
    status = {"service": "ok", "valhalla": "unknown"}
    async with httpx.AsyncClient(timeout=3.0) as client:
        try:
            r = await client.get(f"{VALHALLA_URL}/status")
            status["valhalla"] = "ok" if r.status_code < 500 else f"http {r.status_code}"
        except httpx.HTTPError:
            status["valhalla"] = "unreachable"
    return status
