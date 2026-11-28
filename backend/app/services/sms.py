"""SMS sending (A5.5 OTP; later A12.4 notifications).

No SMS provider has been chosen yet. Until one is configured the DUMMY provider is used: it
"sends" the message by writing it to the API log and recording it in the notification outbox
(`notifications`, channel SMS) with status SENT and a dummy message id. Nothing leaves the
server. Choosing a real provider means adding a class here and setting SMS_PROVIDER.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from fastapi import HTTPException

from app.config import settings

log = logging.getLogger("sms")


@dataclass
class SmsResult:
    provider: str
    message_id: str
    delivered: bool  # False for the dummy provider: the message never reaches a phone


class DummySmsProvider:
    name = "dummy"

    def send(self, to: str, text: str) -> SmsResult:
        msg_id = f"dummy-{uuid.uuid4().hex[:12]}"
        # Test environments only: the full text (including any code) goes to the API log.
        log.warning("DUMMY SMS %s to %s: %s", msg_id, to, text)
        return SmsResult(provider=self.name, message_id=msg_id, delivered=False)


PROVIDERS = {"dummy": DummySmsProvider}


def provider():
    cls = PROVIDERS.get(settings.sms_provider)
    if cls is None:
        raise HTTPException(503, f"SMS provider '{settings.sms_provider}' is not configured")
    return cls()


def mask(mobile: str) -> str:
    return mobile[:3] + "•" * max(0, len(mobile) - 7) + mobile[-4:]
