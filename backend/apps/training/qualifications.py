"""Qualification currency: who holds which qualification, who has let one lapse, and who is missing one that is required.

Pure logic (no Django). The catalogue and every expiry are records somebody entered; nothing is assumed. A qualification flagged `required`
is expected of every serving person in scope, so a person with no live record for it is "missing". Anyone else simply has the qualification
or not. It flags for a person to look at; it never changes a duty, an assignment or a record.
"""
import calendar
from datetime import date, timedelta

WARN_DAYS = 60
ORDER = {"expired": 0, "revoked": 1, "missing": 2, "expiring": 3, "ok": 4}


def _day(v):
    return v if isinstance(v, date) or v is None else date.fromisoformat(str(v)[:10])


def add_months(day, months):
    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    return date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def expiry_for(awarded_on, valid_months, given=None):
    """The expiry typed by the user, else awarded date plus the qualification's default validity, else None (no expiry)."""
    if given:
        return _day(given)
    return add_months(_day(awarded_on), valid_months) if valid_months and awarded_on else None


def hold_state(h, today, warn_days=WARN_DAYS):
    if h.get("revoked"):
        return "revoked"
    exp = _day(h.get("expires_on"))
    if exp is None:
        return "ok"
    if exp < today:
        return "expired"
    return "expiring" if exp <= today + timedelta(days=warn_days) else "ok"


def evaluate(people, quals, holdings, today, warn_days=WARN_DAYS, show=100):
    """people: serving people in scope (id, full_name, service_number, unit). quals: id, code, name, required.
    holdings: personnel, qualification, expires_on, revoked. Returns {"summary", "by_qualification", "flagged"}.
    `flagged` lists expired, revoked, missing (required only) and expiring, worst first, up to `show`; the counts are always complete."""
    ids = {p["id"] for p in people}
    best = {}
    for h in holdings:
        if h["personnel"] not in ids:
            continue
        k = (h["personnel"], h["qualification"])
        if k not in best or ORDER[hold_state(h, today, warn_days)] > ORDER[hold_state(best[k], today, warn_days)]:
            best[k] = h
    rows, by_q = [], []
    for q in quals:
        c = {"ok": 0, "expiring": 0, "expired": 0, "revoked": 0, "missing": 0}
        for p in people:
            h = best.get((p["id"], q["id"]))
            if h is None:
                if not q.get("required"):
                    continue
                st, exp = "missing", None
            else:
                st, exp = hold_state(h, today, warn_days), _day(h.get("expires_on"))
            c[st] += 1
            if st != "ok":
                rows.append({"personnel": p["id"], "full_name": p["full_name"], "service_number": p.get("service_number", ""), "unit": p.get("unit", ""),
                             "qualification": q["id"], "qualification_name": q["name"], "state": st, "expires_on": exp.isoformat() if exp else None})
        by_q.append({"qualification": q["id"], "code": q.get("code", ""), "name": q["name"], "required": bool(q.get("required")), **c})
    rows.sort(key=lambda r: (ORDER[r["state"]], r["qualification_name"], r["unit"], r["full_name"], r["personnel"]))
    summary = {s: sum(x[s] for x in by_q) for s in ("expired", "revoked", "missing", "expiring", "ok")}
    summary["flagged"] = summary["expired"] + summary["revoked"] + summary["missing"]
    return {"summary": summary, "by_qualification": by_q, "flagged": rows[:show], "truncated": len(rows) > show}
