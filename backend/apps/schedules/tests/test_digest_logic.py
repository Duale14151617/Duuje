"""Run: python3 backend/apps/schedules/tests/test_digest_logic.py  (pure logic, no Django needed)."""
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location("digest", pathlib.Path(__file__).resolve().parents[1] / "digest.py")
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)


def test_logic():
    totals = dict(serving=100, on_file=120, active=90, on_leave=6, suspended=3, jailed=1, joined=4, left=2, promoted=5)
    groups = [{"kind": "id_cards", "count": 7}, {"kind": "leave_ending", "count": 0}, {"kind": "training_open", "count": 2}]
    svc = {"overdue": 3, "due_soon": 2, "unknown": 0, "long_in_workshop": 1}
    dq = {"people": 120, "with_issues": 12, "complete_pct": 90.0, "high": 1}
    due = d.due_lines(groups)
    assert "  ID cards expiring within 30 days: 7" in due and not any("Leave" in x for x in due)
    assert d.due_lines([{"kind": "id_cards", "count": 0}]) == []
    s = d.service_lines(svc)
    assert "  Overdue for service: 3" in s and not any("No service" in x for x in s)
    assert d.service_lines({}) == [] and d.quality_lines({"with_issues": 0}) == []
    q = d.quality_lines(dq)
    assert any("12 of 120 (90.0% complete)" in x for x in q) and any("still able to sign in: 1" in x for x in q)
    n = d.attention_count(groups, svc, dq)
    assert n == 9 + 5 + 12
    text = d.compose("Weekly", "Banadir", "2026-11-25 to 2026-12-01", "2026-12-01 08:00",
                     [d.strength_lines(totals), due, s, q], link="https://x.example", attention=n)
    assert "26 item(s) need attention this week." in text and "Serving ........ 100" in text and text.endswith("schedule.\n")
    assert d.driver_lines({"flagged": 2, "expiring": 0}) == ["DRIVER LICENCES", "  Vehicles whose driver has no valid licence for the category: 2", ""]
    assert d.driver_lines({}) == [] and d.service_end_lines({"overdue": 0}) == []
    se = d.service_end_lines({"overdue": 1, "soon": 2, "items_open": 5})
    assert "  Service ends overdue: 1" in se and "  Handover items still open: 5" in se
    assert d.attention_count(groups, svc, dq, {"flagged": 2}, {"overdue": 1, "soon": 2, "items_open": 5}) == n + 2 + 3
    ql = d.qualification_lines({"expired": 2, "revoked": 1, "missing": 4, "expiring": 0})
    assert ql == ["QUALIFICATIONS", "  Qualifications lapsed or revoked: 3", "  Required qualifications with no record: 4", ""] and d.qualification_lines({}) == []
    assert d.attention_count(groups, svc, dq, None, None, {"expired": 2, "missing": 1, "expiring": 1}) == n + 4
    quiet = d.compose("Weekly", "A", "p", "t", [d.strength_lines(totals)], attention=0)
    assert "Nothing needs attention this week." in quiet and "COMING DUE" not in quiet
    assert "Open Army HQ" not in quiet


if __name__ == "__main__":
    test_logic()
    print("pass")
