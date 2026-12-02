"""Pure-logic tests (no database): they load the module files directly, so they also run without Django installed."""
import importlib.util
from datetime import date
import uuid
import os as _os
_APPS = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))) + _os.sep


def test_logic():
    B = _APPS
    s = importlib.util.spec_from_file_location("c", B + "sms/commands.py"); c = importlib.util.module_from_spec(s); s.loader.exec_module(c)
    assert c.parse("STR 12 3 1") == ("STR", [12, 3, 1], None)
    assert c.parse("str 12,3,1") == ("STR", [12, 3, 1], None)
    assert c.parse("STR 12 3") == ("STR", [], "format") and c.parse("STR a b c")[2] == "format" and c.parse("STR 1 2 999999")[2] == "format"
    assert c.parse("leave so-123") == ("LEAVE", ["SO-123"], None) and c.parse("LEAVE")[2] == "format"
    assert c.parse("hello")[0] is None and c.parse("")[0] is None and c.parse("help")[0] == "HELP"
    assert c.last_digits("+252 61 234 5678") == "612345678" and c.last_digits("12345") == ""
    assert c.normalise("+252-61 2") == "252612"
    print(c.str_reply("HQ1", 12, 3, 1, date(2026, 12, 2)), "|", c.leave_reply([("approved", date(2026, 12, 10), date(2026, 12, 20))]), "|", c.leave_reply([]))
    # assetqr
    s = importlib.util.spec_from_file_location("q", B + "logistics/assetqr.py"); q = importlib.util.module_from_spec(s); s.loader.exec_module(q)
    u = uuid.uuid4(); code = q.make(u, "secret"); assert q.parse(code, "secret") == str(u) and q.parse(code, "other") is None and q.parse(code[:-1] + ("0" if code[-1] != "0" else "1"), "secret") is None and q.parse("junk", "secret") is None
    assert q.parse(code.upper(), "secret") == str(u)
    print(code, "sms+qr OK")

