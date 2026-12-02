"""Sending SMS. SMS_BACKEND is "none" (default: nothing is sent; replies are returned to the gateway in the webhook answer and logged as
`queued`) or "http" (POST {"to", "message"} as JSON to SMS_HTTP_URL with `Authorization: Bearer SMS_HTTP_TOKEN`, 5 second limit, which fits
most gateway apps and aggregators; adjust `_http_send` for one with a different shape). A failure is logged and recorded, never raised."""
import json
import logging
import urllib.request

from django.conf import settings

from .models import SmsMessage

log = logging.getLogger("armyhq.sms")


def _http_send(to, body):
    req = urllib.request.Request(settings.SMS_HTTP_URL, data=json.dumps({"to": to, "message": body}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {settings.SMS_HTTP_TOKEN}"}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310 (URL comes from server settings, not from a user)
        return str(r.status)


def send(phone_key, body, reply_to=None):
    """Record and (with the http backend) send one outgoing SMS. Returns the SmsMessage."""
    msg = SmsMessage.objects.create(direction="out", phone_key=phone_key, body=body[:480], status="queued")
    if getattr(settings, "SMS_BACKEND", "none") == "http" and settings.SMS_HTTP_URL:
        try:
            ref = _http_send("+" + phone_key, body)
            SmsMessage.objects.filter(pk=msg.pk).update(status="sent", provider_ref=ref[:80])
            msg.status = "sent"
        except Exception as e:  # network down, gateway refused: the reply is still in the webhook answer
            log.warning("sms send failed: %s", type(e).__name__)
            SmsMessage.objects.filter(pk=msg.pk).update(status="failed", note=type(e).__name__[:200])
            msg.status = "failed"
    return msg
