"""Pure-logic tests (no database): they load the module file directly, so they also run without Django installed."""
import importlib.util
import os
from datetime import date


def _load():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "servicedue.py")
    spec = importlib.util.spec_from_file_location("servicedue", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_logic():
    s = _load()
    D = date
    today = D(2026, 12, 1)
    assert s.add_months(D(2026, 8, 31), 6) == D(2027, 2, 28)
    assert s.add_months(D(2026, 7, 15), 6) == D(2027, 1, 15)
    assert s.add_months(D(2026, 12, 31), 12) == D(2027, 12, 31)
    assert s.odometer_at([(D(2026, 1, 1), 100), (D(2026, 3, 1), 500)], D(2026, 2, 1)) == (100, "before")
    assert s.odometer_at([(D(2026, 3, 1), 500)], D(2026, 2, 1)) == (500, "after")
    assert s.odometer_at([], D(2026, 2, 1)) == (None, None)
    for bad in ({"every_km": "x"}, {"every_months": "100"}, {"open_days": "0"}):
        try:
            s.clean_params(bad)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass
    assert s.clean_params({})["every_km"] == 10000

    def veh(i, readings, services, opened=()):
        return {"id": i, "vehicle_id": i, "readings": readings, "services": services, "open_records": list(opened)}

    fleet = [
        veh("OK", [(D(2026, 10, 1), 50000), (D(2026, 11, 20), 52000)], [{"date": D(2026, 10, 1), "next_due_date": None}]),
        veh("KMOVER", [(D(2026, 9, 1), 50000), (D(2026, 11, 20), 61500)], [{"date": D(2026, 9, 1), "next_due_date": None}]),
        veh("DATEOVER", [(D(2026, 1, 10), 10000), (D(2026, 2, 1), 11000)], [{"date": D(2026, 1, 10), "next_due_date": None}]),
        veh("SOONKM", [(D(2026, 10, 1), 50000), (D(2026, 11, 25), 59500)], [{"date": D(2026, 10, 1), "next_due_date": None}]),
        veh("SOONDATE", [(D(2026, 6, 10), 1000), (D(2026, 6, 20), 1200)], [{"date": D(2026, 6, 10), "next_due_date": None}]),
        veh("EXPLICIT", [(D(2026, 10, 1), 1000)], [{"date": D(2026, 9, 1), "next_due_date": D(2026, 11, 1)}]),
        veh("NEVER", [(D(2026, 10, 1), 1000)], []),
        veh("INSHOP", [(D(2026, 1, 1), 1)], [{"date": D(2026, 1, 10), "next_due_date": None}], [{"kind": "service", "performed_on": D(2026, 11, 28)}]),
        veh("STUCK", [(D(2026, 11, 20), 100)], [{"date": D(2026, 11, 1), "next_due_date": None}], [{"kind": "repair", "performed_on": D(2026, 9, 1)}]),
        veh("NOODO", [], [{"date": D(2026, 11, 1), "next_due_date": None}]),
    ]
    r = s.evaluate(fleet, today)
    by = {x["id"]: x for x in r["vehicles"]}
    assert by["OK"]["state"] == "ok" and by["OK"]["km_since_service"] == 2000
    assert by["KMOVER"]["state"] == "overdue" and by["KMOVER"]["reasons"][0]["code"] == "km_overdue"
    assert by["DATEOVER"]["state"] == "overdue" and any(x["code"] == "date_overdue" for x in by["DATEOVER"]["reasons"])
    assert by["SOONKM"]["state"] == "due_soon" and by["SOONKM"]["reasons"][0]["code"] == "km_soon"
    assert by["SOONDATE"]["state"] == "due_soon" and by["SOONDATE"]["next_due_date"] == "2026-12-10"
    assert by["EXPLICIT"]["state"] == "overdue" and by["EXPLICIT"]["next_due_date"] == "2026-11-01"
    assert by["NEVER"]["state"] == "unknown"
    assert by["INSHOP"]["state"] == "in_workshop"
    assert by["STUCK"]["state"] == "ok" and by["STUCK"]["reasons"][0]["code"] == "workshop_long"
    assert by["NOODO"]["state"] == "ok" and by["NOODO"]["reasons"][0]["code"] == "km_unknown"
    states = [x["state"] for x in r["vehicles"]]
    assert states == sorted(states, key=lambda z: s.ORDER[z])
    assert r["summary"]["overdue"] == 3 and r["summary"]["long_in_workshop"] == 1 and r["summary"]["vehicles"] == len(fleet)
    # distance rule switched off
    off = s.evaluate([fleet[1]], today, {"every_km": "0"})["vehicles"][0]
    assert off["state"] == "ok"
    # the most overdue by distance comes first
    two = s.evaluate([veh("A", [(D(2026, 9, 1), 0), (D(2026, 11, 1), 10500)], [{"date": D(2026, 9, 1), "next_due_date": None}]),
                      veh("B", [(D(2026, 9, 1), 0), (D(2026, 11, 1), 18000)], [{"date": D(2026, 9, 1), "next_due_date": None}])], today)
    assert [x["id"] for x in two["vehicles"]] == ["B", "A"]
    # a category rule overrides the shared interval and the result says so
    v = veh("TRK", [(D(2026, 9, 1), 0), (D(2026, 11, 1), 6000)], [{"date": D(2026, 9, 1), "next_due_date": None}])
    assert s.evaluate([v], today)["vehicles"][0]["state"] == "ok"
    v["rule"], v["rule_source"] = {"every_km": 5000}, "category"
    got = s.evaluate([v], today)["vehicles"][0]
    assert got["state"] == "overdue" and got["interval"] == {"every_km": 5000, "every_months": 6, "source": "category"}
    assert s.evaluate([veh("D", [], [])], today)["vehicles"][0]["interval"]["source"] == "default"
