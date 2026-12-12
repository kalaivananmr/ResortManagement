"""Publish the WhatsApp booking form (12 Dec 2026).

    python -m app.whatsapp_flow publish      # creates and publishes the Flow, prints its id
    python -m app.whatsapp_flow show         # prints the Flow JSON

Needs the real WhatsApp connection in the settings: WHATSAPP_ACCESS_TOKEN and WHATSAPP_BUSINESS_ACCOUNT_ID (the
WhatsApp Business Account id from WhatsApp Manager). Put the printed id in WHATSAPP_BOOKING_FLOW_ID and restart.
The same JSON can also be pasted by hand in WhatsApp Manager > Flows > Create flow > Flow JSON.
"""
from __future__ import annotations

import json
import os
import sys

FLOW_FILE = os.path.join(os.path.dirname(__file__), "booking_form.flow.json")


def flow_json() -> str:
    with open(FLOW_FILE, encoding="utf-8") as f:
        return json.dumps(json.load(f))


def publish() -> str:  # pragma: no cover - needs the resort's Meta account
    import httpx
    from app.config import settings
    if not (settings.whatsapp_access_token and settings.whatsapp_business_account_id):
        raise SystemExit("Set WHATSAPP_ACCESS_TOKEN and WHATSAPP_BUSINESS_ACCOUNT_ID first")
    r = httpx.post(f"https://graph.facebook.com/{settings.whatsapp_api_version}/"
                   f"{settings.whatsapp_business_account_id}/flows",
                   headers={"Authorization": f"Bearer {settings.whatsapp_access_token}"},
                   data={"name": "Booking form", "categories": json.dumps(["APPOINTMENT_BOOKING"]),
                         "flow_json": flow_json(), "publish": "true"}, timeout=30)
    if r.status_code >= 400:
        raise SystemExit(f"WhatsApp refused the form: {r.text}")
    body = r.json()
    if body.get("validation_errors"):
        raise SystemExit(f"WhatsApp found problems in the form: {body['validation_errors']}")
    return body["id"]


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    if cmd == "publish":
        fid = publish()
        print(f"Published. Put this in the settings file and restart:\nWHATSAPP_BOOKING_FLOW_ID={fid}")
    else:
        print(json.dumps(json.loads(flow_json()), indent=2))
