"""Vehicle incident rules, kept free of Django so they can be tested alone.

An incident moves one way: reported -> assessed -> closed. A person cannot assess their own report (separation of duties), and a
closed incident is final. Repeat counts are plain counts over a window, offered as a prompt to look, never as a finding about a person.
"""
from datetime import date, timedelta

KINDS = ("accident", "breakdown", "damage", "other")
SEVERITIES = ("minor", "moderate", "serious")
STATUSES = ("reported", "assessed", "closed")
NEXT = {"reported": ("assessed", "closed"), "assessed": ("closed",), "closed": ()}
REPEAT_DAYS = 180
REPEAT_MIN = 2


def can_move(current, target):
    return target in NEXT.get(current, ())


def may_assess(reporter, actor):
    """The person who reported an incident does not assess it. Blank usernames never match."""
    return not (reporter and actor and reporter.strip().lower() == actor.strip().lower())


def repeats(rows, today, days=REPEAT_DAYS, minimum=REPEAT_MIN):
    """rows: dicts with vehicle, driver (or None), occurred_on (date or ISO text). Counts per vehicle and per driver inside the window.

    Returns {"vehicles": [...], "drivers": [...]} of those with at least `minimum` incidents, most first.
    """
    since = today - timedelta(days=days)
    by_v, by_d = {}, {}
    for r in rows:
        d = r["occurred_on"]
        d = d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
        if d < since or d > today:
            continue
        by_v[r["vehicle"]] = by_v.get(r["vehicle"], 0) + 1
        if r.get("driver"):
            by_d[r["driver"]] = by_d.get(r["driver"], 0) + 1

    def pick(m):
        return [{"id": k, "count": n} for k, n in sorted(m.items(), key=lambda kv: (-kv[1], kv[0])) if n >= minimum]
    return {"vehicles": pick(by_v), "drivers": pick(by_d), "days": days, "minimum": minimum}


def summarise(rows):
    """rows: dicts with status and severity. Counts for the page header and the morning page."""
    out = {"open": 0, "reported": 0, "assessed": 0, "closed": 0, "serious_open": 0}
    for r in rows:
        s = r["status"]
        out[s] = out.get(s, 0) + 1
        if s != "closed":
            out["open"] += 1
            if r.get("severity") == "serious":
                out["serious_open"] += 1
    return out
