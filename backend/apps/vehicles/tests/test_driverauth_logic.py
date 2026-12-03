"""Run: python3 backend/apps/vehicles/tests/test_driverauth_logic.py  (pure logic, no Django needed)."""
import importlib.util
import pathlib
from datetime import date

spec = importlib.util.spec_from_file_location("driverauth", pathlib.Path(__file__).resolve().parents[1] / "driverauth.py")
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
T = date(2026, 12, 1)


def test_logic():
    assert d.auth_state({"expires_on": "2026-11-30"}, T) == "expired"
    assert d.auth_state({"expires_on": "2026-12-31"}, T) == "expiring"
    assert d.auth_state({"expires_on": "2027-01-01"}, T) == "ok"
    assert d.auth_state({"expires_on": "2026-12-01"}, T) == "expiring"  # the expiry day itself is still valid
    assert d.auth_state({"expires_on": "2030-01-01", "revoked": True}, T) == "revoked"
    assert d.auth_state({"expires_on": None}, T) == "ok"
    veh = [{"id": "v1", "vehicle_id": "V-1", "category": "truck", "driver": "p1", "unit": "A"},
           {"id": "v2", "vehicle_id": "V-2", "category": "truck", "driver": "p2", "unit": "A"},
           {"id": "v3", "vehicle_id": "V-3", "category": "car", "driver": "p1", "unit": "A"},
           {"id": "v4", "vehicle_id": "V-4", "category": "car", "driver": None, "unit": "A"},
           {"id": "v5", "vehicle_id": "V-5", "category": "truck", "driver": "p3", "unit": "B"}]
    auths = [{"personnel": "p1", "category": "truck", "expires_on": "2027-06-01"},
             {"personnel": "p2", "category": "truck", "expires_on": "2026-01-01"},
             {"personnel": "p2", "category": "truck", "expires_on": "2026-12-10"},   # a renewal row beats the lapsed one
             {"personnel": "p3", "category": "truck", "expires_on": "2030-01-01", "revoked": True}]
    r = d.evaluate(veh, auths, T)
    st = {x["vehicle_id"]: x["state"] for x in r["vehicles"]}
    assert st == {"V-1": "ok", "V-2": "expiring", "V-3": "missing", "V-5": "revoked"}, st
    assert [x["vehicle_id"] for x in r["vehicles"]][:2] == ["V-5", "V-3"]  # revoked, then missing, before expiring and ok
    s = r["summary"]
    assert s["flagged"] == 2 and s["no_driver"] == 1 and s["with_driver"] == 4 and s["expiring"] == 1 and s["ok"] == 1
    assert d.evaluate([], [], T)["summary"]["flagged"] == 0


if __name__ == "__main__":
    test_logic()
    print("pass")
