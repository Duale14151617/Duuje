"""Small geometry helpers with no Django imports (so they can be tested on their own).

Distances use the great-circle formula. For "how far is this point from a line" the area around the point is treated as flat
(an equirectangular projection centred on the point), which at the distances used here (tens to hundreds of metres) differs from the true
geodesic by far less than GPS accuracy.
"""
import math

EARTH_KM = 6371.0088


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def _xy(lat0, lat, lon, lon0):
    """Metres east and north of (lat0, lon0)."""
    k = math.pi / 180 * EARTH_KM * 1000
    return (lon - lon0) * k * math.cos(math.radians(lat0)), (lat - lat0) * k


def point_segment_m(lat, lon, a, b):
    """Distance in metres from the point to the segment a-b, where a and b are (lat, lon)."""
    ax, ay = _xy(lat, a[0], a[1], lon)
    bx, by = _xy(lat, b[0], b[1], lon)
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length2))
    return math.hypot(ax + t * dx, ay + t * dy)


def point_polyline_m(lat, lon, points):
    """Smallest distance in metres from the point to a polyline [[lat, lon], ...]; None for an empty line."""
    if not points:
        return None
    if len(points) == 1:
        return haversine_km(lat, lon, float(points[0][0]), float(points[0][1])) * 1000
    best = None
    for i in range(len(points) - 1):
        d = point_segment_m(lat, lon, (float(points[i][0]), float(points[i][1])), (float(points[i + 1][0]), float(points[i + 1][1])))
        if best is None or d < best:
            best = d
    return best


def _orient(p, q, r):
    return (q[1] - p[1]) * (r[0] - q[0]) - (q[0] - p[0]) * (r[1] - q[1])


def segments_cross(a, b, c, d):
    """True when segment a-b crosses or touches segment c-d (points are (lat, lon)). Touching counts: a route that passes exactly through
    a bend of a wadi has crossed it, and for a flood warning it is safer to count it. Segments lying along one line do not count here;
    the distance test in polylines_min_distance_m handles those."""
    def sign(v):
        return (v > 0) - (v < 0)

    s1, s2, s3, s4 = sign(_orient(a, b, c)), sign(_orient(a, b, d)), sign(_orient(c, d, a)), sign(_orient(c, d, b))
    if s1 == s2 == s3 == s4 == 0:
        return False
    return s1 * s2 <= 0 and s3 * s4 <= 0


def polylines_min_distance_m(route, line, step_m=100.0):
    """Approximate smallest distance in metres between two polylines. The crossing test is exact; otherwise the route is sampled every
    `step_m` metres and each sample is measured to the line. Returns (distance_m, crosses)."""
    if len(route) < 2 or not line:
        return None, False
    r = [(float(p[0]), float(p[1])) for p in route]
    ln = [(float(p[0]), float(p[1])) for p in line]
    for i in range(len(r) - 1):
        for j in range(len(ln) - 1):
            if segments_cross(r[i], r[i + 1], ln[j], ln[j + 1]):
                return 0.0, True
    best = None
    for i in range(len(r) - 1):
        seg_m = haversine_km(r[i][0], r[i][1], r[i + 1][0], r[i + 1][1]) * 1000
        n = max(1, int(seg_m // step_m))
        for k in range(n + 1):
            f = k / n
            lat, lon = r[i][0] + (r[i + 1][0] - r[i][0]) * f, r[i][1] + (r[i + 1][1] - r[i][1]) * f
            d = point_polyline_m(lat, lon, ln)
            if d is not None and (best is None or d < best):
                best = d
    return best, False


def bbox(points):
    """(min_lat, min_lon, max_lat, max_lon) of [[lat, lon], ...]."""
    lats = [float(p[0]) for p in points]
    lons = [float(p[1]) for p in points]
    return min(lats), min(lons), max(lats), max(lons)


def degrees_for_metres(metres, lat):
    """How many degrees of latitude and of longitude cover `metres` at this latitude (for a quick bounding-box pre-filter)."""
    dlat = metres / 111_320.0
    dlon = metres / (111_320.0 * max(math.cos(math.radians(lat)), 0.01))
    return dlat, dlon
