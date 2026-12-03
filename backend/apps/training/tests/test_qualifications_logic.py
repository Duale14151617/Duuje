"""Run: python3 backend/apps/training/tests/test_qualifications_logic.py  (pure logic, no Django needed)."""
import importlib.util
import pathlib
from datetime import date

spec = importlib.util.spec_from_file_location("qualifications", pathlib.Path(__file__).resolve().parents[1] / "qualifications.py")
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)
T = date(2026, 12, 1)


def test_logic():
    assert q.add_months(date(2026, 1, 31), 1) == date(2026, 2, 28) and q.add_months(date(2026, 11, 15), 14) == date(2028, 1, 15)
    assert q.expiry_for("2026-03-01", 12) == date(2027, 3, 1) and q.expiry_for("2026-03-01", 0) is None
    assert q.expiry_for("2026-03-01", 12, "2026-09-09") == date(2026, 9, 9)
    assert q.hold_state({"expires_on": "2026-11-30"}, T) == "expired" and q.hold_state({"expires_on": "2027-01-15"}, T) == "expiring"
    assert q.hold_state({"expires_on": "2027-06-01"}, T) == "ok" and q.hold_state({"expires_on": None}, T) == "ok"
    assert q.hold_state({"expires_on": "2030-01-01", "revoked": True}, T) == "revoked"
    people = [{"id": f"p{i}", "full_name": f"Person {i}", "service_number": f"S{i}", "unit": "A"} for i in range(1, 6)]
    quals = [{"id": "fa", "code": "FA", "name": "First aid", "required": True}, {"id": "rg", "code": "RG", "name": "Range", "required": False}]
    hold = [{"personnel": "p1", "qualification": "fa", "expires_on": "2027-12-01"},
            {"personnel": "p2", "qualification": "fa", "expires_on": "2026-06-01"},
            {"personnel": "p2", "qualification": "fa", "expires_on": "2026-12-20"},      # a renewal row beats the lapsed one: expiring
            {"personnel": "p3", "qualification": "fa", "expires_on": "2026-01-01"},
            {"personnel": "p4", "qualification": "fa", "expires_on": "2030-01-01", "revoked": True},
            {"personnel": "p1", "qualification": "rg", "expires_on": "2026-10-01"},
            {"personnel": "zz", "qualification": "fa", "expires_on": "2020-01-01"}]       # not in scope: ignored
    r = q.evaluate(people, quals, hold, T)
    fa = next(x for x in r["by_qualification"] if x["code"] == "FA")
    rg = next(x for x in r["by_qualification"] if x["code"] == "RG")
    assert (fa["ok"], fa["expiring"], fa["expired"], fa["revoked"], fa["missing"]) == (1, 1, 1, 1, 1), fa
    assert (rg["expired"], rg["missing"]) == (1, 0)                                      # optional: nobody is "missing" it
    assert [x["state"] for x in r["flagged"]] == ["expired", "expired", "revoked", "missing", "expiring"], [x["state"] for x in r["flagged"]]
    assert r["summary"]["flagged"] == 4 and r["summary"]["expiring"] == 1
    small = q.evaluate(people, quals, hold, T, show=2)
    assert len(small["flagged"]) == 2 and small["truncated"] and small["summary"]["flagged"] == 4
    assert q.evaluate([], quals, [], T)["summary"]["flagged"] == 0


if __name__ == "__main__":
    test_logic()
    print("pass")
