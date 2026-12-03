"""Run: python3 backend/apps/sms/tests/test_recall_logic.py  (pure logic, no Django needed)."""
import importlib.util
import pathlib

here = pathlib.Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, here / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


r, c = load("recall"), load("commands")


def test_logic():
    picks = iter("ABCD")
    assert r.new_code(lambda alphabet: next(picks)) == "ABCD" and all(ch in r.ALPHABET for ch in r.new_code(lambda s: s[0]))
    assert r.message_text("  Report to HQ at 0600.  ", "K7QM") == "Report to HQ at 0600. Reply HERE K7QM"
    assert len(r.message_text("x" * 300, "K7QM")) <= 160 and r.reminder_text("Go", "K7QM").startswith("Reminder: Go Reply HERE")
    rec = [{"id": "a", "phone": "252612345678", "service_number": "SO-1"}, {"id": "b", "phone": "252612345678", "service_number": "SO-2"},
           {"id": "c", "phone": "252619999999", "service_number": "SO-3"}]
    assert r.match_reply(rec, "+252 61 999 9999") == "c"
    assert r.match_reply(rec, "612345678") is None                      # shared phone, no service number: ambiguous
    assert r.match_reply(rec, "612345678", "so-2") == "b"
    assert r.match_reply(rec, "612345678", "SO-9") is None
    assert r.match_reply(rec, "12345") is None and r.match_reply(rec, "") is None and r.match_reply([], "612345678") is None
    rows = [{"replied_at": "t"}, {"send_status": "sent"}, {"send_status": "failed"}, {"send_status": "no_phone"}, {"send_status": "sent", "replied_at": "t"}]
    s = r.summarise(rows)
    assert s == {"replied": 2, "awaiting": 1, "failed": 1, "no_phone": 1, "total": 5, "unaccounted": 3}, s
    assert c.parse("here k7qm") == ("HERE", ["K7QM", None], None)
    assert c.parse("HERE k7qm so-2") == ("HERE", ["K7QM", "SO-2"], None)
    assert c.parse("HERE")[2] == "format" and c.parse("HERE abc")[2] == "format" and c.parse("HERE abcd e")[2] == "format"
    assert c.parse("STR 1 2 3") == ("STR", [1, 2, 3], None) and len(c.HELP_TEXT) <= 160


if __name__ == "__main__":
    test_logic()
    print("pass")
