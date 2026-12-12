"""Change request of 12 Dec 2026 (second): the guest pays the villa's UPI ID by the QR code and sends the payment
screenshot on WhatsApp. The picture is kept with the payment, and the UPI reference (the 12-digit UTR / RRN that
GPay, PhonePe, Paytm and BHIM show) and the amount are read from it with Tesseract OCR, when Tesseract is installed
(the API image installs it). Reading is a help for the person who checks the bank account, never the proof itself:
the booking is confirmed only when the resort answers Yes to the payment check."""
from __future__ import annotations

import io
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

log = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}

# Words UPI apps print next to the reference: "UPI transaction ID", "UPI Ref No", "UTR", "RRN", "Ref ID".
_NEAR = re.compile(r"(utr|rrn|upi\s*(transaction|txn|ref)\w*|ref(erence)?\s*(no|id|number)?)\W{0,6}((?:\d[\s-]?){12})(?!\d)",
                   re.I)
_ANY = re.compile(r"(?<!\d)((?:\d[\s-]?){11}\d)(?!\d)")
_AMOUNT = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d{1,2})?)", re.I)
# OCR often drops the ₹ sign: a line that is only an amount ("1,000" or "2500.00") is the paid amount.
_AMOUNT_LINE = re.compile(r"^\W{0,2}(\d{1,3}(?:,\d{2,3})+|\d{1,6})(\.\d{1,2})?\s*$", re.M)


@dataclass
class Reading:
    reference: str | None
    amount: Decimal | None
    text: str


def tesseract() -> str | None:
    found = os.environ.get("TESSERACT_CMD") or shutil.which("tesseract")
    if not found and os.name == "nt" and os.path.exists(r"C:\Program Files\Tesseract-OCR\tesseract.exe"):
        found = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    return found


def ocr(content: bytes) -> str:
    """The text in the picture, or "" when Tesseract is not installed or cannot read it."""
    cmd = tesseract()
    if not cmd:
        return ""
    try:
        from PIL import Image, ImageOps
        img = Image.open(io.BytesIO(content))
        img = ImageOps.exif_transpose(img).convert("L")
        if img.width < 1000:              # phone screenshots are fine; small pictures read better enlarged
            img = img.resize((img.width * 2, img.height * 2))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        r = subprocess.run([cmd, "stdin", "stdout", "--psm", "6"], input=buf.getvalue(), capture_output=True,
                           timeout=40, check=False)
        return r.stdout.decode("utf-8", "replace")
    except Exception as e:   # noqa: BLE001 - a picture that cannot be read is simply left to the person checking
        log.warning("OCR of a payment screenshot failed: %s", e)
        return ""


def read_text(text: str) -> Reading:
    m = _NEAR.search(text)
    ref = re.sub(r"\D", "", m.group(5)) if m else None
    if not ref:
        m2 = _ANY.search(text)
        ref = re.sub(r"\D", "", m2.group(1)) if m2 else None
    amount = None
    for a in _AMOUNT.findall(text) + ["".join(g) for g in _AMOUNT_LINE.findall(text)]:
        try:
            v = Decimal(a.replace(",", ""))
        except InvalidOperation:
            continue
        if v > 0:
            amount = v
            break
    return Reading(ref, amount, text)


def read(content: bytes) -> Reading:
    return read_text(ocr(content))


def check_image(content: bytes, mime: str) -> str:
    """The picture's type, or ValueError if it is not a picture this app keeps."""
    mime = (mime or "").split(";")[0].strip().lower()
    if mime not in IMAGE_TYPES:
        raise ValueError("Please send the payment screenshot as a picture (JPG or PNG)")
    if not content or len(content) > MAX_BYTES:
        raise ValueError("The picture must be smaller than 10 MB")
    return mime
