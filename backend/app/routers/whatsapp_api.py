"""WhatsApp endpoints (A12, B8.11): the Meta webhook, the staff inbox, approved chatbot content and message
templates, and the WhatsApp SIMULATOR used until the resort's Meta Business account is connected (item 11)."""
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_admin, require_employee, require_permission
from app.config import settings
from app.db import SessionLocal, get_db
from app.services import messaging, whatsapp
from app.services.otp import normalise_mobile

public = APIRouter(prefix="/api", tags=["whatsapp"])
staff = APIRouter(prefix="/api/staff/whatsapp", tags=["staff: whatsapp"], dependencies=[Depends(require_employee)])
admin = APIRouter(prefix="/api/admin", tags=["admin: chatbot and templates"], dependencies=[Depends(require_admin)])
sim = APIRouter(prefix="/api/sim-whatsapp", tags=["whatsapp simulator (test only)"])


def process(raw: bytes, sig: str | None) -> list[int]:
    """Verify, store and answer; then send the replies straight away (the outbox job retries any failure)."""
    try:
        whatsapp.verify(raw, sig)
    except HTTPException:
        from app.services.health import record_security_event
        record_security_event("WEBHOOK_SIGNATURE_REJECTED", "whatsapp", {"bytes": len(raw)})
        raise
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(400, "Body is not JSON") from exc
    with SessionLocal() as db:
        try:
            touched = whatsapp.handle_webhook(db, get_resort(db), payload)
            db.commit()
        except Exception:
            db.rollback()
            raise
    if touched:
        with SessionLocal() as db:
            messaging.dispatch(db, channel="WHATSAPP")
            db.commit()
    return touched


@public.get("/webhooks/whatsapp", response_class=PlainTextResponse)
def webhook_verify(mode: str = Query(alias="hub.mode"), token: str = Query(alias="hub.verify_token"),
                   challenge: str = Query(alias="hub.challenge")):
    """Meta's subscription check: echo the challenge when the verify token matches."""
    if mode != "subscribe" or token != settings.whatsapp_verify_token:
        raise HTTPException(403, "Verification failed")
    return challenge


@public.post("/webhooks/whatsapp")
async def webhook(request: Request, x_hub_signature_256: str | None = Header(default=None)):
    raw = await request.body()
    process(raw, x_hub_signature_256)
    return {"status": "ok"}


# ---------------------------------------------------------------- staff inbox

class NameIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)


class AssignIn(BaseModel):
    user_id: int
    reason: str | None = Field(default=None, max_length=200)


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


manage = require_permission("enquiry.manage")


@staff.get("")
def inbox(state: str | None = Query(default=None, pattern="^(BOT|HANDOVER_PENDING|WITH_STAFF|CLOSED)$"),
          db: Session = Depends(get_db), _: CurrentUser = Depends(manage)):
    return whatsapp.list_conversations(db, get_resort(db), state)


@staff.get("/summary")
def summary(db: Session = Depends(get_db)):
    r = db.execute(text("SELECT count(*) FILTER (WHERE state = 'HANDOVER_PENDING') AS waiting, "
                        "count(*) FILTER (WHERE state = 'WITH_STAFF') AS with_staff FROM resort_app.whatsapp_conversations "
                        "WHERE resort_id = :r"), {"r": get_resort(db).id}).first()
    return dict(r._mapping)


@staff.get("/staff-members")
def staff_members(db: Session = Depends(get_db), _: CurrentUser = Depends(manage)):
    return [dict(r._mapping) for r in db.execute(text(
        "SELECT DISTINCT u.id, u.display_name FROM resort_app.users u JOIN resort_app.user_roles ur ON ur.user_id = u.id "
        "JOIN resort_app.role_permissions rp ON rp.role_id = ur.role_id JOIN resort_app.permissions p "
        "ON p.id = rp.permission_id WHERE u.is_active AND p.permission_code = 'enquiry.manage' ORDER BY u.display_name"))]


@staff.get("/{cid}")
def detail(cid: int, db: Session = Depends(get_db), _: CurrentUser = Depends(manage)):
    return whatsapp.conversation(db, get_resort(db), cid)


@staff.post("/{cid}/take")
def take(cid: int, db: Session = Depends(get_db), user: CurrentUser = Depends(manage)):
    return whatsapp.assign(db, get_resort(db), cid, user.user_id, user.user_id, None)


@staff.post("/{cid}/assign")
def assign(cid: int, body: AssignIn, db: Session = Depends(get_db), user: CurrentUser = Depends(manage)):
    return whatsapp.assign(db, get_resort(db), cid, body.user_id, user.user_id, body.reason)


@staff.post("/{cid}/reply")
def reply(cid: int, body: ReplyIn, db: Session = Depends(get_db), user: CurrentUser = Depends(manage)):
    whatsapp.staff_reply(db, get_resort(db), cid, body.text, user.user_id)
    db.commit()
    messaging.dispatch(db, channel="WHATSAPP")
    db.commit()
    return whatsapp.conversation(db, get_resort(db), cid)


@staff.post("/{cid}/name")
def guest_name(cid: int, body: NameIn, db: Session = Depends(get_db), user: CurrentUser = Depends(manage)):
    """14 Dec 2026: correct the guest's name before booking (the WhatsApp profile name is often a nickname)."""
    return whatsapp.set_guest_name(db, get_resort(db), cid, body.full_name, user.user_id)


@staff.post("/{cid}/return-to-bot")
def return_to_bot(cid: int, db: Session = Depends(get_db), user: CurrentUser = Depends(manage)):
    return whatsapp.set_state(db, get_resort(db), cid, "BOT", user.user_id)


@staff.post("/{cid}/close")
def close(cid: int, db: Session = Depends(get_db), user: CurrentUser = Depends(manage)):
    return whatsapp.set_state(db, get_resort(db), cid, "CLOSED", user.user_id)


# ---------------------------------------------------------------- approved content and templates (A12.3, B6.12.10)

config = require_permission("config.manage")


@admin.get("/chatbot/articles")
def list_articles(db: Session = Depends(get_db)):
    return whatsapp.articles(db, get_resort(db))


@admin.post("/chatbot/articles", status_code=201)
def add_article(body: whatsapp.ArticleIn, db: Session = Depends(get_db), user: CurrentUser = Depends(config)):
    return whatsapp.save_article(db, get_resort(db), body, user.user_id)


@admin.put("/chatbot/articles/{aid}")
def edit_article(aid: int, body: whatsapp.ArticleIn, db: Session = Depends(get_db), user: CurrentUser = Depends(config)):
    return whatsapp.save_article(db, get_resort(db), body, user.user_id, aid)


@admin.get("/notification-templates")
def list_templates(db: Session = Depends(get_db)):
    return whatsapp.templates(db, get_resort(db))


@admin.put("/notification-templates/{tid}")
def edit_template(tid: int, body: whatsapp.TemplateIn, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(config)):
    return whatsapp.save_template(db, get_resort(db), tid, body, user.user_id)


# ---------------------------------------------------------------- simulator (test environments only)

class SimIn(BaseModel):
    mobile: str = Field(min_length=8, max_length=20)
    name: str = Field(default="WhatsApp guest", max_length=80)
    text: str = Field(min_length=1, max_length=2000)


class SimPhone(BaseModel):
    mobile: str = Field(min_length=8, max_length=20)


def _sim_on():
    if not whatsapp.simulator_enabled():
        raise HTTPException(404, "The WhatsApp simulator is off (a real WhatsApp provider is configured)")


@sim.post("/send")
def sim_send(body: SimIn):
    """The simulated phone sends a message: a signed Meta-format webhook goes through the real webhook code."""
    _sim_on()
    mobile = normalise_mobile(body.mobile)
    raw = whatsapp.sim_payload(mobile, body.name, body.text)
    process(raw, whatsapp.signature(raw))
    return sim_open(SimPhone(mobile=mobile))


class SimForm(BaseModel):
    mobile: str = Field(min_length=8, max_length=20)
    name: str = Field(default="WhatsApp guest", max_length=80)
    check_in: str = Field(default="", max_length=20)
    check_out: str = Field(default="", max_length=20)
    adults: str = Field(default="", max_length=5)
    children: str = Field(default="", max_length=5)
    child_ages: str = Field(default="", max_length=80)


@sim.post("/form")
def sim_form(body: SimForm):
    """12 Dec 2026: the simulated phone sends the filled-in booking form (as WhatsApp sends a Flow reply)."""
    _sim_on()
    mobile = normalise_mobile(body.mobile)
    raw = whatsapp.sim_form_payload(mobile, body.name, body.model_dump(exclude={"mobile", "name"}))
    process(raw, whatsapp.signature(raw))
    return sim_open(SimPhone(mobile=mobile))


class SimImage(BaseModel):
    mobile: str = Field(min_length=8, max_length=20)
    name: str = Field(default="WhatsApp guest", max_length=80)
    data: str = Field(min_length=4, max_length=14_000_000)        # base64 picture
    mime_type: str = Field(default="image/png", max_length=40)
    caption: str | None = Field(default=None, max_length=500)


@sim.post("/image")
def sim_image(body: SimImage):
    """12 Dec 2026: the simulated phone sends a picture (the UPI payment screenshot)."""
    _sim_on()
    mobile = normalise_mobile(body.mobile)
    raw = whatsapp.sim_image_payload(mobile, body.name, body.data, body.mime_type, body.caption)
    process(raw, whatsapp.signature(raw))
    return sim_open(SimPhone(mobile=mobile))


class SimButton(BaseModel):
    mobile: str = Field(min_length=8, max_length=20)
    name: str = Field(default="WhatsApp guest", max_length=80)
    id: str = Field(min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=20)


@sim.post("/button")
def sim_button(body: SimButton):
    """12 Dec 2026: a reply button tapped on the simulated phone (Yes / No on the payment check)."""
    _sim_on()
    mobile = normalise_mobile(body.mobile)
    raw = whatsapp.sim_button_payload(mobile, body.name, body.id, body.title)
    process(raw, whatsapp.signature(raw))
    return sim_open(SimPhone(mobile=mobile))


@sim.get("/proof/{proof_id}")
def sim_proof(proof_id: int, t: str = Query(default="")):
    """The payment screenshot, as the simulated phones show it (guest and resort), opened with the thread's token."""
    _sim_on()
    import hmac as _hmac
    from fastapi import Response
    from sqlalchemy import text as sql_text
    if not _hmac.compare_digest(t, whatsapp.proof_token(proof_id)):
        raise HTTPException(404, "No picture")
    with SessionLocal() as db:
        row = db.execute(sql_text("SELECT content, mime_type FROM resort_app.payment_proofs WHERE id = :i"),
                         {"i": proof_id}).first()
    if row is None:
        raise HTTPException(404, "No picture")
    return Response(bytes(row.content), media_type=row.mime_type, headers={"Cache-Control": "no-store"})


@sim.post("/open")
def sim_open(body: SimPhone):
    """The simulated phone opens the chat: messages sent to it are reported delivered and read."""
    _sim_on()
    mobile = normalise_mobile(body.mobile)
    with SessionLocal() as db:
        thread = whatsapp.sim_thread(db, get_resort(db), mobile)
    unread = [m["provider_message_id"] for m in thread if m["direction"] == "OUTBOUND"
              and m["delivery_status"] in ("SENT", "DELIVERED") and m["provider_message_id"]]
    if unread:
        for status in ("delivered", "read"):
            raw = whatsapp.sim_status_payload(unread, status)
            process(raw, whatsapp.signature(raw))
        with SessionLocal() as db:
            thread = whatsapp.sim_thread(db, get_resort(db), mobile)
    return {"mobile": mobile, "messages": thread}


@sim.get("/media/{message_id}")
def sim_media(message_id: int, t: str | None = Query(default=None)):
    """9 Dec 2026: the QR picture of a payment message, as the simulated phone shows it. 12 Dec 2026: the PDF of a
    document message (rules and regulations, bill), opened with the token the thread gives (guests' details)."""
    _sim_on()
    import hmac as _hmac
    from fastapi import Response
    from sqlalchemy import text as sql_text
    from app.services import pdfs
    from app.services.upi_qr import qr_png
    with SessionLocal() as db:
        row = db.execute(sql_text("SELECT n.payload->>'upi_link' AS upi, n.payload->'document' AS doc FROM "
                                  "resort_app.whatsapp_messages m JOIN resort_app.notifications n "
                                  "ON n.id = m.notification_id WHERE m.id = :i"), {"i": message_id}).first()
        if row and row.doc:
            if not t or not _hmac.compare_digest(t, whatsapp.media_token(message_id)):
                raise HTTPException(404, "No document")
            pdf, filename = pdfs.build(db, row.doc)
            return Response(pdf, media_type="application/pdf", headers={
                "Cache-Control": "no-store", "Content-Disposition": f'inline; filename="{filename}"'})
    if not row or not row.upi:
        raise HTTPException(404, "No picture")
    return Response(qr_png(row.upi), media_type="image/png", headers={"Cache-Control": "no-store"})
