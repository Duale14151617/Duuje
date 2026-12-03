"""Pure-logic tests (no database): they load the module file directly, so they also run without Django installed."""
import importlib.util
import os


def _load():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dataquality.py")
    spec = importlib.util.spec_from_file_location("dataquality", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_logic():
    q = _load()

    def p(i, name, unit="U1", status="active", sn="S", phone="2525", photo=True, profile=True, login=False):
        return {"id": i, "full_name": name, "name_key": name.lower().replace(" ", ""), "service_number": sn, "phone_key": phone,
                "unit": unit, "unit_name": unit, "status": status, "has_photo": photo, "has_profile": profile, "has_account_active": login}

    people = [
        p("1", "Ali Warsame", sn="A1", phone="111"),                          # clean
        p("2", "Hodan Yusuf", sn="", phone="222"),                            # no service number
        p("3", "Omar Jama", sn="O3", phone="", photo=False, profile=False),   # no phone, photo, profile
        p("4", "Farah Said", sn="F4", phone="333"), p("5", "Amina Nur", sn="N5", phone="333"),   # shared phone
        p("6", "Abdi Aden", sn="B6", phone="444"), p("7", "Abdi  Aden", sn="B7", phone="555"),   # same name, same unit
        p("8", "Old Soldier", status="retired", sn="", phone="", photo=False, login=True),       # left, login open
        p("9", "Gone Man", status="died", sn="", phone="", photo=False),                          # left, nothing to flag
        p("10", "Abdi Aden", unit="U2", sn="B10", phone="666"),                                   # same name, other unit and phone: not a duplicate
    ]
    people[6]["name_key"] = people[5]["name_key"]  # the name key already normalises spaces
    r = q.evaluate(people)
    c = {x["code"]: x for x in r["checks"]}
    ids = lambda code: sorted(x["id"] for x in c[code]["people"])
    assert ids("login_still_open") == ["8"] and c["login_still_open"]["level"] == "high"
    assert ids("no_service_number") == ["2"]
    assert ids("no_phone") == ["3"]
    assert ids("no_photo") == ["3"]
    assert ids("no_profile") == ["3"]
    assert ids("shared_phone") == ["4", "5"]
    assert ids("possible_duplicate") == ["6", "7"]
    assert r["checks"][0]["code"] == "login_still_open"
    s = r["summary"]
    assert s["people"] == 10 and s["serving"] == 8 and s["with_issues"] == 7 and s["high"] == 1
    assert r["units"][0]["unit"] == "U1" and r["units"][0]["with_issues"] == 7
    # the same name and phone in two units is a duplicate wherever it is
    d = q.evaluate([p("a", "Same Person", unit="X", phone="9"), p("b", "Same Person", unit="Y", phone="9")])
    assert sorted(x["id"] for x in {y["code"]: y for y in d["checks"]}["possible_duplicate"]["people"]) == ["a", "b"]
    # lists are capped but counts are complete
    many = q.evaluate([p(str(i), f"N{i}", phone="") for i in range(120)], show=10)
    nop = {y["code"]: y for y in many["checks"]}["no_phone"]
    assert nop["count"] == 120 and len(nop["people"]) == 10 and nop["truncated"]
    assert q.evaluate([])["summary"]["complete_pct"] == 100.0
