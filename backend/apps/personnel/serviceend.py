"""Retirement and service-end pipeline: who is approaching the end of service, and what must be handed back before they go.

Pure logic (no Django). Two inputs decide who appears: a planned end date somebody recorded, and, only if headquarters has set a
retirement age, a date of birth on the profile. Nothing is invented: with no retirement age set, nobody is suggested from age alone.
The checklist is read from the records themselves (open weapon custody, vehicles named to the person, a login still active), not
ticked by hand; only the final pay, which the system cannot see, is confirmed by a person. Nothing here changes a status or a record.
"""
from datetime import date, timedelta

ITEMS = ("weapon", "vehicle", "login", "final_pay")
SOON_DAYS = 90


def _day(v):
    return v if isinstance(v, date) or v is None else date.fromisoformat(str(v)[:10])


def age_on(dob, day):
    dob = _day(dob)
    return day.year - dob.year - ((day.month, day.day) < (dob.month, dob.day))


def retirement_date(dob, age):
    """The birthday on which the person reaches `age` (29 February falls on 28 February in a non-leap year)."""
    dob = _day(dob)
    try:
        return dob.replace(year=dob.year + age)
    except ValueError:
        return date(dob.year + age, 2, 28)


def suggestions(people, today, age, within_days=SOON_DAYS, listed=()):
    """people: dicts with id, date_of_birth. Those who reach `age` within `within_days` (or already have), most overdue first,
    skipping anyone in `listed` (already has a service-end case). age falsy = no policy = no suggestions."""
    if not age:
        return []
    out = []
    for p in people:
        if not p.get("date_of_birth") or p["id"] in listed:
            continue
        end = retirement_date(p["date_of_birth"], age)
        if end <= today + timedelta(days=within_days):
            out.append({"id": p["id"], "retirement_date": end.isoformat(), "days": (end - today).days, "age_now": age_on(p["date_of_birth"], today)})
    out.sort(key=lambda r: (r["retirement_date"], r["id"]))
    return out


def checklist(open_weapons, vehicles, login_active, final_pay_confirmed):
    """Four items, each done or open, with a count where there is one. `ready` when every item is done."""
    items = [{"code": "weapon", "done": open_weapons == 0, "count": open_weapons},
             {"code": "vehicle", "done": vehicles == 0, "count": vehicles},
             {"code": "login", "done": not login_active, "count": 1 if login_active else 0},
             {"code": "final_pay", "done": bool(final_pay_confirmed), "count": 0}]
    return {"items": items, "open": sum(1 for i in items if not i["done"]), "ready": all(i["done"] for i in items)}


def stage(planned_end, today, ready, left, soon_days=SOON_DAYS):
    """left: the person's status already shows they have left (retired, discharged). A case is 'complete' when they have left and
    every item is done; 'overdue' when the date has passed and it is not complete; 'soon'; otherwise 'planned'."""
    end = _day(planned_end)
    if left and ready:
        return "complete"
    if end < today:
        return "overdue"
    return "soon" if end <= today + timedelta(days=soon_days) else "planned"


ORDER = {"overdue": 0, "soon": 1, "planned": 2, "complete": 3}


def summarise(rows):
    s = {k: sum(1 for r in rows if r["stage"] == k) for k in ORDER}
    s["cases"] = len(rows)
    s["items_open"] = sum(r["checklist"]["open"] for r in rows if r["stage"] != "complete")
    return s
