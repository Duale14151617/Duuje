"""Run: python3 backend/apps/dashboard/tests/test_morning_logic.py  (pure logic, no Django needed)."""
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location("morning_logic", pathlib.Path(__file__).resolve().parents[1] / "morning_logic.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_logic():
    assert m.attention({}) == 0 and m.attention({"attendance": None, "due": None, "vehicles": None, "people": None, "recalls": None}) == 0
    s = {"attendance": {"not_recorded": 4}, "due": [{"count": 3}, {"count": 2}],
         "vehicles": {"service": {"overdue": 2, "due_soon": 1}, "drivers": {"flagged": 1}, "incidents": {"open": 3}},
         "people": {"qualifications": {"expired": 1, "revoked": 1, "missing": 2, "expiring": 9}, "service_end": {"overdue": 1, "soon": 1, "items_open": 7},
                    "record_quality": {"with_issues": 5}},
         "recalls": [{"unaccounted": 6}, {"unaccounted": 0}]}
    # expiring qualifications and open handover items are shown on the page but are not "needs attention today" on their own
    assert m.attention(s) == 4 + 5 + 4 + 3 + 4 + 2 + 5 + 6, m.attention(s)
    assert m.attention({"vehicles": {"service": None, "drivers": {}}, "people": {"qualifications": {}}}) == 0


if __name__ == "__main__":
    test_logic()
    print("pass")
