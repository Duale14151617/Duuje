"""Unit recall by SMS: the rules for codes, matching a reply to a person, and counting. No Django, so it can be tested on its own.

A recall goes to every serving person in a unit who has a phone number on file. Each message carries a short code; a person answers
"HERE <code>". A reply is matched on the LAST NINE DIGITS of the sender's number, as the leave check does. If two people on the list share
a phone the reply must also carry a service number, otherwise it is not matched: one reply never counts for two people. A match means
"a reply came from the number on this person's record", not proof that the person sent it (SMS sender numbers can be faked).
"""
import re

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O/1/I/L: easy to read out and type
CODE_LEN = 4
MAX_BODY = 110  # leaves room in one 160-character SMS for the instruction that follows
STATES = ("replied", "awaiting", "failed", "no_phone")


def new_code(choice):
    """`choice` picks one character from a string (random.SystemRandom().choice in the service, a stub in tests)."""
    return "".join(choice(ALPHABET) for _ in range(CODE_LEN))


def message_text(body, code):
    return f"{body.strip()[:MAX_BODY]} Reply HERE {code}"


def reminder_text(body, code):
    return "Reminder: " + message_text(body, code)


def tail(phone, n=9):
    d = re.sub(r"\D", "", str(phone or ""))
    return d[-n:] if len(d) >= n else ""


def match_reply(recipients, sender_phone, service_number=None):
    """recipients: dicts with id, phone (digits), service_number, for ONE recall. Returns the matched recipient id, or None when nobody or
    more than one person fits (a shared phone without a service number, a wrong service number, or an unknown number)."""
    t = tail(sender_phone)
    if not t:
        return None
    hits = [r for r in recipients if tail(r.get("phone")) == t]
    if service_number:
        hits = [r for r in hits if str(r.get("service_number") or "").upper() == str(service_number).upper()]
    return hits[0]["id"] if len(hits) == 1 else None


def state(r):
    """One recipient: replied, awaiting (sent, no reply yet), failed (the gateway refused it) or no_phone (nothing to send to)."""
    if r.get("replied_at"):
        return "replied"
    return {"failed": "failed", "no_phone": "no_phone"}.get(r.get("send_status"), "awaiting")


def summarise(recipients):
    s = {k: 0 for k in STATES}
    for r in recipients:
        s[state(r)] += 1
    s["total"] = len(recipients)
    s["unaccounted"] = s["total"] - s["replied"]
    return s
