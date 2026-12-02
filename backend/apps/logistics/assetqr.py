"""QR label payloads for assets, with no Django (so they can be tested on their own).

A label carries `A1.<asset id without dashes>.<check>`. The 6-character check is an HMAC of the id under the system's secret, so a typo,
a damaged label or a hand-made code is refused instead of being matched by luck. The label holds no serial number and no name: scanning it
proves nothing by itself, because looking the asset up still needs a signed-in user with the right scope."""
import hashlib
import hmac
import re
import uuid

PREFIX = "A1"
_PATTERN = re.compile(r"^a1\.([0-9a-f]{32})\.([0-9a-f]{6})$")


def _check(asset_id, secret):
    return hmac.new(secret.encode(), f"asset-qr:{asset_id}".encode(), hashlib.sha256).hexdigest()[:6]


def make(asset_id, secret):
    h = uuid.UUID(str(asset_id)).hex
    return f"{PREFIX}.{h}.{_check(h, secret)}"


def parse(code, secret):
    """The asset id (string) for a valid label payload, else None."""
    m = _PATTERN.match(str(code or "").strip().lower())
    if not m or not hmac.compare_digest(m.group(2), _check(m.group(1), secret)):
        return None
    return str(uuid.UUID(m.group(1)))
