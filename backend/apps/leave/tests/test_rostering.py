"""Pure-logic tests (no database): they load the module files directly, so they also run without Django installed."""
import importlib.util
from datetime import date, timedelta
import os as _os
_APPS = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))) + _os.sep


def test_logic():
    B = _APPS + "leave/"
    s = importlib.util.spec_from_file_location("r", B + "rostering.py"); r = importlib.util.module_from_spec(s); s.loader.exec_module(r)
    d0 = date(2026, 12, 7); days = [d0 + timedelta(days=i) for i in range(14)]
    people = [f"p{i}" for i in range(8)]
    leave = {("p0", d) for d in days[:5]}
    out = r.suggest(people, days, leave, {}, {}, {"night": 2, "day": 2, "standby": 1})
    assert not out["shortfalls"], out["shortfalls"]
    assert all((e["personnel"], e["date"]) not in leave for e in out["entries"])
    by = {}
    for e in out["entries"]: by.setdefault((e["personnel"], e["date"]), []).append(e["shift"])
    assert all(len(v) == 1 for v in by.values())
    for p in people:
        for d in days[1:]:
            if by.get((p, d - timedelta(days=1))) == ["night"]: assert by.get((p, d)) in (None, ["night"]), (p, d)
        run = 0
        for d in days:
            run = run + 1 if by.get((p, d)) == ["night"] else 0; assert run <= 2
    f = out["fairness"]; print(f["nights_min"], f["nights_max"]); assert f["nights_max"] - f["nights_min"] <= 2
    assert out == r.suggest(people, days, leave, {}, {}, {"night": 2, "day": 2, "standby": 1})
    short = r.suggest(["a", "b"], days[:2], set(), {}, {}, {"night": 1, "day": 3, "standby": 0}); assert short["shortfalls"]
    # history: p0 did many nights before -> gets fewer
    hist = {"p0": {d0 - timedelta(days=i): "night" for i in range(1, 8, 2)}}
    o2 = r.suggest(people, days, set(), hist, {}, {"night": 1, "day": 0, "standby": 0}); pp = o2["fairness"]["per_person"]; assert pp["p0"]["night"] <= min(v["night"] for k, v in pp.items() if k != "p0") + 4
    # existing kept
    ex = {("p1", days[0]): "night"}
    o3 = r.suggest(people, days[:1], set(), {}, ex, {"night": 2, "day": 0, "standby": 0}); assert len(o3["entries"]) == 1 and o3["entries"][0]["personnel"] != "p1"
    print("roster OK")

