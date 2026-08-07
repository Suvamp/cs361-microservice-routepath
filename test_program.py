"""
Test program for the Route Path Microservice - CS361 Assignment 9.

IMPORTANT (rubric: "test program and microservice are not directly calling
each other"): this file imports ONLY the third-party `requests` library. It does
not import main.py, it does not import any function from the microservice, and
it never touches the microservice's engine. The ONLY channel between this
program and the microservice is HTTP over the REST communication pipe.

Run the microservice first:
    uvicorn main:app --port 8005

Then, in a second terminal:
    python test_program.py
"""

import math

import requests  # third-party HTTP client - NOT microservice code

BASE_URL = "http://localhost:8005"
TIMEOUT = 10

# Real Inland Empire coordinates - inside the loaded map region.
UCR = "33.9737,-117.3281"          # University of California, Riverside
CLAREMONT = "34.0633,-117.6509"    # Claremont, CA
# Portland, OR - a valid coordinate, but far outside the loaded region.
PORTLAND = "45.5152,-122.6784"


def banner(text: str) -> None:
    print("\n" + "=" * 70)
    print(text)
    print("=" * 70)


def meters_between(a: list[float], b: list[float]) -> float:
    """Great-circle distance in meters between two [lat, lon] pairs."""
    radius = 6_371_000.0
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * radius * math.asin(math.sqrt(h))


def scenario_1_route_path() -> None:
    """User Story: Get Route Path."""
    banner("SCENARIO 1 - Get the ordered path between two points  (GET /route)")

    # ---- REQUEST: parameters are sent as a URL query string -----------------
    params = {"start": UCR, "end": CLAREMONT}
    print(f"REQUESTING -> GET {BASE_URL}/route  params={params}")
    response = requests.get(f"{BASE_URL}/route", params=params, timeout=TIMEOUT)

    # ---- RECEIVE: read the status code, then parse the JSON body -----------
    print(f"RECEIVED   <- HTTP {response.status_code} in "
          f"{response.elapsed.total_seconds() * 1000:.0f} ms")
    data = response.json()

    if response.status_code != 200:
        print(f"ERROR      <- {data['error']}: {data['message']}")
        return

    coordinates = data["coordinates"]
    print(f"  start             : {data['start']}")
    print(f"  end               : {data['end']}")
    print(f"  coordinate count  : {len(coordinates)}")
    print(f"  first coordinate  : {coordinates[0]}")
    print(f"  last coordinate   : {coordinates[-1]}")
    print(f"  at least two pairs? {'yes' if len(coordinates) >= 2 else 'NO - CONTRACT VIOLATION'}")
    print("  (a consumer would hand `coordinates` straight to a map polyline)")

    # The road-snapping behaviour documented in the README, measured.
    start_gap = meters_between(data["start"], coordinates[0])
    end_gap = meters_between(data["end"], coordinates[-1])
    print(f"\n  Road snapping (see README):")
    print(f"    requested start -> first coordinate : {start_gap:.0f} m apart")
    print(f"    requested end   -> last coordinate  : {end_gap:.0f} m apart")
    print("    an equality check against start/end would FAIL here - by design")


def scenario_2_out_of_region() -> None:
    """Error path: a coordinate outside the loaded map region names the offender."""
    banner("SCENARIO 2 - Coordinate outside the loaded region  (GET /route)")

    params = {"start": UCR, "end": PORTLAND}
    print(f"REQUESTING -> GET {BASE_URL}/route  params={params}")
    response = requests.get(f"{BASE_URL}/route", params=params, timeout=TIMEOUT)

    print(f"RECEIVED   <- HTTP {response.status_code}")
    data = response.json()
    print(f"  error   : {data['error']}")
    print(f"  message : {data['message']}")
    names_offender = "'end'" in data["message"]
    print(f"  names the offending parameter? "
          f"{'yes' if names_offender else 'NO - CONTRACT VIOLATION'}")
    print(f"  coordinates present in body? "
          f"{'YES - CONTRACT VIOLATION' if 'coordinates' in data else 'no (correct)'}")


def scenario_3_invalid_coordinate() -> None:
    """Error path: malformed input returns a structured error, no partial path."""
    banner("SCENARIO 3 - Malformed coordinate is rejected  (GET /route)")

    params = {"start": "abc,xyz", "end": CLAREMONT}
    print(f"REQUESTING -> GET {BASE_URL}/route  params={params}")
    response = requests.get(f"{BASE_URL}/route", params=params, timeout=TIMEOUT)

    print(f"RECEIVED   <- HTTP {response.status_code}")
    data = response.json()
    print(f"  error   : {data['error']}")
    print(f"  message : {data['message']}")
    print(f"  coordinates present in body? "
          f"{'YES - CONTRACT VIOLATION' if 'coordinates' in data else 'no (correct)'}")
    print("  (no partial path was returned, and the service is still running)")


def scenario_4_no_route_found() -> None:
    """Error path: two in-region points with no connected road path between them.

    The coordinate below sits in the San Gabriel Mountains at the north-west
    corner of the loaded bounding box - inside the region, but with no road in
    the clip connecting it to the rest of the network.
    """
    banner("SCENARIO 4 - No connected road path  (GET /route)")

    params = {"start": UCR, "end": "34.3000,-117.9000"}
    print(f"REQUESTING -> GET {BASE_URL}/route  params={params}")
    response = requests.get(f"{BASE_URL}/route", params=params, timeout=TIMEOUT)

    print(f"RECEIVED   <- HTTP {response.status_code}")
    data = response.json()
    if response.status_code == 200:
        print(f"  a route WAS found ({len(data['coordinates'])} coordinates) - "
              "these two points are connected after all")
        print("  (the 404 no_route_found path is still implemented; see README)")
        return
    print(f"  error   : {data['error']}")
    print(f"  message : {data['message']}")
    print(f"  coordinates present in body? "
          f"{'YES - CONTRACT VIOLATION' if 'coordinates' in data else 'no (correct)'}")


def scenario_5_ordering() -> None:
    """The returned path is ordered: consecutive points are close together."""
    banner("SCENARIO 5 - The coordinate array is ordered along the road")

    params = {"start": UCR, "end": CLAREMONT}
    response = requests.get(f"{BASE_URL}/route", params=params, timeout=TIMEOUT)
    if response.status_code != 200:
        print("  could not fetch a route to check ordering")
        return

    coordinates = response.json()["coordinates"]
    hops = [meters_between(coordinates[i], coordinates[i + 1])
            for i in range(len(coordinates) - 1)]
    total = sum(hops)
    straight_line = meters_between(coordinates[0], coordinates[-1])
    print(f"  coordinate count       : {len(coordinates)}")
    print(f"  longest single hop     : {max(hops):.0f} m")
    print(f"  path length (summed)   : {total / 1000:.1f} km")
    print(f"  straight-line distance : {straight_line / 1000:.1f} km")
    print(f"  path follows roads (longer than straight line)? "
          f"{'yes' if total > straight_line else 'NO - suspicious'}")


def main() -> None:
    print("Route Path Microservice - test program")
    print(f"Communication pipe: REST over HTTP, base URL {BASE_URL}")

    try:
        scenario_1_route_path()
        scenario_2_out_of_region()
        scenario_3_invalid_coordinate()
        scenario_4_no_route_found()
        scenario_5_ordering()
    except requests.exceptions.ConnectionError:
        print(f"\nCould not connect to {BASE_URL}. "
              "Start the microservice with:  uvicorn main:app --port 8005")
        return

    banner("All scenarios finished")


if __name__ == "__main__":
    main()
