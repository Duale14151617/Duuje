"""Convoy rules with no database and no Django (so they can be tested on their own).

Input is each member's recent position fixes, newest last: (lat, lon, at). The rules, in plain words:
  * silent    : the member's newest fix is older than `max_silence_min` (or it has none). Nothing else is judged for a silent member.
  * straggler : among members that are reporting, one (never the lead) whose distance to the NEAREST other reporting member is more than
                `max_gap_km`. Measuring to the nearest neighbour rather than to the lead lets a long, well-spaced column pass, and only
                flags a vehicle that has really been left on its own. With only two reporting members the lead is the reference.
  * stopped   : a member that has stayed within STOP_RADIUS_M of its newest fix for at least `max_stop_min`, while at least one other
                reporting member has moved. If half or more of the reporting members have stopped, that is a halt of the whole convoy (a
                checkpoint, a rest, a prayer stop) and nobody is flagged.
A result is a condition, not a verdict: a vehicle may have stopped for a good reason. The people watching the convoy decide.
"""
from datetime import timedelta

from .geo import haversine_km

STOP_RADIUS_M = 50.0
MOVED_M = 300.0  # another member counts as "moving" when it has travelled at least this far in the stop window


def _fresh(fixes, now, max_silence_min):
    return bool(fixes) and (now - fixes[-1][2]) <= timedelta(minutes=max_silence_min)


def silent_minutes(fixes, now, max_silence_min):
    """Minutes since the newest fix when it is older than the limit; None when the member is reporting. A member with no fix at all
    is silent with 0 minutes of history (the caller shows it as 'never reported')."""
    if not fixes:
        return 0
    age = now - fixes[-1][2]
    return int(age.total_seconds() // 60) if age > timedelta(minutes=max_silence_min) else None


def stationary_minutes(fixes):
    """How many minutes the member has stayed within STOP_RADIUS_M of its newest fix, measured back through its fixes (0 when it has
    only one fix, or has just moved)."""
    if len(fixes) < 2:
        return 0
    lat, lon, last_at = fixes[-1]
    since = last_at
    for la, lo, at in reversed(fixes[:-1]):
        if haversine_km(lat, lon, la, lo) * 1000 > STOP_RADIUS_M:
            break
        since = at
    return int((last_at - since).total_seconds() // 60)


def travelled_m(fixes, since):
    """Straight-line distance between the oldest fix at or after `since` and the newest fix."""
    window = [f for f in fixes if f[2] >= since]
    if len(window) < 2:
        return 0.0
    return haversine_km(window[0][0], window[0][1], window[-1][0], window[-1][1]) * 1000


def nearest_gaps(points):
    """points: {id: (lat, lon)}. Returns {id: km to the nearest other point} (empty when fewer than two points)."""
    out = {}
    ids = list(points)
    if len(ids) < 2:
        return out
    for a in ids:
        out[a] = min(haversine_km(points[a][0], points[a][1], points[b][0], points[b][1]) for b in ids if b != a)
    return out


def evaluate(members, lead_id, now, max_gap_km, max_stop_min, max_silence_min):
    """members: {vehicle_id: [fixes]}. Returns {vehicle_id: {"silent": minutes|None, "straggler": km|None, "stopped": minutes|None}}
    plus the key "_convoy": {"reporting": n, "halted": bool, "spread_km": float|None}."""
    result = {vid: {"silent": silent_minutes(f, now, max_silence_min), "straggler": None, "stopped": None} for vid, f in members.items()}
    reporting = {vid: f for vid, f in members.items() if _fresh(f, now, max_silence_min)}
    pts = {vid: (f[-1][0], f[-1][1]) for vid, f in reporting.items()}

    spread = None
    if len(pts) >= 2:
        ids = list(pts)
        spread = round(max(haversine_km(pts[a][0], pts[a][1], pts[b][0], pts[b][1]) for i, a in enumerate(ids) for b in ids[i + 1:]), 2)
        if len(pts) == 2:
            other = next(v for v in ids if v != lead_id) if lead_id in pts else ids[1]
            ref = next(v for v in ids if v != other)
            gap = haversine_km(pts[other][0], pts[other][1], pts[ref][0], pts[ref][1])
            if gap > max_gap_km:
                result[other]["straggler"] = round(gap, 2)
        else:
            for vid, gap in nearest_gaps(pts).items():
                if vid != lead_id and gap > max_gap_km:
                    result[vid]["straggler"] = round(gap, 2)

    stopped = {vid: stationary_minutes(f) for vid, f in reporting.items()}
    stopped_ids = {vid for vid, m in stopped.items() if m >= max_stop_min}
    halted = bool(reporting) and len(stopped_ids) * 2 >= len(reporting)
    if not halted:
        window_start = now - timedelta(minutes=max(max_stop_min, 1) * 2)
        for vid in stopped_ids:
            others_moving = any(travelled_m(f, window_start) >= MOVED_M for o, f in reporting.items() if o != vid)
            if others_moving:
                result[vid]["stopped"] = stopped[vid]
    result["_convoy"] = {"reporting": len(reporting), "halted": halted and len(reporting) >= 2, "spread_km": spread}
    return result
