"""Record quality: which personnel records are incomplete, look duplicated, or leave a login open after someone left service.

Arithmetic only (no database, no Django) so each rule can be read and tested on its own. `dataquality_views.py` gathers the rows the
caller may see and calls `evaluate`. Nothing here reads encrypted personal data: it only asks whether a field is present.

Checks (a check is a question for the record keeper, never a finding about the person):
  * no_service_number   a serving person with no service number
  * no_phone            a serving person with no phone number
  * no_photo            a serving person with no photo on file
  * no_profile          a serving person whose personal-information record is empty
  * shared_phone        two or more serving people with the same phone number (families and posts sometimes share one)
  * possible_duplicate  two or more serving people with the same normalised name in the same unit, or the same name and phone anywhere
  * login_still_open    someone who has retired, been discharged or died, whose sign-in account is still active (a security risk)
A person who has left service is not nagged about missing details; only login_still_open applies to them.
"""
from collections import defaultdict

LEFT = ("retired", "discharged", "died")
CHECKS = [  # (code, level)
    ("login_still_open", "high"), ("possible_duplicate", "review"), ("shared_phone", "info"), ("no_service_number", "review"),
    ("no_phone", "info"), ("no_photo", "info"), ("no_profile", "info"),
]
LEVEL = dict(CHECKS)
SHOW = 50  # people listed per check; the count is always complete


def _groups(people, keyfn):
    g = defaultdict(list)
    for p in people:
        k = keyfn(p)
        if k:
            g[k].append(p)
    return [m for m in g.values() if len(m) > 1]


def evaluate(people, show=SHOW):
    """people: dicts with id, full_name, service_number, phone_key, name_key, unit (code), unit_name, status, has_account_active,
    has_profile, has_photo. Returns {"summary", "checks" (worst first), "units" (most issues first)}."""
    found = {c: {} for c, _ in CHECKS}  # code -> {person id: detail}
    serving = [p for p in people if p["status"] not in LEFT]

    for p in people:
        if p["status"] in LEFT and p.get("has_account_active"):
            found["login_still_open"][p["id"]] = {"status": p["status"]}
    for p in serving:
        if not (p.get("service_number") or "").strip():
            found["no_service_number"][p["id"]] = {}
        if not p.get("phone_key"):
            found["no_phone"][p["id"]] = {}
        if not p.get("has_photo"):
            found["no_photo"][p["id"]] = {}
        if not p.get("has_profile"):
            found["no_profile"][p["id"]] = {}
    for grp in _groups(serving, lambda p: p.get("phone_key")):
        for p in grp:
            found["shared_phone"][p["id"]] = {"others": len(grp) - 1}
    dup = _groups(serving, lambda p: (p["name_key"], p["unit"]) if p.get("name_key") else None)
    dup += _groups([p for p in serving if p.get("phone_key")], lambda p: (p["name_key"], p["phone_key"]) if p.get("name_key") else None)
    for grp in dup:
        for p in grp:
            found["possible_duplicate"].setdefault(p["id"], {"others": len(grp) - 1})

    by_id = {p["id"]: p for p in people}
    checks = []
    for code, level in CHECKS:
        ids = found[code]
        rows = [{"id": i, "full_name": by_id[i]["full_name"], "service_number": by_id[i].get("service_number") or "",
                 "unit": by_id[i]["unit"], "status": by_id[i]["status"], "detail": d} for i, d in ids.items()]
        rows.sort(key=lambda r: (r["unit"], r["full_name"], r["id"]))
        checks.append({"code": code, "level": level, "count": len(rows), "people": rows[:show], "truncated": len(rows) > show})

    flagged = set()
    for c in found.values():
        flagged.update(c)
    per_unit = defaultdict(lambda: {"people": 0, "issues": 0, "unit_name": ""})
    for p in people:
        u = per_unit[p["unit"]]
        u["people"] += 1
        u["unit_name"] = p.get("unit_name", "")
        if p["id"] in flagged:
            u["issues"] += 1
    units = [{"unit": k, "unit_name": v["unit_name"], "people": v["people"], "with_issues": v["issues"],
              "complete_pct": round(100 * (v["people"] - v["issues"]) / v["people"], 1)} for k, v in per_unit.items()]
    units.sort(key=lambda u: (-u["with_issues"], u["unit"]))
    total = len(people)
    summary = {"people": total, "serving": len(serving), "with_issues": len(flagged),
               "complete_pct": round(100 * (total - len(flagged)) / total, 1) if total else 100.0,
               "high": len(found["login_still_open"])}
    return {"summary": summary, "checks": checks, "units": units}
