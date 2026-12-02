"""Pure-logic tests (no database): they load the module files directly, so they also run without Django installed."""
import importlib.util
import os as _os
_APPS = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))) + _os.sep


def test_logic():
    B = _APPS + "payroll/"
    s = importlib.util.spec_from_file_location("ir", B + "integrity_rules.py"); ir = importlib.util.module_from_spec(s); s.loader.exec_module(ir)
    months = ir.window_months([(2026, 8), (2026, 9), (2026, 10)], 3); assert months == [(2026, 8), (2026, 9), (2026, 10)], months
    assert ir.window_months([(2026, 1)], 3) == [(2025, 11), (2025, 12), (2026, 1)]
    assert ir.window_months([], 3) == []
    def P(i, **kw):
        d = dict(id=i, service_number=f"S{i}", unit_id="u", unit_reports=True, paid=set(months), attendance={m: (20, 0) for m in months}, leave_any=False, roster_any=False, signed_in=False, unpaid_leave_months=set())
        d.update(kw); return d
    people = [P("a"), P("b", attendance={}), P("c", attendance={m: (20, 20) for m in months}), P("d", attendance={}, unit_reports=False),
              P("e", attendance={}, leave_any=True), P("f", attendance={}, signed_in=True), P("g", paid={(2026, 9), (2026, 10)}, attendance={}),
              P("h", unpaid_leave_months={(2026, 9)}), P("i"), P("j")]
    fl = ir.evaluate(people, months, {"months": 3}, phone_groups={"x": ["i", "j"]}, payee_groups={"y": ["a", "i"], "z": ["solo"]})
    got = sorted((f["person"], f["rule"]) for f in fl); print(got)
    assert got == sorted([("b", "no_activity"), ("c", "absent_throughout"), ("h", "paid_on_leave"), ("i", "shared_phone"), ("j", "shared_phone"), ("a", "shared_payee"), ("i", "shared_payee")])
    sp = next(f for f in fl if f["person"] == "i" and f["rule"] == "shared_phone"); assert sp["detail"]["service_numbers"] == ["Sj"] and sp["key"].startswith("shared_phone:i:2026-10:")
    assert len({f["key"] for f in fl}) == len(fl)
    assert ir.normalise_phone("+252 61-234 5678") == "252612345678" and ir.normalise_phone("123") == ""
    f1 = ir.payee_fingerprint("sahal", {"mobile_number": "+252 61 234 5678"}); f2 = ir.payee_fingerprint("sahal", {"mobile_number": "252612345678"}); assert f1 == f2 and f1
    assert ir.payee_fingerprint("bank_transfer", {"bank_name": "X", "account_number": "1"}) != ir.payee_fingerprint("sahal", {"mobile_number": "1"})
    assert ir.clean_params({"months": "4", "unpaid_leave_types": "Unpaid, study"}) == {"months": 4, "unpaid_leave_types": ["unpaid", "study"]}
    for bad in ({"months": "0"}, {"months": "x"}, {"months": "13"}):
        try: ir.clean_params(bad); assert False
        except ValueError: pass
    print("integrity rules OK")

