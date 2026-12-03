"""Service reminders: which vehicles are due, or overdue, for their regular service.

Arithmetic only (no database, no Django) so every rule can be read and tested on its own. `servicedue_views.py` gathers the maintenance
records and odometer readings and calls `evaluate`.

How it decides:
  * A vehicle is judged from its last COMPLETED service. The service record holds a date but no odometer, so the odometer at that date
    is taken from the nearest earlier reading in the fuel log or trip log (or, failing that, the nearest later one, which can only make
    the vehicle look less overdue, never more).
  * Due by date: the next-due date written on that service record if there is one, otherwise the service date plus `every_months`.
  * Due by distance: the latest odometer reading minus the odometer at the last service, against `every_km`.
  * "Due soon" starts `warn_days` before the date or `warn_km` before the distance. "Overdue" is past either limit.
  * A vehicle with a service, repair or inspection currently open is "in workshop" and is not nagged about the service being done.
  * A vehicle with no completed service on record is "unknown": the system cannot tell, and says so, rather than guessing.
  * A record left open longer than `open_days` is flagged so a vehicle is not forgotten in a workshop.
The intervals are a policy choice for the institution. A stored rule for a vehicle's category overrides the shared defaults, and an interval typed
on the page overrides both; every result says which interval it used.
"""
from datetime import date, timedelta

DEFAULTS = {
    "every_km": 10000,   # regular service interval by distance (0 = do not judge by distance)
    "every_months": 6,   # regular service interval by time (0 = do not judge by date)
    "warn_km": 1000,     # "due soon" this many km before the limit
    "warn_days": 30,     # "due soon" this many days before the date
    "open_days": 30,     # an open maintenance record older than this is flagged
}
BOUNDS = {"every_km": (0, 200000), "every_months": (0, 60), "warn_km": (0, 50000), "warn_days": (0, 365), "open_days": (1, 365)}

ORDER = {"overdue": 0, "due_soon": 1, "unknown": 2, "in_workshop": 3, "ok": 4}


def clean_params(raw):
    """Defaults for anything missing; ValueError(name) for a value that is not a whole number inside its bounds."""
    out = {}
    for k, default in DEFAULTS.items():
        v = (raw or {}).get(k)
        if v in (None, ""):
            out[k] = default
            continue
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise ValueError(k)
        lo, hi = BOUNDS[k]
        if not lo <= n <= hi:
            raise ValueError(k)
        out[k] = n
    return out


def add_months(d, n):
    """The same day n months later; a day that does not exist in that month (31st) becomes the month's last day."""
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    last = (date(y + (m // 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last))


def odometer_at(readings, day):
    """(odometer, source): the highest reading on or before `day` ('before'), else the lowest after it ('after'), else (None, None).
    `readings` is a list of (date, odometer)."""
    before = [o for d, o in readings if d <= day]
    if before:
        return max(before), "before"
    after = [o for d, o in readings if d > day]
    if after:
        return min(after), "after"
    return None, None


def _row(v, state, reasons, extra):
    return {"id": v["id"], "vehicle_id": v.get("vehicle_id", ""), "plate": v.get("plate", ""), "make": v.get("make", ""),
            "model": v.get("model", ""), "unit": v.get("unit", ""), "category_name": v.get("category_name", ""),
            "state": state, "reasons": reasons, **extra}


def evaluate(vehicles, today, params=None):
    """vehicles: dicts with id, vehicle_id, plate, make, model, unit, category_name and
         readings        [(date, odometer)] from the fuel and trip logs,
         services        [{"date", "next_due_date"}] completed service records (any order),
         rule            optional {"every_km", "every_months"} stored for the vehicle's category, and rule_source ("category" or "custom"),
         open_records    [{"kind", "performed_on"}] maintenance records still open.
    Returns {"params", "vehicles" (most urgent first), "summary"}."""
    p = clean_params(params) if params is not None else dict(DEFAULTS)
    rows = []
    for v in vehicles:
        pv = {**p, **(v.get("rule") or {})}  # a stored rule for the vehicle's category overrides the shared defaults
        readings = v.get("readings") or []
        odo_now = max((o for _, o in readings), default=None)
        services = sorted(v.get("services") or [], key=lambda s: s["date"])
        last = services[-1] if services else None
        opened = v.get("open_records") or []
        reasons, score = [], 0
        extra = {"odometer": odo_now, "last_service": None, "next_due_date": None, "km_since_service": None,
                 "interval": {"every_km": pv["every_km"], "every_months": pv["every_months"], "source": v.get("rule_source") or "default"}}

        for o in opened:
            age = (today - o["performed_on"]).days
            if age > pv["open_days"]:
                reasons.append({"code": "workshop_long", "level": "review", "detail": {"kind": o["kind"], "days_open": age}})

        if last is None:
            reasons.append({"code": "never_serviced", "level": "review", "detail": {}})
            state = "in_workshop" if any(o["kind"] == "service" for o in opened) else "unknown"
            rows.append(_row(v, state, reasons, extra))
            continue

        odo_last, source = odometer_at(readings, last["date"])
        extra["last_service"] = {"date": last["date"].isoformat(), "odometer": odo_last, "odometer_source": source}

        due = last.get("next_due_date")
        if due is None and pv["every_months"]:
            due = add_months(last["date"], pv["every_months"])
        if due is not None:
            extra["next_due_date"] = due.isoformat()
            days = (due - today).days
            if days < 0:
                reasons.append({"code": "date_overdue", "level": "high", "detail": {"due": due.isoformat(), "days_over": -days}})
                score = max(score, 2)
            elif days <= pv["warn_days"]:
                reasons.append({"code": "date_soon", "level": "review", "detail": {"due": due.isoformat(), "days_left": days}})
                score = max(score, 1)

        if pv["every_km"]:
            if odo_now is not None and odo_last is not None:
                km = odo_now - odo_last
                extra["km_since_service"] = km
                if km >= pv["every_km"]:
                    reasons.append({"code": "km_overdue", "level": "high", "detail": {"km_since": km, "km_over": km - pv["every_km"]}})
                    score = max(score, 2)
                elif km >= pv["every_km"] - pv["warn_km"]:
                    reasons.append({"code": "km_soon", "level": "review", "detail": {"km_since": km, "km_left": pv["every_km"] - km}})
                    score = max(score, 1)
            else:
                reasons.append({"code": "km_unknown", "level": "info", "detail": {}})

        if any(o["kind"] == "service" for o in opened):
            state = "in_workshop"
        else:
            state = {2: "overdue", 1: "due_soon", 0: "ok"}[score]
        rows.append(_row(v, state, reasons, extra))

    def urgency(r):
        over = 0
        for x in r["reasons"]:
            d = x["detail"]
            over = max(over, d.get("days_over", 0) // 7, d.get("km_over", 0) // 500)  # weeks and half-thousand km overrun, comparable
        return (ORDER[r["state"]], -over, r["vehicle_id"])
    rows.sort(key=urgency)
    summary = {s: sum(1 for r in rows if r["state"] == s) for s in ORDER}
    summary["vehicles"] = len(rows)
    summary["long_in_workshop"] = sum(1 for r in rows if any(x["code"] == "workshop_long" for x in r["reasons"]))
    return {"params": p, "vehicles": rows, "summary": summary}
