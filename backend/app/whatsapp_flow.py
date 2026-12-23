"""Publish the WhatsApp booking form (12 Dec 2026).

    python -m app.whatsapp_flow publish      # creates and publishes the Flow, prints its id
    python -m app.whatsapp_flow show         # prints the Flow JSON
    python -m app.whatsapp_flow check        # checks WHATSAPP_BUSINESS_ACCOUNT_ID against the phone number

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


WRONG_ACCOUNT = """WHATSAPP_BUSINESS_ACCOUNT_ID is not the WhatsApp Business Account that sends your messages.
{why}
Copy the right id from Meta, then run publish again:
  * developers.facebook.com > your app > WhatsApp > API Setup: "WhatsApp Business Account ID" (under the
    phone number id), or
  * business.facebook.com > Settings > Accounts > WhatsApp accounts > your account: the id under its name.
It is not the phone number id, the app id or the business portfolio id.
Put it in the settings file as WHATSAPP_BUSINESS_ACCOUNT_ID=..., then reload the api so it reads the file
(development: docker compose --profile app up -d api; server: sudo lakshmi update or restart).
The system user of WHATSAPP_ACCESS_TOKEN also needs that WhatsApp account assigned with full control
(Business settings > Users > System users > Assign assets)."""


def check_account() -> None:  # pragma: no cover - needs the resort's Meta account
    """14 Dec 2026: say clearly when the account id is wrong (Meta only answers "not supported")."""
    import httpx
    from app.config import settings
    base = f"https://graph.facebook.com/{settings.whatsapp_api_version}"
    r = httpx.get(f"{base}/{settings.whatsapp_business_account_id}/phone_numbers", params={"fields": "id"},
                  headers={"Authorization": f"Bearer {settings.whatsapp_access_token}"}, timeout=30)
    err = r.json().get("error") or {} if r.status_code >= 400 else {}
    if err.get("code") == 190:          # the token, not the account: expired, revoked or mistyped
        raise SystemExit("WHATSAPP_ACCESS_TOKEN is not accepted by Meta: " + str(err.get("message")) + "\n"
                         "The token on the API Setup page lasts 24 hours. Make a permanent one: business.facebook.com > "
                         "Settings > Users > System users > your system user > Generate new token (your app, never "
                         "expires, permissions whatsapp_business_management and whatsapp_business_messaging). Put it "
                         "in the settings file as WHATSAPP_ACCESS_TOKEN=..., reload the api, then run this again.")
    if r.status_code >= 400:
        raise SystemExit(WRONG_ACCOUNT.format(why="Meta does not know it as a WhatsApp Business Account."))
    if settings.whatsapp_phone_number_id and settings.whatsapp_phone_number_id not in {
            x.get("id") for x in r.json().get("data", [])}:
        raise SystemExit(WRONG_ACCOUNT.format(
            why="That account does not own WHATSAPP_PHONE_NUMBER_ID (the number the chatbot sends from)."))


def publish() -> str:  # pragma: no cover - needs the resort's Meta account
    import httpx
    from app.config import settings
    if not (settings.whatsapp_access_token and settings.whatsapp_business_account_id):
        raise SystemExit("Set WHATSAPP_ACCESS_TOKEN and WHATSAPP_BUSINESS_ACCOUNT_ID first")
    check_account()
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
    if cmd == "check":
        check_account()
        print("WHATSAPP_BUSINESS_ACCOUNT_ID is right: it owns the chatbot's phone number. You can publish.")
    elif cmd == "publish":
        fid = publish()
        print(f"Published. Put this in the settings file and restart:\nWHATSAPP_BOOKING_FLOW_ID={fid}")
    else:
        print(json.dumps(json.loads(flow_json()), indent=2))
