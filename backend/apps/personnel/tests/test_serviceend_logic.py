"""Run: python3 backend/apps/personnel/tests/test_serviceend_logic.py  (pure logic, no Django needed)."""
import importlib.util
import pathlib
from datetime import date

spec = importlib.util.spec_from_file_location("serviceend", pathlib.Path(__file__).resolve().parents[1] / "serviceend.py")
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
T = date(2026, 12, 1)


def test_logic():
    assert s.age_on("1966-12-01", T) == 60 and s.age_on("1966-12-02", T) == 59
    assert s.retirement_date("1966-12-01", 60) == date(2026, 12, 1)
    assert s.retirement_date("1968-02-29", 61) == date(2029, 2, 28)
    people = [{"id": "a", "date_of_birth": "1966-12-01"}, {"id": "b", "date_of_birth": "1966-01-15"},
              {"id": "c", "date_of_birth": "1967-02-10"}, {"id": "d", "date_of_birth": "1990-01-01"}, {"id": "e", "date_of_birth": None},
              {"id": "f", "date_of_birth": "1966-05-05"}]
    got = s.suggestions(people, T, 60, 90, listed={"f"})
    assert [g["id"] for g in got] == ["b", "a", "c"], got   # b already passed, a today, c within 90 days (2027-02-10)
    assert got[0]["days"] < 0 and got[1]["days"] == 0
    assert s.suggestions(people, T, 0) == [] and s.suggestions(people, T, None) == []
    c = s.checklist(1, 0, True, False)
    assert c["open"] == 3 and not c["ready"] and c["items"][0]["count"] == 1
    assert s.checklist(0, 0, False, True)["ready"]
    assert s.stage("2026-11-01", T, False, False) == "overdue"
    assert s.stage("2026-11-01", T, True, True) == "complete"
    assert s.stage("2026-11-01", T, True, False) == "overdue"      # items done but still on the books
    assert s.stage("2027-01-15", T, False, False) == "soon" and s.stage("2027-06-01", T, False, False) == "planned"
    rows = [{"stage": "overdue", "checklist": c}, {"stage": "complete", "checklist": c}, {"stage": "soon", "checklist": s.checklist(0, 0, False, True)}]
    sm = s.summarise(rows)
    assert sm["cases"] == 3 and sm["overdue"] == 1 and sm["items_open"] == 3


if __name__ == "__main__":
    test_logic()
    print("pass")
