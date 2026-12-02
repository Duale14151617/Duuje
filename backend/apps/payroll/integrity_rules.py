"""Payroll integrity rules: the arithmetic only (no database, no Django), so every rule can be read, reviewed and tested on its own.

PURPOSE. These rules raise FLAGS for a person to review. A flag is a question, not a finding: it never blocks, holds, reduces or changes
a payment, it never says anyone did something wrong, and it is not shown to the person it is about. Real life produces every one of
these patterns innocently (a unit that has not entered attendance yet, a family sharing a phone for mobile money, a soldier on unpaid
leave whose pay was not stopped in time). The reviewers record what they found; nothing else happens automatically.

THE RULES (each one is listed again, in plain words, on the review screen, because the institution that owns the data must approve them):
  no_activity       Paid in each of the last N months, yet in those N months there is no attendance record, no leave, no duty-roster
                    entry and no sign-in for the person, while the person's unit DID record attendance for others. (Units that record
                    no attendance at all are left out, so a unit that has not started using the system does not flag everyone.)
  absent_throughout Paid in each of the last N months, with attendance recorded in those months and every record "absent".
  paid_on_leave     Paid for a month that approved leave of a type the institution has named as UNPAID covers from the first day to the
                    last. Off until the institution lists which leave types are unpaid.
  shared_phone      Two or more people paid in the latest month have the same phone number on their personnel record.
  shared_payee      Two or more different people were sent salary to the same mobile-money number or bank account in the last N months.
"""
import hashlib
import re

RULES = {
    "no_activity": "Paid for several months with no attendance, leave, roster or sign-in record",
    "absent_throughout": "Paid for several months while recorded absent every day",
    "paid_on_leave": "Paid for a whole month covered by approved unpaid leave",
    "shared_phone": "Shares a phone number with another person on the payroll",
    "shared_payee": "Salary sent to the same account or mobile number as another person",
}
DEFAULT_MONTHS = 3
MONTHS_RANGE = (1, 12)
MIN_PHONE_DIGITS = 7
MAX_PEERS_SHOWN = 5


def month_index(year, month):
    return year * 12 + (month - 1)


def window_months(periods, n):
    """The n most recent consecutive months ending at the latest paid period. periods: iterable of (year, month). Returns [] when there are no periods."""
    latest = max((month_index(y, m) for y, m in periods), default=None)
    if latest is None:
        return []
    return [(i // 12, i % 12 + 1) for i in range(latest - n + 1, latest + 1)]


def period_key(year, month):
    return f"{year:04d}-{month:02d}"


def normalise_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    return digits if len(digits) >= MIN_PHONE_DIGITS else ""


def payee_fingerprint(method, details):
    """A stable fingerprint of where a salary was sent, from the decrypted details (mobile number, or bank name + account number).
    Held in memory for the length of a scan; never stored and never shown."""
    parts = [re.sub(r"[^a-z0-9]", "", str(v).lower()) for _k, v in sorted((details or {}).items())]
    body = "|".join(p for p in parts if p)
    return hashlib.sha256(f"{method}:{body}".encode()).hexdigest() if body else ""


def _digest(ids):
    return hashlib.sha256(",".join(sorted(map(str, ids))).encode()).hexdigest()[:12]


def evaluate(people, months, params, phone_groups=None, payee_groups=None):
    """people: list of dicts
          id, service_number, unit_id, unit_reports (bool: the unit recorded any attendance in the window),
          paid: set of (year, month), attendance: {(year, month): (records, absent_records)}, leave_any (bool: approved leave overlaps the window),
          roster_any (bool), signed_in (bool), unpaid_leave_months: set of (year, month) fully covered by listed unpaid leave
       months: the window, oldest first (see window_months).
       phone_groups / payee_groups: {fingerprint: [person ids]} (only groups with two or more people matter).
       params: {"months": N, "unpaid_leave_types": [...]}.
       Returns a list of flags {person, rule, level, period, key, detail}."""
    flags = []
    if not months:
        return flags
    last = months[-1]
    by_id = {p["id"]: p for p in people}

    def add(p, rule, level, period, detail, discriminator=""):
        flags.append({"person": p["id"], "rule": rule, "level": level, "period": period,
                      "key": f"{rule}:{p['id']}:{period_key(*period)}{(':' + discriminator) if discriminator else ''}", "detail": detail})

    for p in people:
        paid_all = all(m in p["paid"] for m in months)
        recs = [p["attendance"].get(m, (0, 0)) for m in months]
        total, absent = sum(r[0] for r in recs), sum(r[1] for r in recs)
        if paid_all and p["unit_reports"] and total == 0 and not p["leave_any"] and not p["roster_any"] and not p["signed_in"]:
            add(p, "no_activity", "review", last, {"months": len(months), "from": period_key(*months[0]), "to": period_key(*months[-1])})
        if paid_all and total > 0 and absent == total:
            add(p, "absent_throughout", "review", last, {"months": len(months), "records": total})
        for m in sorted(p["unpaid_leave_months"]):
            if m in p["paid"] and m in months:
                add(p, "paid_on_leave", "info", m, {"month": period_key(*m)})

    for group_kind, groups in (("shared_phone", phone_groups or {}), ("shared_payee", payee_groups or {})):
        for ids in groups.values():
            ids = sorted(set(ids), key=str)
            if len(ids) < 2:
                continue
            for pid in ids:
                p = by_id.get(pid)
                if p is None:
                    continue
                others = [by_id[o]["service_number"] or "(no service number)" for o in ids if o != pid and o in by_id]
                add(p, group_kind, "review", last, {"others": len(ids) - 1, "service_numbers": others[:MAX_PEERS_SHOWN], "more": max(0, len(others) - MAX_PEERS_SHOWN)},
                    discriminator=_digest(ids))
    flags.sort(key=lambda f: (f["rule"], str(f["person"])))
    return flags


def clean_params(raw):
    """Policy values to scan settings. months: whole number 1-12. unpaid_leave_types: comma-separated codes. Raises ValueError(name)."""
    raw = raw or {}
    try:
        n = int(str(raw.get("months") or DEFAULT_MONTHS).strip())
    except ValueError:
        raise ValueError("months")
    if not MONTHS_RANGE[0] <= n <= MONTHS_RANGE[1]:
        raise ValueError("months")
    types = [t.strip().lower() for t in str(raw.get("unpaid_leave_types") or "").replace(";", ",").split(",") if t.strip() and t.strip().lower() != "none"]
    return {"months": n, "unpaid_leave_types": types}
