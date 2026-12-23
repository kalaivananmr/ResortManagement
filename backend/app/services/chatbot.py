"""WhatsApp chatbot (A12.1-A12.3) with the decisions of 28 Nov 2026: English only (D-35); it may not cancel (D-30);
guests book on the web only, so it sends a pre-filled booking link and staff complete bookings when asked (D-41).

It is rule-based on purpose. It says only:
- availability and prices from the central engines (inventory and pricing - A16-18), never from its own text;
- the administrator's approved answers (chatbot_knowledge_articles), matched by keywords;
- the administrator's fixed messages (notification_templates with event codes BOT_*).
It never promises discounts, refunds or exceptions: those requests, cancellation requests, anything it cannot
answer (after `chatbot_unanswered_limit` tries) and any engine failure are handed over to staff (A12.2).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Resort
from app.services import inventory
from app.services.config_service import effective_config, resort_today
from app.services.pricing import StayRequest, active_rooms, build_quote

BOT_TEXTS = {   # defaults; the administrator edits them as templates (channel WHATSAPP) without a release
    "BOT_WELCOME": "Welcome to {resort}! I am the resort's WhatsApp assistant. I can check availability and prices, "
                   "and answer questions about check-in times, food, facilities, directions and our policies. Send your "
                   "dates and number of guests, for example \"22 to 24 March, 2 adults and 1 child aged 8\". "
                   "Reply STAFF at any time to talk to our team.",
    "BOT_HELP": "Sorry, I did not understand that. I can check availability and prices (send your dates and number of "
                "guests) and answer questions about check-in times, food, facilities, directions and our policies. "
                "Reply STAFF to talk to our team.",
    "BOT_ASK_DETAILS": "To check availability and prices, please tell me {missing}.",
    "BOT_ASK_CHILD_AGES": "Please tell me the age of each child (prices depend on age), for example "
                          "\"children aged 8 and 4\".",
    "BOT_HANDOVER_IN_HOURS": "I have passed your message to our team. A member of staff will reply here shortly.",
    "BOT_HANDOVER_OUT_OF_HOURS": "I have passed your message to our team. Our staff are available {staff_hours}; "
                                 "they will reply here as soon as they are back.",
    "BOT_NO_CANCEL": "I cannot cancel or change bookings on WhatsApp.",
    "BOT_EXCEPTION": "Discounts, refunds and other exceptions are decided by our team, so I cannot promise anything here.",
    "BOT_OPT_IN_CONFIRMED": "Thank you. You will now receive booking updates from {resort} on WhatsApp. "
                            "Reply STOP at any time to stop them.",
    "BOT_OPT_OUT_CONFIRMED": "You will no longer receive booking updates on WhatsApp. Reply YES if you change your mind.",
    "BOT_NON_TEXT": "Sorry, I can read text messages only.",
    "BOT_BOOKING_FORM": "Please tap \"Booking form\" below: pick your check-in and check-out dates on the calendar, and "
                        "enter the number of adults, the number of children and their ages. I will reply with the "
                        "availability and the price.",
}

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], start=1)}
MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
ORD = r"(?:st|nd|rd|th)?"
NUMBER_WORDS = {w: str(i) for i, w in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
                                                 "nine", "ten", "eleven", "twelve"])}

HUMAN = re.compile(r"\b(staff|human|agent|real person|someone|manager|call me|call back|speak to|talk to|operator)\b")
CANCEL = re.compile(r"\b(cancel (my|the|our|this|a)\b|want to cancel|please cancel|cancel booking|change my (booking|dates)"
                    r"|reschedule|postpone)")
EXCEPTION = re.compile(r"\b(discount|cheaper|lower (the )?(price|rate)|reduce (the )?(price|rate)|best price|special price"
                       r"|negotiat|waive|exception|give me a refund|want a refund|refund my|free (stay|night|room)"
                       r"|complimentary stay|offer price)")
CONFIRM = re.compile(r"^\s*(yes|yes please|yes book|yes,? (reserve|book|confirm)( it)?|ok(ay)?|ok(ay)?,? book( it)?|book|book it|"
                     r"confirm|confirmed|reserve|reserve it|go ahead|proceed)\s*[.!]*\s*$")
OPT_IN = re.compile(r"^\s*(yes|start|subscribe)\s*[.!]*\s*$")
OPT_OUT = re.compile(r"^\s*(stop|unsubscribe)\s*[.!]*\s*$")
# 12 Dec 2026: the guest paid by the UPI QR code and sends the UPI reference (the 12-digit UTR / RRN shown in GPay,
# PhonePe, Paytm and BHIM), with or without a word such as "UTR", "ref" or "paid".
UPI_REF = re.compile(r"(?<![\d+])(\d{12})(?!\d)")
UPI_WORDS = re.compile(r"\b(utr|rrn|upi|ref|reference|transaction|txn|paid|payment|gpay|phonepe|paytm|bhim)\b")
INDIAN_MOBILE = re.compile(r"^91[6-9]\d{9}$")


def upi_reference(t: str) -> str | None:
    """The UPI reference in a message, or None. A bare 12-digit number that looks like an Indian mobile number with
    91 in front counts only next to a payment word."""
    m = UPI_REF.search(t.replace(" ", "") if len(t) <= 20 else t)
    if not m:
        return None
    ref = m.group(1)
    if INDIAN_MOBILE.match(ref) and not UPI_WORDS.search(t):
        return None
    return ref
GREETING = re.compile(r"^\s*(hi+|hello|hey|hai|vanakkam|namaste|good (morning|afternoon|evening)|menu|help|start over)\b")
STAY_WORDS = re.compile(r"\b(avail|book|vacan|room|stay|price|rate|tariff|cost|quote|night)")


# ---------------------------------------------------------------- understanding a message

@dataclass
class Parsed:
    dates: list[date] = field(default_factory=list)
    nights: int | None = None
    adults: int | None = None
    total: int | None = None
    children: int | None = None
    child_ages: list[int] = field(default_factory=list)
    whole: bool = False
    room_numbers: list[int] = field(default_factory=list)
    room_count: int | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def has_stay(self) -> bool:
        return bool(self.dates or self.nights or self.adults is not None or self.total is not None
                    or self.children is not None or self.child_ages or self.whole or self.room_numbers or self.room_count)


def _mk(y: int | None, m: int, d: int, today: date) -> date | None:
    try:
        if y is not None:
            return date(y + 2000 if y < 100 else y, m, d)
        x = date(today.year, m, d)
        return x if x >= today else date(today.year + 1, m, d)
    except ValueError:
        return None


def parse(raw: str, today: date) -> Parsed:
    t = " " + raw.lower().replace(",", " , ") + " "
    for w, n in NUMBER_WORDS.items():
        t = re.sub(rf"\b{w}\b", n, t)
    p = Parsed()
    found: list[tuple[int, date]] = []

    def take(pattern: str, build):
        nonlocal t
        for m in list(re.finditer(pattern, t)):
            for d in build(m):
                if d is None:
                    p.errors.append(f"\"{m.group(0).strip()}\" is not a valid date")
                else:
                    found.append((m.start(), d))
            t = t[:m.start()] + " " * (m.end() - m.start()) + t[m.end():]

    yr = lambda s: int(s) if s else None  # noqa: E731
    take(r"\b(20\d\d)-(\d{1,2})-(\d{1,2})\b", lambda m: [_mk(int(m[1]), int(m[2]), int(m[3]), today)])
    take(rf"\b(\d{{1,2}}){ORD}\s*(?:-|–|to|till|until|and)\s*(\d{{1,2}}){ORD}\s+(?:of\s+)?{MON}(?:\s+(20\d\d))?",
         lambda m: [_mk(yr(m[4]), MONTHS[m[3]], int(m[1]), today), _mk(yr(m[4]), MONTHS[m[3]], int(m[2]), today)])
    take(rf"\b(\d{{1,2}}){ORD}\s+(?:of\s+)?{MON}(?:\s+(20\d\d))?",
         lambda m: [_mk(yr(m[3]), MONTHS[m[2]], int(m[1]), today)])
    take(rf"\b{MON}\s+(\d{{1,2}}){ORD}(?:\s+(20\d\d))?\b", lambda m: [_mk(yr(m[3]), MONTHS[m[1]], int(m[2]), today)])
    take(r"\b(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b",
         lambda m: [_mk(yr(m[3]), int(m[2]), int(m[1]), today)])
    take(r"\bday after tomorrow\b", lambda m: [today + timedelta(days=2)])
    take(r"\btomorrow\b", lambda m: [today + timedelta(days=1)])
    take(r"\btonight\b|\btoday\b", lambda m: [today])
    # keep the dates in the order written; when a range wraps the year (30 Dec to 2 Jan) move the end on a year
    p.dates = [d for _, d in sorted(found, key=lambda x: x[0])]
    if len(p.dates) >= 2 and p.dates[1] < p.dates[0]:
        p.dates[1] = _mk(p.dates[0].year + 1, p.dates[1].month, p.dates[1].day, today) or p.dates[1]

    def num(pattern: str) -> int | None:
        m = re.search(pattern, t)
        return int(m.group(1)) if m else None

    p.nights = num(r"\b(\d{1,2})\s*nights?\b")
    p.adults = num(r"\b(\d{1,2})\s*(?:adults?|grown[- ]?ups?)\b")
    p.total = num(r"\b(\d{1,2})\s*(?:persons?|people|pax|guests?|members?|of us)\b")
    p.children = num(r"\b(\d{1,2})\s*(?:kids?|child|children|childrens)\b")
    m = re.search(r"\b(?:aged?|ages?|age of)\s*((?:\d{1,2}\s*(?:years?|yrs?)?\s*(?:,|and|&)?\s*)+)", t)
    if m:
        p.child_ages = [int(x) for x in re.findall(r"\d{1,2}", m.group(1))]
    else:
        p.child_ages = [int(x) for x in re.findall(r"\b(\d{1,2})\s*(?:years?|yrs?)(?:\s*old)?\b", t)]
    if p.child_ages and p.children is None:
        p.children = len(p.child_ages)
    p.whole = bool(re.search(r"\b(whole|entire|full|complete)\s+(resort|property|place|villa)\b|\ball (3 |the )?rooms\b", t))
    p.room_numbers = [int(x) for x in re.findall(r"\broom\s*(?:no\.?\s*|number\s*)?([1-9])\b", t)]
    p.room_count = num(r"\b([1-9])\s*rooms\b")
    return p


# ---------------------------------------------------------------- replies

def bot_text(db: Session, resort: Resort, code: str, **values) -> str:
    row = db.execute(text("SELECT body FROM resort_app.notification_templates WHERE resort_id = :r AND event_code = :e "
                          "AND channel = 'WHATSAPP' AND language_code = 'en' AND is_active"),
                     {"r": resort.id, "e": code}).scalar()
    body = row or BOT_TEXTS[code]
    values = {"resort": resort.name, **values}
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), m.group(0))), body)


def staff_hours_text(db: Session, resort: Resort) -> str:
    cfg = effective_config(db, resort.id)
    f = lambda t: t.strftime("%I:%M %p").lstrip("0")  # noqa: E731
    return f"{f(cfg.staff_hours_start)} to {f(cfg.staff_hours_end)}"


def in_staff_hours(db: Session, resort: Resort, when=None) -> bool:
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    cfg = effective_config(db, resort.id)
    local = (when or datetime.now(timezone.utc)).astimezone(ZoneInfo(resort.timezone)).time()
    return cfg.staff_hours_start <= local < cfg.staff_hours_end


def match_article(db: Session, resort: Resort, message: str) -> str | None:
    t = message.lower()
    best, best_hits = None, 0
    for topic, answer, keywords in db.execute(text(
            "SELECT topic, approved_answer, keywords FROM resort_app.chatbot_knowledge_articles WHERE resort_id = :r "
            "AND is_active AND language_code = 'en' ORDER BY sort_order, id"), {"r": resort.id}):
        words = [k.strip().lower() for k in (keywords or "").split(",") if k.strip()] + [topic.lower()]
        hits = sum(1 for k in words if re.search(rf"\b{re.escape(k)}", t))
        if hits > best_hits:
            best, best_hits = answer, hits
    return best


@dataclass
class Outcome:
    replies: list[str]
    handover: str | None = None         # reason code (A12.2)
    consent: bool | None = None         # opt-in (True) / opt-out (False) from this message
    context: dict | None = None
    enquiry: dict | None = None         # what to record on the enquiry
    form: bool = False                  # 12 Dec 2026: send the booking form (dates on a calendar, guests)
    reserve: dict | None = None         # 12 Dec 2026: the guest said YES to a quote: hold these dates
    upi_ref: str | None = None          # 12 Dec 2026: the guest sent the UPI reference after paying by the QR code
    documents: list[dict] | None = None  # 12 Dec 2026: PDFs sent after the replies (the house rules with a quote)
    guest_name: str | None = None       # 14 Dec 2026: the guest changed the name the booking is made in


# 14 Dec 2026: "NAME Ravi Kumar" or "my name is Ravi Kumar" changes the name the booking is made in
NAME_CMD = re.compile(r"^\s*(?:(?i:name)\s*[:\-]|NAME|Name|(?i:my\s+name\s+is)|(?i:booking\s+name(?:\s+is)?\s*[:\-]?))"
                      r"\s*([A-Za-z][A-Za-z .'\-]{1,79})\s*$")


def guest_name(message: str) -> str | None:
    m = NAME_CMD.match(message or "")
    if not m or (m.group(1).split()[0].lower() in ("of", "for", "the", "is")):
        return None
    name = " ".join(m.group(1).split()).strip(" .-'")
    if len(name) < 2:
        return None
    return name.title() if name.islower() or name.isupper() else name


def _fmt(d: date) -> str:
    return d.strftime("%a %d %b %Y")


def _guests(adults: int, ages: list[int]) -> str:
    s = f"{adults} adult{'s' if adults != 1 else ''}"
    if ages:
        s += f" and {len(ages)} child{'ren' if len(ages) > 1 else ''} (aged {', '.join(map(str, ages))})"
    return s


def respond(db: Session, resort: Resort, ctx: dict, message: str) -> Outcome:
    """Decide the reply to one inbound text message. `ctx` is what was understood earlier in the conversation."""
    t = message.strip().lower()
    ctx = dict(ctx or {})
    if OPT_OUT.match(t):
        return Outcome([bot_text(db, resort, "BOT_OPT_OUT_CONFIRMED")], consent=False, context=ctx)
    offer = ctx.get("offer")
    if offer and CONFIRM.match(t):
        # 12 Dec 2026: YES after a quote reserves the dates (and agrees to booking updates on WhatsApp)
        ctx.pop("offer", None)
        valid = effective_config(db, resort.id).quote_validity_minutes or 30
        quoted = datetime.fromisoformat(offer["quoted_at"])
        if datetime.now(timezone.utc) - quoted > timedelta(minutes=valid):
            s = {"check_in": offer["check_in"], "check_out": offer["check_out"], "adults": offer["adults"],
                 "children": len(offer.get("ages") or []), "child_ages": offer.get("ages") or [], "whole": True}
            out = _check(db, resort, ctx, s, list(offer.get("ages") or []))
            out.replies.insert(0, f"That price was given more than {valid} minutes ago, so I checked again.")
            return out
        return Outcome([], consent=True, context=ctx, reserve=offer)
    if OPT_IN.match(t):
        return Outcome([bot_text(db, resort, "BOT_OPT_IN_CONFIRMED")], consent=True, context=ctx)
    new_name = guest_name(message)
    if new_name:
        ctx["misses"] = 0
        more = " Reply YES to reserve the dates I quoted." if offer else ""
        return Outcome([f"Thank you. The booking will be made in the name {new_name}.{more}"], context=ctx,
                       guest_name=new_name)
    ref = upi_reference(t)
    if ref:
        ctx["misses"] = 0
        return Outcome([], context=ctx, upi_ref=ref)
    if HUMAN.search(t):
        return Outcome([], handover="HUMAN_REQUESTED", context=ctx)
    if CANCEL.search(t):                                   # D-30: the chatbot may not cancel
        return Outcome([bot_text(db, resort, "BOT_NO_CANCEL")], handover="CANCELLATION_REQUEST", context=ctx)
    if EXCEPTION.search(t):                                # A12.3: never promise discounts, refunds or exceptions
        return Outcome([bot_text(db, resort, "BOT_EXCEPTION")], handover="EXCEPTION_REQUEST", context=ctx)

    today = resort_today(db, resort.id)
    p = parse(message, today)
    if p.has_stay or (STAY_WORDS.search(t) and not match_article(db, resort, message)):
        ctx["misses"] = 0
        return _stay(db, resort, ctx, p, today)
    answer = match_article(db, resort, message)
    if answer:
        ctx["misses"] = 0
        return Outcome([answer], context=ctx)
    if GREETING.match(t):
        ctx["misses"] = 0
        return Outcome([bot_text(db, resort, "BOT_WELCOME")], context=ctx)
    ctx["misses"] = int(ctx.get("misses", 0)) + 1
    if ctx["misses"] >= effective_config(db, resort.id).chatbot_unanswered_limit:
        ctx["misses"] = 0
        return Outcome([], handover="UNANSWERED", context=ctx)
    return Outcome([bot_text(db, resort, "BOT_HELP")], context=ctx)


def _stay(db: Session, resort: Resort, ctx: dict, p: Parsed, today: date) -> Outcome:
    s = dict(ctx.get("stay") or {})
    if p.errors:
        return Outcome([f"Sorry, {p.errors[0]}. Please send the dates again, for example \"22 to 24 March\"."], context=ctx)
    nights_before = None
    if s.get("check_in") and s.get("check_out"):
        nights_before = (date.fromisoformat(s["check_out"]) - date.fromisoformat(s["check_in"])).days
    if len(p.dates) >= 2:
        s["check_in"], s["check_out"] = p.dates[0].isoformat(), p.dates[1].isoformat()
    elif len(p.dates) == 1:
        s["check_in"] = p.dates[0].isoformat()
        n = p.nights or nights_before
        s["check_out"] = (p.dates[0] + timedelta(days=n)).isoformat() if n else None
    elif p.nights and s.get("check_in"):
        s["check_out"] = (date.fromisoformat(s["check_in"]) + timedelta(days=p.nights)).isoformat()
    if p.children is not None:
        s["children"] = p.children
        s["child_ages"] = p.child_ages
    elif p.child_ages:
        s["child_ages"] = p.child_ages
    if p.adults is not None:
        s["adults"] = p.adults
    elif p.total is not None:
        s["adults"] = max(p.total - int(s.get("children") or 0), 0)
    if p.whole:
        s["whole"], s["rooms"], s["room_count"] = True, [], None
    elif p.room_numbers:
        s["whole"], s["rooms"], s["room_count"] = False, p.room_numbers, None
    elif p.room_count:
        s["whole"], s["rooms"], s["room_count"] = False, [], p.room_count
    ctx["stay"] = s

    missing = []
    if not s.get("check_in"):
        missing.append("your check-in date")
    if not s.get("check_out"):
        missing.append("your check-out date (or the number of nights)")
    if not s.get("adults"):
        missing.append("the number of adults")
    ages = list(s.get("child_ages") or [])
    if (missing or int(s.get("children") or 0) > len(ages)) and booking_form_available():
        # 12 Dec 2026: instead of asking question by question, the guest fills in the booking form
        return Outcome([bot_text(db, resort, "BOT_BOOKING_FORM")], context=ctx, form=True)
    if missing:
        return Outcome([bot_text(db, resort, "BOT_ASK_DETAILS", missing=" and ".join(missing))], context=ctx)
    if int(s.get("children") or 0) > len(ages):
        return Outcome([bot_text(db, resort, "BOT_ASK_CHILD_AGES")], context=ctx)
    return _check(db, resort, ctx, s, ages)


def _check(db: Session, resort: Resort, ctx: dict, s: dict, ages: list[int]) -> Outcome:
    ctx.pop("offer", None)          # only the latest available quote can be reserved with YES
    try:
        return _quote(db, resort, ctx, s, ages)
    except HTTPException as e:
        d = e.detail
        msg = "; ".join(d.get("errors") or [d.get("message", "")]) if isinstance(d, dict) else str(d)
        return Outcome([f"Sorry, I cannot offer that stay: {msg}. Please send other dates or guests, or reply STAFF."],
                       context=ctx, enquiry={**_enq(s, ages), "availability_result": msg[:200]})
    except Exception:  # A12.2: an engine failure goes to staff
        return Outcome([], handover="INTEGRATION_ERROR", context=ctx, enquiry=_enq(s, ages))


# ---------------------------------------------------------------- the booking form (12 Dec 2026)

MAX_CHILD_AGE = 17


def form_data(db: Session, resort: Resort) -> dict:
    """What the form opens with: the dates that can be picked. Check-in from today to the end of the booking
    window (Resort configuration > maximum days ahead), except the nights already taken; check-out up to the
    longest stay after that."""
    today = resort_today(db, resort.id)
    cfg = effective_config(db, resort.id)
    last_in = today + timedelta(days=int(cfg.max_advance_booking_days or 365))
    from app.services.inventory import unavailable_dates
    return {"min_date": today.isoformat(), "max_date": last_in.isoformat(),
            "max_check_out": (last_in + timedelta(days=int(cfg.max_nights or 30))).isoformat(),
            # 13 Dec 2026: dates already booked, held or blocked cannot be picked as check-in in the form
            "unavailable_dates": unavailable_dates(db, resort, today, last_in + timedelta(days=1))}


def _form_date(v: object, today: date) -> date | None:
    """A date from the form: "2026-12-24", or (older WhatsApp versions) milliseconds since 1970."""
    v = str(v or "").strip()
    if not v:
        return None
    try:
        if v.isdigit():
            from datetime import datetime, timezone
            from zoneinfo import ZoneInfo
            return datetime.fromtimestamp(int(v) / 1000, timezone.utc).astimezone(ZoneInfo("Asia/Kolkata")).date()
        return date.fromisoformat(v[:10])
    except (ValueError, OverflowError):
        return None


def _whole_number(v: object) -> int | None:
    v = str(v if v is not None else "").strip()
    if v == "":
        return 0
    return int(v) if re.fullmatch(r"\d{1,2}", v) else None


def form_summary(data: dict) -> str:
    """How the guest's form appears in the conversation (inbox and simulator)."""
    parts = [f"Check-in {data.get('check_in') or '-'}", f"check-out {data.get('check_out') or '-'}",
             f"adults {data.get('adults') or '-'}", f"children {data.get('children') or 0}"]
    if str(data.get("child_ages") or "").strip():
        parts.append(f"ages {data['child_ages']}")
    return "Booking form: " + ", ".join(parts)


def form_submitted(db: Session, resort: Resort, ctx: dict, data: dict) -> Outcome:
    """The guest sent the booking form. Check every box, then the availability and the price, as for a typed
    message; a mistake is explained and the form is sent again."""
    ctx = dict(ctx or {})
    ctx["misses"] = 0
    today = resort_today(db, resort.id)
    ci, co = _form_date(data.get("check_in"), today), _form_date(data.get("check_out"), today)
    adults, children = _whole_number(data.get("adults")), _whole_number(data.get("children"))
    ages_raw = str(data.get("child_ages") or "")
    ages = [int(a) for a in re.findall(r"\d{1,2}", ages_raw)]
    problems = []
    if ci is None:
        problems.append("pick the check-in date")
    elif ci < today:
        problems.append("the check-in date has passed")
    if co is None:
        problems.append("pick the check-out date")
    elif ci and co <= ci:
        problems.append("the check-out date must be after the check-in date")
    if not adults:
        problems.append("enter the number of adults (at least 1)")
    if children is None:
        problems.append("enter the number of children as a number (0 if none)")
    elif len(ages) != children:
        problems.append(f"enter the age of each child ({children} age{'s' if children != 1 else ''}, for example "
                        f"\"8, 4\")" if children else "leave the ages empty when no children are coming")
    elif any(a > MAX_CHILD_AGE for a in ages):
        problems.append(f"a child's age must be {MAX_CHILD_AGE} or less (count older children as adults)")
    s = dict(ctx.get("stay") or {})
    s.update({"check_in": ci.isoformat() if ci else None, "check_out": co.isoformat() if co and ci and co > ci else None,
              "adults": adults or None, "children": children or 0, "child_ages": ages, "whole": True})
    ctx["stay"] = s
    if problems:
        return Outcome([f"Please correct the booking form: {'; '.join(problems)}."], context=ctx, form=True)
    return _check(db, resort, ctx, s, ages)


def booking_form_available() -> bool:
    from app.services.messaging import booking_form_available as available
    return available()


def _enq(s: dict, ages: list[int], room_ids: list[int] | None = None) -> dict:
    return {"check_in": s.get("check_in"), "check_out": s.get("check_out"), "adults": s.get("adults"),
            "child_ages": ages, "whole_resort": bool(s.get("whole")), "room_ids": room_ids or []}


def _quote(db: Session, resort: Resort, ctx: dict, s: dict, ages: list[int]) -> Outcome:
    ci, co = date.fromisoformat(s["check_in"]), date.fromisoformat(s["check_out"])
    adults = int(s["adults"])
    guests = adults + len(ages)
    rooms = active_rooms(db, resort.id)
    if not effective_config(db, resort.id, ci).rooms_bookable_separately:
        s = {**s, "whole": True}     # CR-6: rooms are not let separately; quote the whole property
    if co <= ci:
        return Outcome(["The check-out date must be after the check-in date. Please send the dates again."], context=ctx)
    taken = {c["room_id"] for c in inventory.conflicts(db, resort.id, [r.id for r in rooms], ci, co)}
    free = [r for r in rooms if r.id not in taken]
    when = f"from {_fmt(ci)} to {_fmt(co)}"
    if s.get("whole"):
        if taken:
            return Outcome([f"Sorry, the whole {resort.property_type.lower()} is not free {when}. Send other dates, "
                            f"or reply STAFF."], context=ctx,
                           enquiry={**_enq(s, ages), "availability_result": "Not available for these dates"})
        chosen, whole = rooms, True
    elif s.get("rooms"):
        wanted = [r for r in rooms if any(r.room_code == f"R{n}" or r.room_name.endswith(f" {n}") for n in s["rooms"])]
        busy = [r for r in wanted if r.id in taken]
        if not wanted:
            return Outcome([f"We have {', '.join(r.room_name for r in rooms)}. Which would you like?"], context=ctx)
        if busy:
            others = ", ".join(r.room_name for r in free) or "none"
            return Outcome([f"Sorry, {', '.join(r.room_name for r in busy)} {'is' if len(busy) == 1 else 'are'} booked "
                            f"{when}. Rooms free on those dates: {others}."], context=ctx,
                           enquiry={**_enq(s, ages), "availability_result": "Not available for these dates"})
        chosen, whole = wanted, False
    else:   # the fewest free rooms that fit everyone (or the number of rooms asked for)
        chosen, cap = [], 0
        for r in sorted(free, key=lambda r: -r.max_guests):
            if cap >= guests and len(chosen) >= (s.get("room_count") or 1):
                break
            chosen.append(r)
            cap += r.max_guests
        if not chosen or cap < guests or len(chosen) < (s.get("room_count") or 1):
            return Outcome([f"Sorry, we do not have enough free rooms for {guests} guests {when}. Please try other "
                            f"dates, or reply STAFF."], context=ctx,
                           enquiry={**_enq(s, ages), "availability_result": "Not available for these dates"})
        chosen, whole = sorted(chosen, key=lambda r: (r.sort_order, r.id)), False
    q = build_quote(db, resort, StayRequest(check_in=ci, check_out=co, adults=adults, child_ages=ages,
                                            room_ids=[] if whole else [r.id for r in chosen], whole_resort=whole))
    names = f"The whole {resort.property_type.lower()}" if whole else " and ".join(r.room_name for r in chosen)
    cfg = effective_config(db, resort.id)
    params = {"check_in": ci.isoformat(), "check_out": co.isoformat(), "adults": adults}
    if ages:
        params["ages"] = ",".join(map(str, ages))
    params["rooms"] = "whole" if whole else ",".join(r.room_code for r in chosen)
    link = f"{settings.public_web_url}/book?{urlencode(params)}"
    from app.services.terms_service import fmt_inr
    held = cfg.payment_link_validity_minutes or cfg.hold_duration_minutes
    rounded = ', rounded to the nearest ₹10' if q['rounding_adjustment'] else ''
    if q["tax_total"]:
        price_text = (f"Price: {fmt_inr(q['total'])} in total, including GST ({fmt_inr(q['subtotal'])} + "
                      f"{fmt_inr(q['tax_total'])} tax{rounded}).")
    else:          # 14 Dec 2026: GST removed in the configuration
        price_text = f"Price: {fmt_inr(q['total'])} in total{f' ({rounded[2:]})' if rounded else ''}."
    reply = (f"{names} {'is' if whole or len(chosen) == 1 else 'are'} available {when} ({q['nights']} "
             f"night{'s' if q['nights'] != 1 else ''}) for {_guests(adults, ages)}.\n"
             f"{price_text}\n"
             f"Reply YES to reserve these dates now: I will hold them for you for {held} minutes and send the "
             f"payment details. By reserving you accept our booking terms and house rules (the PDF below).\n"
             f"The booking will be in {'the name ' + ctx['guest_name'] if ctx.get('guest_name') else 'your WhatsApp profile name'}; "
             f"to use another name, send NAME and the full name (for example: NAME Ravi Kumar).\n"
             f"Or book on our website:\n{link}\n"
             f"Reply STAFF if you would like our team to help.")
    ctx["offer"] = {"check_in": ci.isoformat(), "check_out": co.isoformat(), "adults": adults, "ages": ages,
                    "whole": whole, "room_ids": [] if whole else [r.id for r in chosen], "total": str(q["total"]),
                    "quoted_at": datetime.now(timezone.utc).isoformat()}
    result = f"Available: {', '.join(r['name'] for r in q['rooms'])}, {q['nights']} night(s)"
    return Outcome([reply], context=ctx, documents=[{"kind": "house_rules", "resort_id": resort.id}],
                   enquiry={**_enq(s, ages, [r.id for r in chosen] if not whole else []), "whole_resort": whole,
                            "availability_result": result, "quoted_total": q["total"]})
