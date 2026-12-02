"""Pure-logic tests (no database): they load the module files directly, so they also run without Django installed."""
import importlib.util
import os as _os
_APPS = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))) + _os.sep


def test_logic():
    def load(name, path):
        s = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
    B = _APPS + "vehicles/"
    f = load("fuelcheck", B + "fuelcheck.py")
    rows = [dict(id=str(i), vehicle_id=f"VEH-{i}", plate="", category="hilux", litres=100, fuel_entries=2, gps_km=400, trip_km=None, odo_km=None, positions=50) for i in range(4)]
    rows.append(dict(id="x", vehicle_id="VEH-X", plate="", category="hilux", litres=300, fuel_entries=5, gps_km=380, trip_km=None, odo_km=390, positions=50))
    rows.append(dict(id="y", vehicle_id="VEH-Y", plate="", category="bus", litres=200, fuel_entries=3, gps_km=2, trip_km=None, odo_km=None, positions=3))
    rows.append(dict(id="z", vehicle_id="VEH-Z", plate="", category="bus", litres=10, fuel_entries=1, gps_km=None, trip_km=None, odo_km=None, positions=0))
    rows.append(dict(id="w", vehicle_id="VEH-W", plate="", category="hilux", litres=100, fuel_entries=2, gps_km=100, trip_km=None, odo_km=400, positions=9))
    r = f.analyse(rows)
    assert r["peers"]["hilux"]["vehicles"] >= 3
    for v in r["vehicles"]:
        print(v["vehicle_id"], v["l_per_100km"], v["ratio"], [(x["code"], x["level"]) for x in v["flags"]], v["judged"])
    vx = next(v for v in r["vehicles"] if v["vehicle_id"] == "VEH-X"); assert [x["code"] for x in vx["flags"]] == ["high_burn"] and vx["flags"][0]["level"] == "high"
    vy = next(v for v in r["vehicles"] if v["vehicle_id"] == "VEH-Y"); assert [x["code"] for x in vy["flags"]] == ["fuel_without_movement"]
    vz = next(v for v in r["vehicles"] if v["vehicle_id"] == "VEH-Z"); assert vz["flags"] == [] and not vz["judged"]
    vw = next(v for v in r["vehicles"] if v["vehicle_id"] == "VEH-W"); assert "distances_disagree" in [x["code"] for x in vw["flags"]]
    assert r["vehicles"][0]["vehicle_id"] in ("VEH-X", "VEH-Y")
    try: f.clean_params({"tolerance": 99}); assert False
    except ValueError as e: assert str(e) == "tolerance"
    print("fuel OK")

