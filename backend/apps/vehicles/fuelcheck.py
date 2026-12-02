"""Fuel against distance driven: which vehicles burn far more fuel than their recorded movement explains.

This module is the arithmetic only (no database, no Django), so every rule can be read and tested on its own. `fuelcheck_views.py`
gathers the numbers (fuel log, GPS positions, trip log, odometer) and calls `analyse`.

How it decides (kept simple so a commander can check it by hand):
  * Distance for a vehicle is the LARGEST of three independent sources: the GPS trail, the completed trips in the trip log, and the
    odometer span (highest minus lowest reading in the window). Taking the largest gives the vehicle the benefit of the doubt: sparse
    GPS reporting under-counts distance, and a missing odometer reading cannot raise a flag by itself.
  * Consumption is litres issued in the window divided by that distance, in litres per 100 km.
  * Peers are vehicles of the same category with enough data. A vehicle is flagged when its consumption is more than `tolerance` above
    the peer median (default 50%: 1.5 times the median; double the median is rated "high"). With too few peers, the fixed
    `absolute_limit_l100` is used instead, if one is set.
  * "Fuel without movement": a lot of fuel issued (at least `min_litres`) while the largest distance is under `min_km`.
  * "Distances disagree": GPS and odometer each show real movement but differ by more than a factor of `disagree_factor`.
A flag is a question for a human, not a finding. Idling, generators, towing, heavy load, sand and poor roads all raise consumption;
a vehicle with no GPS and no odometer cannot be judged. The output says which distance source was used and how much data stands behind it.
"""
import statistics

DEFAULTS = {
    "tolerance": 0.5,          # flag when consumption exceeds the peer median by more than this fraction
    "high_factor": 2.0,        # ... and rate it "high" when it is at least this many times the median
    "min_peers": 3,            # vehicles needed in a category before its median is trusted
    "min_litres": 40.0,        # below this, a vehicle's fuel is too little to judge
    "min_km": 20.0,            # distance under this counts as "did not move" for the fuel-without-movement rule
    "disagree_factor": 2.0,    # GPS and odometer differ by more than this factor
    "disagree_min_km": 50.0,   # ... and both are at least this far
    "absolute_limit_l100": 0.0,  # fallback limit (litres per 100 km) when a category has too few peers; 0 = none
}

BOUNDS = {"tolerance": (0.1, 5.0), "high_factor": (1.1, 10.0), "min_peers": (2, 50), "min_litres": (1.0, 5000.0), "min_km": (0.0, 5000.0),
          "disagree_factor": (1.2, 10.0), "disagree_min_km": (1.0, 5000.0), "absolute_limit_l100": (0.0, 500.0)}


def clean_params(raw):
    """Take caller-supplied settings, keep only known ones inside their bounds, and fill the rest from DEFAULTS. Raises ValueError(name)."""
    out = dict(DEFAULTS)
    for key, value in (raw or {}).items():
        if key not in DEFAULTS or value in (None, ""):
            continue
        try:
            n = float(value)
        except (TypeError, ValueError):
            raise ValueError(key)
        lo, hi = BOUNDS[key]
        if not lo <= n <= hi:
            raise ValueError(key)
        out[key] = int(n) if key == "min_peers" else n
    return out


def best_distance(gps_km, trip_km, odo_km):
    """(km, source) using the largest available source; (None, "none") when no source has any reading."""
    options = [(v, name) for v, name in ((gps_km, "gps"), (trip_km, "trips"), (odo_km, "odometer")) if v is not None and v > 0]
    if not options:
        return None, "none"
    return max(options)


def analyse(rows, params=None):
    """rows: one dict per vehicle with keys
         id, vehicle_id, plate, category (a code or name; "" when none), litres, fuel_entries, gps_km, trip_km, odo_km, positions
       (gps_km / trip_km / odo_km may be None when that source has no data). Returns {"vehicles": [...], "peers": {...}, "params": {...}},
       the flagged vehicles first, worst first."""
    p = clean_params(params)
    prepared = []
    for r in rows:
        litres = float(r.get("litres") or 0)
        km, source = best_distance(r.get("gps_km"), r.get("trip_km"), r.get("odo_km"))
        l100 = round(litres / km * 100, 1) if km and km >= 1 and litres > 0 else None
        prepared.append({**r, "litres": round(litres, 1), "km": None if km is None else round(km, 1), "source": source, "l_per_100km": l100})

    by_cat = {}
    for r in prepared:
        if r["l_per_100km"] is not None and r["litres"] >= p["min_litres"] and r["km"] >= p["min_km"]:
            by_cat.setdefault(r.get("category") or "", []).append(r["l_per_100km"])
    peers = {cat: {"vehicles": len(vals), "median_l_per_100km": round(statistics.median(vals), 1)} for cat, vals in by_cat.items()
             if len(vals) >= p["min_peers"]}

    out = []
    for r in prepared:
        flags = []
        cat = r.get("category") or ""
        median = peers.get(cat, {}).get("median_l_per_100km")
        ratio = None
        if r["l_per_100km"] is not None and r["litres"] >= p["min_litres"] and r["km"] >= p["min_km"]:
            if median:
                ratio = round(r["l_per_100km"] / median, 2)
                if ratio > 1 + p["tolerance"]:
                    flags.append({"code": "high_burn", "level": "high" if ratio >= p["high_factor"] else "review",
                                  "detail": {"l_per_100km": r["l_per_100km"], "peer_median": median, "ratio": ratio,
                                             "peers": peers[cat]["vehicles"]}})
            elif p["absolute_limit_l100"] and r["l_per_100km"] > p["absolute_limit_l100"]:
                flags.append({"code": "above_limit", "level": "review", "detail": {"l_per_100km": r["l_per_100km"], "limit": p["absolute_limit_l100"]}})
        if r["litres"] >= p["min_litres"] and (r["km"] is None or r["km"] < p["min_km"]):
            flags.append({"code": "fuel_without_movement", "level": "high" if r["litres"] >= 3 * p["min_litres"] else "review",
                          "detail": {"litres": r["litres"], "km": r["km"] or 0.0, "sources_with_data": [s for s, v in
                                     (("gps", r.get("gps_km")), ("trips", r.get("trip_km")), ("odometer", r.get("odo_km"))) if v]}})
        g, o = r.get("gps_km"), r.get("odo_km")
        if g and o and min(g, o) >= p["disagree_min_km"] and max(g, o) / min(g, o) > p["disagree_factor"]:
            flags.append({"code": "distances_disagree", "level": "review", "detail": {"gps_km": round(g, 1), "odometer_km": round(o, 1)}})
        out.append({**r, "peer_median_l_per_100km": median, "ratio": ratio, "flags": flags,
                    "judged": r["litres"] >= p["min_litres"] and r["km"] is not None})
    rank = {"high": 0, "review": 1}
    out.sort(key=lambda x: (min((rank[f["level"]] for f in x["flags"]), default=2), -(x["ratio"] or 0), -x["litres"], x["vehicle_id"]))
    return {"vehicles": out, "peers": peers, "params": p}
