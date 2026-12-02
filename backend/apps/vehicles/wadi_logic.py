"""Wadi and flood-warning logic with no database and no Django (so it can be tested on its own).

A "watercourse" here is a line on the map (a wadi, a seasonal stream) with a warning distance around it. A vehicle is "near" one when
its reported position is within that distance of the line. The warning only matters in the rainy season, which is a setting (see
`season_active`): automatic by calendar month, or switched on or off by hand.
"""
import math

from . import geo

KINDS = ("wadi", "stream", "river", "other")
WATERWAY_KIND = {"wadi": "wadi", "stream": "stream", "river": "river", "drain": "stream", "canal": "other", "ditch": "stream"}
DEFAULT_BUFFER_M = 200
BUFFER_RANGE = (20, 2000)
DEFAULT_RAINY_MONTHS = (4, 5, 10, 11)  # Gu (April-May) and Deyr (October-November) peaks: a starting point, to be confirmed locally


def season_active(mode, months, month):
    """mode "on" / "off" decide by themselves; "auto" is true when `month` (1-12) is in `months`."""
    if mode == "on":
        return True
    if mode == "off":
        return False
    return month in set(int(m) for m in months)


def clean_months(value):
    """A list of month numbers 1-12 from a list or a comma-separated string; raises ValueError."""
    if isinstance(value, str):
        value = [x for x in value.replace(";", ",").split(",") if x.strip()]
    out = sorted({int(x) for x in (value or [])})
    if any(m < 1 or m > 12 for m in out):
        raise ValueError("month")
    return out


def near(lat, lon, line_points, buffer_m):
    """(is_near, distance_m)."""
    d = geo.point_polyline_m(lat, lon, line_points)
    return (d is not None and d <= buffer_m), d


def nearest(lat, lon, candidates):
    """candidates: iterable of dicts with id, points, buffer_m. Returns the one the position is nearest to among those it is within the
    warning distance of, as (candidate, distance_m); (None, None) when it is within none of them."""
    best, best_d = None, None
    for c in candidates:
        ok, d = near(lat, lon, c["points"], c["buffer_m"])
        if ok and (best is None or d < best_d):
            best, best_d = c, d
    return best, best_d


def route_hits(route, candidates, extra_buffer_m=0):
    """Which watercourses a planned route crosses or comes within their warning distance of, in the order they are met along the route.
    Returns [{id, crosses, distance_m, along_km}]."""
    hits = []
    for c in candidates:
        d, crosses = geo.polylines_min_distance_m(route, c["points"])
        if d is None:
            continue
        if crosses or d <= c["buffer_m"] + extra_buffer_m:
            hits.append({"id": c["id"], "crosses": crosses, "distance_m": round(d), "along_km": _along_km(route, c["points"])})
    hits.sort(key=lambda h: (h["along_km"], h["distance_m"]))
    return hits


def _along_km(route, line):
    """Distance along the route to its sample point nearest the line."""
    best, best_at, run = None, 0.0, 0.0
    for i in range(len(route) - 1):
        a, b = (float(route[i][0]), float(route[i][1])), (float(route[i + 1][0]), float(route[i + 1][1]))
        seg = geo.haversine_km(a[0], a[1], b[0], b[1])
        n = max(1, int(seg * 1000 // 100))
        for k in range(n + 1):
            f = k / n
            d = geo.point_polyline_m(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, line)
            if d is not None and (best is None or d < best):
                best, best_at = d, run + seg * f
        run += seg
    return round(best_at, 2)


# ---- reading map files -----------------------------------------------------------------------------------------------------------
def _clean_line(coords):
    """GeoJSON [lon, lat] pairs -> [[lat, lon], ...] with out-of-range or malformed pairs dropped and exact repeats collapsed."""
    out = []
    for c in coords:
        try:
            lon, lat = float(c[0]), float(c[1])
        except (TypeError, ValueError, IndexError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or math.isnan(lat) or math.isnan(lon):
            continue
        pt = [round(lat, 6), round(lon, 6)]
        if not out or out[-1] != pt:
            out.append(pt)
    return out


def _kind_for(tags):
    waterway = str(tags.get("waterway") or "").lower()
    return WATERWAY_KIND.get(waterway, "other")


def _seasonal(tags):
    return str(tags.get("intermittent") or "").lower() in ("yes", "1", "true") or str(tags.get("waterway") or "").lower() == "wadi" \
        or str(tags.get("seasonal") or "").lower() in ("yes", "1", "true")


def parse_map_file(data, only_seasonal=True):
    """Lines from a GeoJSON FeatureCollection (LineString / MultiLineString) or an Overpass JSON answer (`out geom;`).
    Returns a list of {name, kind, osm_id, points}. Only waterways are kept; with only_seasonal, only seasonal ones (the OSM
    `intermittent=yes` tag or `waterway=wadi`). Lines with fewer than two usable points are dropped."""
    found = []

    def add(tags, coords, ident):
        tags = tags or {}
        if "waterway" not in tags and not _seasonal(tags):
            return
        if only_seasonal and not _seasonal(tags):
            return
        pts = _clean_line(coords)
        if len(pts) >= 2:
            found.append({"name": str(tags.get("name") or tags.get("name:en") or tags.get("name:so") or "")[:100], "kind": _kind_for(tags),
                          "osm_id": str(ident or "")[:40], "points": pts})

    if isinstance(data, dict) and data.get("type") == "FeatureCollection":
        for i, f in enumerate(data.get("features") or []):
            g, props = (f or {}).get("geometry") or {}, (f or {}).get("properties") or {}
            ident = (f or {}).get("id") or props.get("@id") or props.get("id") or ""
            if g.get("type") == "LineString":
                add(props, g.get("coordinates") or [], ident)
            elif g.get("type") == "MultiLineString":
                for part in g.get("coordinates") or []:
                    add(props, part, ident)
    elif isinstance(data, dict) and isinstance(data.get("elements"), list):
        for el in data["elements"]:
            if el.get("type") == "way" and el.get("geometry"):
                add(el.get("tags"), [[g.get("lon"), g.get("lat")] for g in el["geometry"]], f"way/{el.get('id')}")
    else:
        raise ValueError("Not a GeoJSON FeatureCollection or an Overpass JSON file.")
    return found


def thin(points, max_points=400):
    """Keep at most `max_points` points of a line (always the first and last) so that very detailed lines stay light."""
    if len(points) <= max_points:
        return points
    step = (len(points) - 1) / (max_points - 1)
    return [points[round(i * step)] for i in range(max_points)]
