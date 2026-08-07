# Route Path Microservice

**CS361 - Map Questers - Big Pool Microservice 3**
Implemented by Kevin McDougal and Suvam Patel

---

## 1. What this microservice does

The Route Path Microservice turns two coordinates into the **shape of the road between them** —
an ordered list of points you can draw on a map as a polyline.

| Capability | Endpoint | What it gives you |
| --- | --- | --- |
| **Route path** | `GET /route` | An ordered array of `[lat, lon]` pairs tracing the drivable road path from start to end |

Internally the service calls the off-the-shelf **Valhalla** routing engine and decodes its
encoded-polyline shape into plain `[lat, lon]` pairs. Consumers never talk to Valhalla directly
and never need to know it exists, nor how polyline encoding works.

This service returns **no distance and no duration**. If you need an ETA, use the Travel Time and
Distance Microservice (port 8004).

The service is **stateless**: every request carries everything needed to fulfill it, so requests
can be issued in any order and safely retried.

> ### Communication contract (frozen)
> This README section 2 through section 5 **is** the communication contract. Once published it will
> not change. Any future capability will be added as a new endpoint or a new optional parameter,
> never as a change to an existing field name, type, or status code.

---

## 2. How to REQUEST data from the microservice

**Communication pipe:** REST API over HTTP. Parameters are supplied as URL query strings.
**Base URL (local development):** `http://localhost:8005`
**Authentication:** none required for local development.

### `GET /route`

| Parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `start` | string `"lat,lon"` | **yes** | e.g. `33.9737,-117.3281` |
| `end` | string `"lat,lon"` | **yes** | e.g. `34.0633,-117.6509` |

### Example call - requesting data (Python)

```python
import requests

BASE_URL = "http://localhost:8005"

response = requests.get(
    f"{BASE_URL}/route",
    params={
        "start": "33.9737,-117.3281",
        "end": "34.0633,-117.6509",
    },
    timeout=10,
)
```

Any language with an HTTP client works — the pipe is plain HTTP, not Python-specific.

---

## 3. How to RECEIVE data from the microservice

**Data type:** JSON (`Content-Type: application/json`), returned synchronously in the HTTP
response body.

Read `response.status_code` first, then parse the body. On success (`200`) the body contains the
data fields below. On any failure the body contains an `error` code and a human-readable
`message`, so a consumer can branch on the status code alone and always find `error` present.

### `200` response

| Field | Type | Meaning |
| --- | --- | --- |
| `start` | `[lat, lon]` | Echo of the parsed start coordinate, unchanged |
| `end` | `[lat, lon]` | Echo of the parsed end coordinate, unchanged |
| `coordinates` | array of `[lat, lon]` | Ordered path points along the road network. Always at least two pairs. Begins near `start` and ends near `end` — see section 4. |

Real response, UC Riverside to Claremont, CA (abbreviated — the real response has **406**
coordinate pairs):

```json
{
  "start": [33.9737, -117.3281],
  "end": [34.0633, -117.6509],
  "coordinates": [
    [33.9729, -117.327129],
    [33.972071, -117.327125],
    [33.972009, -117.327098],
    [33.971984, -117.327045],
    [34.063361, -117.650899]
  ]
}
```

Coordinates are in **`[lat, lon]`** order — the same order the query string uses. Note that
GeoJSON uses the opposite order (`[lon, lat]`); if you are feeding a GeoJSON `LineString`, you
must flip each pair.

### Error responses

Every error body has exactly two fields, `error` and `message`. **No partial path is ever returned
alongside an error** — on a `400` or `404` there is no `coordinates` array in the body.

| Status | `error` | When |
| --- | --- | --- |
| `400` | `missing_parameter` | `start` or `end` was not supplied |
| `400` | `invalid_coordinate` | `start` or `end` is not a valid `"lat,lon"` pair |
| `400` | `out_of_region` | A coordinate falls outside the loaded map region (see section 5) |
| `404` | `no_route_found` | No connected road path exists between the two points |
| `502` | `routing_engine_unavailable` | The routing engine could not be reached |

```json
{
  "error": "out_of_region",
  "message": "Coordinate 'end' (45.5152,-122.6784) is outside the loaded Inland Empire region, which spans latitude 33.65 to 34.35 and longitude -117.95 to -116.75. No map data is loaded for that location."
}
```

The `out_of_region` message always names the offending parameter — `'start'` or `'end'` — and
repeats the value you sent, so you can tell immediately which half of the request was wrong.

```json
{
  "error": "invalid_coordinate",
  "message": "Parameter 'start' must contain two numbers, e.g. '33.9737,-117.3281'."
}
```

```json
{
  "error": "no_route_found",
  "message": "The routing engine could not build a route between those points."
}
```

### Example call - receiving data (Python)

```python
response = requests.get(f"{BASE_URL}/route", params=params, timeout=10)

if response.status_code == 200:
    path = response.json()
    draw_polyline(path["coordinates"])   # list of [lat, lon]
else:
    problem = response.json()
    show_error(problem["error"], problem["message"])
```

---

## 4. IMPORTANT: the path is snapped to road centerlines

**Do not write an equality check against `start` or `end`.** It will fail, and it is not a bug.

A route can only follow roads, so the routing engine snaps the requested `start` and `end` to the
nearest point on the road network *before* routing. That means:

- `coordinates[0]` is **near** the requested `start`, not equal to it.
- `coordinates[-1]` is **near** the requested `end`, not equal to it.

Measured on the example above:

| | Requested | First/last returned coordinate | Gap |
| --- | --- | --- | --- |
| Start | `33.9737, -117.3281` | `33.9729, -117.327129` | **126 m** |
| End | `34.0633, -117.6509` | `34.063361, -117.650899` | **7 m** |

The size of the gap depends entirely on how far the requested point is from the nearest road. A
coordinate in the middle of a parking lot or a campus quad can be well over a hundred meters from
the nearest routable centerline; a coordinate already on a street will be within a few meters.
Treat the gap as unbounded in your own code.

If you need the exact values the user asked for, read them from the `start` and `end` fields,
which echo the request **unchanged**.

```python
# WRONG - this assertion will fail
assert path["coordinates"][0] == path["start"]

# RIGHT - use the echoed fields when you need the original request values
origin_marker = path["start"]
path_to_draw  = path["coordinates"]
```

---

## 5. Region limitation — read this before reporting a bug

The routing engine is loaded with only the **Inland Empire clip** of the SoCal OSM extract:

```
bounding box   -117.95, 33.65   to   -116.75, 34.35
```

Coordinates outside that box have no map data behind them. This service checks the box **up
front** and returns a `400 out_of_region` naming the offending coordinate, rather than letting the
request fail later as a confusing `404`.

Being inside the box is necessary but not sufficient: a point inside the box can still sit on a
patch of road network that the clip left disconnected from everything else — the San Gabriel
Mountains at the north-west corner, for example. Those requests return `404 no_route_found`.

Known-good coordinates for testing:

| Place | `lat,lon` |
| --- | --- |
| UC Riverside | `33.9737,-117.3281` |
| Claremont | `34.0633,-117.6509` |
| Redlands | `34.0556,-117.1825` |

---

## 6. UML sequence diagram

Function names are shown for the microservice and for the engine it calls. Function names are
not shown for the requesting program, because the microservice does not know how a consumer is
structured internally.

```mermaid
sequenceDiagram
    autonumber
    participant P as Program making a request
    participant M as Route Path Microservice on port 8005
    participant V as Valhalla routing engine

    Note over P,M: Communication pipe - REST over HTTP with JSON responses

    P->>M: GET /route?start=33.9737,-117.3281&end=34.0633,-117.6509
    activate M
    M->>M: route(start, end)
    M->>M: parse_coordinate(start) and parse_coordinate(end)

    alt start or end missing
        M-->>P: 400 with error=missing_parameter
    else coordinate malformed
        M-->>P: 400 with error=invalid_coordinate
        Note right of M: No partial path is returned
    else coordinate outside the loaded region
        M->>M: check_in_region(lat, lon, name)
        M-->>P: 400 with error=out_of_region
        Note right of M: Message names 'start' or 'end'<br/>and repeats the value sent
    else input valid
        M->>V: POST /route with locations and costing
        activate V
        V-->>M: 200 with legs containing encoded shapes
        deactivate V

        Note right of V: Valhalla snaps start and end to the<br/>nearest road before building the route

        alt no route legs returned
            M-->>P: 404 with error=no_route_found
            Note right of M: No coordinate array is returned
        else route returned
            M->>M: decode_polyline(shape, precision=6)
            M->>M: drop duplicated join point between legs
            M-->>P: 200 with ordered coordinates array
        end
    end
    deactivate M

    Note right of M: All failures return a JSON body<br/>containing error and message
```

---

## 7. Running the microservice

```bash
pip install -r requirements.txt

# The routing engine must be reachable (Docker Compose, in the main-program repo):
#   Valhalla -> http://localhost:8002
# Override with an env var if your port differs:
#   export VALHALLA_URL=http://localhost:8002

uvicorn main:app --port 8005
```

Then in a second terminal:

```bash
python test_program.py
```

`GET /health` reports whether the engine is reachable. It is a convenience endpoint and is
**not** part of the communication contract.

---

## 8. Repository contents

| File | Purpose |
| --- | --- |
| `main.py` | The microservice itself |
| `test_program.py` | Separate test program; talks to the service over HTTP only |
| `requirements.txt` | Dependencies |
| `README.md` | This file - the communication contract |
