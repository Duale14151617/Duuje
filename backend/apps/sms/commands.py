"""SMS short codes: parsing and wording, with no Django (so it can be tested on its own).

SMS is not encrypted and sender numbers can be faked, so the codes only ever carry and return NON-SENSITIVE facts:
  STR <present> <absent> <leave>   a post reports today's strength count (three numbers). Accepted only from a registered post phone.
  LEAVE <service number>           a soldier asks where their leave request stands. The answer is a status and dates only (never the reason,
                                   the approver or any note), and only when the sender's number is the one on that soldier's record.
  HERE <code> [service number]    a person answers a recall sent from headquarters. <code> is the short code in the recall message; the service
                                   number is needed only when a phone is shared. Counts as "a reply came from the registered number", not as proof.
  HELP                             lists the codes.
Replies are short (one SMS) and say the same thing whether the number, the service number or the match was wrong, so the service cannot be
used to find out who is who."""
import re

MAX_COUNT = 99999
HELP_TEXT = "ArmyHQ SMS: STR <present> <absent> <leave> | LEAVE <service no.> | HERE <code> | HELP"
REPLY_UNKNOWN = "Not recognised. Send HELP for the codes."
REPLY_DENIED = "Could not complete that request."

_SPLIT = re.compile(r"[\s,;:/]+")


def clean_body(body):
    return " ".join(str(body or "").replace("\x00", " ").split())[:160]


def parse(body):
    """(command, args, error). command is "STR", "LEAVE", "HELP" or None. error is a short code when the command is recognised but malformed."""
    parts = [p for p in _SPLIT.split(clean_body(body)) if p]
    if not parts:
        return None, [], None
    cmd, args = parts[0].upper(), parts[1:]
    if cmd in ("HELP", "?"):
        return "HELP", [], None
    if cmd in ("STR", "STRENGTH"):
        if len(args) != 3 or not all(a.isdigit() and len(a) <= 5 for a in args):
            return "STR", [], "format"
        nums = [int(a) for a in args]
        if any(n > MAX_COUNT for n in nums):
            return "STR", [], "format"
        return "STR", nums, None
    if cmd == "HERE":
        if not args or len(args) > 2 or not re.fullmatch(r"[A-Za-z0-9]{4}", args[0]) or (len(args) == 2 and not re.fullmatch(r"[A-Za-z0-9\-]{3,32}", args[1])):
            return "HERE", [], "format"
        return "HERE", [args[0].upper(), args[1].upper() if len(args) == 2 else None], None
    if cmd == "LEAVE":
        if len(args) != 1 or not re.fullmatch(r"[A-Za-z0-9\-]{3,32}", args[0]):
            return "LEAVE", [], "format"
        return "LEAVE", [args[0].upper()], None
    return None, [], None


def last_digits(phone, n=9):
    """The last n digits of a phone number, or "" if there are fewer than n (too short to identify anyone)."""
    d = re.sub(r"\D", "", str(phone or ""))
    return d[-n:] if len(d) >= n else ""


def normalise(phone):
    """Digits only, at most 20."""
    return re.sub(r"\D", "", str(phone or ""))[:20]


def str_reply(unit_code, present, absent, leave, day):
    return f"OK {unit_code} {day:%d%b}: present {present}, absent {absent}, leave {leave}. Received."


def leave_reply(rows):
    """rows: [(status, start_date, end_date)] newest first. Status and dates only."""
    if not rows:
        return "No leave request found in the last 60 days or the next 90."
    return "Leave: " + "; ".join(f"{s} {a:%d%b}-{b:%d%b}" for s, a, b in rows[:3])
