"""Pure-logic tests (no database): they load the module files directly, so they also run without Django installed."""
import importlib.util, sys, types
import os as _os
_APPS = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))) + _os.sep


def test_logic():
    B = _APPS + "vehicles/"
    pkg = types.ModuleType("veh"); pkg.__path__ = [B]; sys.modules["veh"] = pkg
    def load(n):
        s = importlib.util.spec_from_file_location("veh." + n, B + n + ".py"); m = importlib.util.module_from_spec(s); sys.modules["veh." + n] = m; s.loader.exec_module(m); return m
    load("geo"); w = load("wadi_logic")
    # a N-S wadi along lon 48.40, from lat 8.40 to 8.50
    line = [[8.40, 48.40], [8.45, 48.40], [8.50, 48.40]]
    c = {"id": "w1", "points": line, "buffer_m": 200}
    ok, d = w.near(8.43, 48.4010, line, 200); print("near", ok, round(d)); assert ok and 100 < d < 125
    ok, d = w.near(8.43, 48.4030, line, 200); print("far", ok, round(d)); assert not ok
    b, dd = w.nearest(8.43, 48.4010, [c, {"id": "w2", "points": [[8.43, 48.4012], [8.44, 48.4012]], "buffer_m": 200}]); assert b["id"] == "w2"
    # routes
    cross = [[8.45, 48.39], [8.45, 48.41]]
    h = w.route_hits(cross, [c]); print(h); assert h and h[0]["crosses"]
    parallel = [[8.40, 48.4012], [8.50, 48.4012]]
    h = w.route_hits(parallel, [c]); print(h); assert h and not h[0]["crosses"] and h[0]["distance_m"] < 200
    away = [[8.40, 48.45], [8.50, 48.45]]; assert w.route_hits(away, [c]) == []
    # season
    assert w.season_active("on", [], 1) and not w.season_active("off", [4], 4) and w.season_active("auto", [4, 5], 4) and not w.season_active("auto", [4, 5], 7)
    assert w.clean_months("4, 5,10") == [4, 5, 10]
    try: w.clean_months("13"); assert False
    except ValueError: pass
    # parsing
    gj = {"type": "FeatureCollection", "features": [
     {"type": "Feature", "properties": {"waterway": "stream", "intermittent": "yes", "name": "Wadi Nugaal"}, "geometry": {"type": "LineString", "coordinates": [[48.1, 8.1], [48.2, 8.2], [48.2, 8.2]]}},
     {"type": "Feature", "properties": {"waterway": "river"}, "geometry": {"type": "LineString", "coordinates": [[48.1, 8.1], [48.2, 8.2]]}},
     {"type": "Feature", "properties": {"waterway": "wadi"}, "geometry": {"type": "MultiLineString", "coordinates": [[[48, 8], [48.1, 8.1]], [[49, 9], [49.1, 9.1]]]}}]}
    r = w.parse_map_file(gj); print(len(r), [x["name"] for x in r]); assert len(r) == 3 and r[0]["points"] == [[8.1, 48.1], [8.2, 48.2]]
    assert len(w.parse_map_file(gj, only_seasonal=False)) == 4
    ov = {"elements": [{"type": "way", "id": 5, "tags": {"waterway": "stream", "intermittent": "yes"}, "geometry": [{"lat": 8, "lon": 48}, {"lat": 8.1, "lon": 48.1}]}]}
    assert w.parse_map_file(ov)[0]["osm_id"] == "way/5"
    try: w.parse_map_file({"x": 1}); assert False
    except ValueError: pass
    assert len(w.thin([[i, i] for i in range(1000)], 50)) == 50
    print("wadi OK")

