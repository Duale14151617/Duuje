"""Run: python3 backend/apps/vehicles/tests/test_incidents_logic.py  (pure logic, no Django needed)."""
import importlib.util
import pathlib
from datetime import date

spec = importlib.util.spec_from_file_location("incidents", pathlib.Path(__file__).resolve().parents[1] / "incidents.py")
i = importlib.util.module_from_spec(spec)
spec.loader.exec_module(i)
T = date(2026, 12, 1)


def test_logic():
    assert i.can_move("reported", "assessed") and i.can_move("assessed", "closed") and i.can_move("reported", "closed")
    assert not i.can_move("closed", "reported") and not i.can_move("assessed", "reported") and not i.can_move("reported", "nonsense")
    assert not i.may_assess("Ali", " ali ") and i.may_assess("ali", "omar")
    assert i.may_assess("", "omar") and i.may_assess("ali", "")
    rows = [{"vehicle": "v1", "driver": "p1", "occurred_on": "2026-11-01"},
            {"vehicle": "v1", "driver": "p2", "occurred_on": date(2026, 10, 1)},
            {"vehicle": "v1", "driver": None, "occurred_on": "2026-09-01"},
            {"vehicle": "v2", "driver": "p1", "occurred_on": "2026-11-20"},
            {"vehicle": "v3", "driver": "p3", "occurred_on": "2025-01-01"},   # outside the window
            {"vehicle": "v3", "driver": "p3", "occurred_on": "2026-12-05"}]   # in the future: ignored
    r = i.repeats(rows, T)
    assert r["vehicles"] == [{"id": "v1", "count": 3}], r
    assert r["drivers"] == [{"id": "p1", "count": 2}], r
    assert i.repeats(rows, T, days=30)["vehicles"] == []
    s = i.summarise([{"status": "reported", "severity": "serious"}, {"status": "assessed", "severity": "minor"},
                     {"status": "closed", "severity": "serious"}])
    assert s == {"open": 2, "reported": 1, "assessed": 1, "closed": 1, "serious_open": 1}, s


if __name__ == "__main__":
    test_logic()
    print("pass")
