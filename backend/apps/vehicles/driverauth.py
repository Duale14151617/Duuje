"""Driver authorisation: which drivers may drive which vehicle categories, and which vehicles are assigned to someone who may not.

Pure logic (no Django). An authorisation is a record somebody entered: a person, a vehicle category, an expiry date. Nothing is
assumed: a driver with no record for the vehicle's category is "missing", never "probably fine". The result is a flag for a person
to look at, not a block: it never stops an assignment or moves a vehicle.
"""
from datetime import date, timedelta

WARN_DAYS = 30
ORDER = {"expired": 0, "revoked": 1, "missing": 2, "expiring": 3, "ok": 4}


def _day(v):
    return v if isinstance(v, date) or v is None else date.fromisoformat(str(v)[:10])


def auth_state(auth, today, warn_days=WARN_DAYS):
    """One authorisation: revoked, expired, expiring (within warn_days) or ok. `auth` has expires_on and revoked (bool)."""
    if auth.get("revoked"):
        return "revoked"
    exp = _day(auth.get("expires_on"))
    if exp is None:
        return "ok"
    if exp < today:
        return "expired"
    return "expiring" if exp <= today + timedelta(days=warn_days) else "ok"


def evaluate(vehicles, auths, today, warn_days=WARN_DAYS):
    """vehicles: dicts with id, vehicle_id, plate, category (id), category_name, unit, driver (person id or None), driver_name.
    auths: dicts with personnel, category, expires_on, revoked, licence_ref.
    Returns {"vehicles" (flagged first), "summary"}. Vehicles with no driver are counted but not flagged."""
    by_key = {}
    for a in auths:
        k = (a["personnel"], a["category"])
        best = by_key.get(k)
        # if a person holds several rows for a category, the best one counts (ok beats expiring beats expired beats revoked)
        if best is None or ORDER[auth_state(a, today, warn_days)] > ORDER[auth_state(best, today, warn_days)]:
            by_key[k] = a
    rows = []
    for v in vehicles:
        if not v.get("driver"):
            continue
        a = by_key.get((v["driver"], v["category"]))
        state = "missing" if a is None else auth_state(a, today, warn_days)
        rows.append({"id": v["id"], "vehicle_id": v["vehicle_id"], "plate": v.get("plate", ""), "unit": v.get("unit", ""),
                     "category_name": v.get("category_name", ""), "driver": v["driver"], "driver_name": v.get("driver_name", ""),
                     "state": state, "expires_on": _day(a["expires_on"]).isoformat() if a and a.get("expires_on") else None,
                     "licence_ref": (a or {}).get("licence_ref", "")})
    rows.sort(key=lambda r: (ORDER[r["state"]], r["unit"], r["vehicle_id"]))
    summary = {s: sum(1 for r in rows if r["state"] == s) for s in ORDER}
    summary["with_driver"] = len(rows)
    summary["no_driver"] = sum(1 for v in vehicles if not v.get("driver"))
    summary["flagged"] = sum(1 for r in rows if r["state"] in ("expired", "revoked", "missing"))
    return {"vehicles": rows, "summary": summary}
