"""Suggested duty roster: the arithmetic only (no database, no Django), so the rules can be read and tested on their own.

It PROPOSES; it never saves. The commander looks at the proposal, changes what they like, and only then applies it through the normal
roster assignment (which still refuses duty for anyone on approved leave).

Rules, in the order they are applied each day:
  * Nobody on approved leave is rostered. Nobody already given a shift that day (kept as it is) is given another.
  * Nobody works more than `max_consecutive_days` duty days in a row (counting history before the first day), so everyone gets rest.
  * Nobody is put on a day shift or standby the morning after a night shift.
  * Nobody works more than `max_consecutive_nights` nights in a row.
  * Night shifts are filled first, from the people with the FEWEST nights so far (history included), then the longest since their last
    night. Day shifts and standby then go to the people with the fewest of that shift so far. Ties break by a stable order, so the same
    inputs always give the same roster.
If there are not enough people for a shift, the shortfall is reported rather than hidden.
"""
from datetime import timedelta

SHIFTS = ("night", "day", "standby")


def suggest(people, days, leave, history, existing, need, max_consecutive_nights=2, max_consecutive_days=6, posts=None):
    """people: list of ids. days: list of dates, in order. leave: set of (id, date) on approved leave.
    history: {id: {date: shift}} for the weeks BEFORE days[0]. existing: {(id, date): shift} already set inside the period (kept).
    need: {"night": n, "day": n, "standby": n}. Returns {"entries", "shortfalls", "fairness"}."""
    posts = posts or {}
    people = sorted(people, key=str)
    shift_on = {}  # (id, date) -> shift (history + existing + proposals)
    for pid, h in history.items():
        for d, s in h.items():
            shift_on[(pid, d)] = s
    shift_on.update(existing)
    counts = {pid: {s: 0 for s in SHIFTS} for pid in people}
    last_night = {pid: None for pid in people}
    for (pid, d), s in sorted(shift_on.items(), key=lambda x: x[0][1]):
        if pid in counts and s in SHIFTS:
            counts[pid][s] += 1
            if s == "night":
                last_night[pid] = d
    entries, shortfalls = [], []

    def run(pid, day, pred):
        n, d = 0, day - timedelta(days=1)
        while pred(shift_on.get((pid, d))):
            n += 1
            d -= timedelta(days=1)
        return n

    for day in days:
        taken = {pid for pid in people if (pid, day) in existing}
        for shift in SHIFTS:
            want = int(need.get(shift, 0)) - sum(1 for pid in taken if existing.get((pid, day)) == shift)
            if want <= 0:
                continue
            ok = []
            for pid in people:
                if pid in taken or (pid, day) in leave:
                    continue
                if run(pid, day, lambda s: s in SHIFTS) >= max_consecutive_days:
                    continue
                prev = shift_on.get((pid, day - timedelta(days=1)))
                if shift != "night" and prev == "night":
                    continue
                if shift == "night" and run(pid, day, lambda s: s == "night") >= max_consecutive_nights:
                    continue
                ok.append(pid)
            far = day.toordinal()
            ok.sort(key=lambda pid: (counts[pid][shift], (last_night[pid].toordinal() if shift == "night" and last_night[pid] else -far), sum(counts[pid].values()), str(pid)))
            chosen = ok[:want]
            for pid in chosen:
                taken.add(pid)
                shift_on[(pid, day)] = shift
                counts[pid][shift] += 1
                if shift == "night":
                    last_night[pid] = day
                entries.append({"personnel": pid, "date": day, "shift": shift, "post": posts.get(shift, "")})
            if len(chosen) < want:
                shortfalls.append({"date": day, "shift": shift, "needed": want, "got": len(chosen)})
    nights = [c["night"] for c in counts.values()]
    fairness = {"nights_min": min(nights, default=0), "nights_max": max(nights, default=0),
                "per_person": {str(pid): dict(c) for pid, c in counts.items()}}
    return {"entries": entries, "shortfalls": shortfalls, "fairness": fairness}
