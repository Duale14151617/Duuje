"""Pure-logic tests (no database): they load the module files directly, so they also run without Django installed."""
import importlib.util, sys, types
from datetime import datetime, timedelta, timezone
import os as _os
_APPS = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))) + _os.sep


def test_logic():
    B = _APPS + "vehicles/"
    pkg = types.ModuleType("veh"); pkg.__path__ = [B]; sys.modules["veh"] = pkg
    def load(n):
        s = importlib.util.spec_from_file_location("veh." + n, B + n + ".py"); m = importlib.util.module_from_spec(s); sys.modules["veh." + n] = m; s.loader.exec_module(m); return m
    load("geo"); c = load("convoy_logic")
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    def trail(lat0, lon0, mins, dlat_per_min=0.0, n=None):
        # fixes every 5 min going back `mins` minutes ending now
        out = []
        t = mins
        while t >= 0:
            out.append((lat0 - dlat_per_min * t, lon0, now - timedelta(minutes=t))); t -= 5
        return out
    # 3 vehicles moving north together ~100 m apart, 0.0005 deg/min ≈ 55 m/min
    m = {"A": trail(8.5, 48.4, 40, 0.0005), "B": trail(8.5008, 48.4, 40, 0.0005), "C": trail(8.4985, 48.4, 40, 0.0005)}
    r = c.evaluate(m, "A", now, 3, 15, 20); print({k: v for k, v in r.items()}); assert all(r[v]["straggler"] is None and r[v]["stopped"] is None and r[v]["silent"] is None for v in "ABC")
    # C falls behind by ~6 km
    m["C"] = trail(8.45, 48.4, 40, 0.0005)
    r = c.evaluate(m, "A", now, 3, 15, 20); print(r["C"], r["_convoy"]); assert r["C"]["straggler"] and r["A"]["straggler"] is None and r["B"]["straggler"] is None
    # C stopped 30 minutes, others keep moving, but still close (200 m)
    m["C"] = [(8.5000 - 0.0005 * 40 + 0.0, 48.4, now - timedelta(minutes=t)) for t in range(40, -1, -5)]
    m["C"] = [(8.4990, 48.4, now - timedelta(minutes=t)) for t in range(40, -1, -5)]
    r = c.evaluate(m, "A", now, 3, 15, 20); print(r["C"]); assert r["C"]["stopped"] == 40 and r["C"]["straggler"] is None
    # whole convoy halts
    m2 = {v: [(8.5 + i * 0.0003, 48.4, now - timedelta(minutes=t)) for t in range(40, -1, -5)] for i, v in enumerate("ABC")}
    r = c.evaluate(m2, "A", now, 3, 15, 20); assert all(r[v]["stopped"] is None for v in "ABC") and r["_convoy"]["halted"]
    # silent: B last fix 45 minutes ago
    m3 = dict(m); m3["B"] = [(a, b, t - timedelta(minutes=45)) for a, b, t in m["B"]][-1:]
    r = c.evaluate({"A": trail(8.5, 48.4, 40, 0.0005), "B": m3["B"], "C": trail(8.4985, 48.4, 40, 0.0005)}, "A", now, 3, 15, 20); print(r["B"]); assert r["B"]["silent"] >= 45 and r["B"]["stopped"] is None
    # never reported
    r = c.evaluate({"A": trail(8.5, 48.4, 40, 0.0005), "Z": []}, "A", now, 3, 15, 20); assert r["Z"]["silent"] == 0
    # two vehicles: non-lead flagged
    r = c.evaluate({"A": trail(8.5, 48.4, 40, 0.0005), "B": trail(8.45, 48.4, 40, 0.0005)}, "A", now, 3, 15, 20); assert r["B"]["straggler"] and r["A"]["straggler"] is None
    r = c.evaluate({"A": trail(8.5, 48.4, 40, 0.0005), "B": trail(8.45, 48.4, 40, 0.0005)}, "B", now, 3, 15, 20); assert r["A"]["straggler"] and r["B"]["straggler"] is None
    print("convoy OK")

