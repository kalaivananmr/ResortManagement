// Phone / WhatsApp booking by an employee (A5.5, A11, A16-16, A16-18): same availability
// and pricing engine as the website. The terms are read to the guest (STAFF_VERBAL).
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api, send } from '../api'
import { QuoteView, StayForm, defaultStay, useRooms, type Quote, type Stay } from '../booking'
import { Page, inr, useScrollIntoView } from '../ui'
import { shareOnWhatsApp, sharedText, type Shared } from './UpiQr'

type Held = { reference: string; status: string; price: { total: number }; allocation: { hold_expires_at: string }; payment_detail: { links: { url: string; amount: number; expires_at: string }[] } }

export default function NewBooking() {
  const rooms = useRooms()
  // CR-5: the availability calendar opens this page with ?check_in=YYYY-MM-DD (and &room=<id> for one room).
  const [stay, setStay] = useState<Stay>(() => {
    const q = new URLSearchParams(window.location.search)
    const ci = q.get('check_in')
    const s = defaultStay()
    if (!ci || !/^\d{4}-\d{2}-\d{2}$/.test(ci)) return s
    const co = new Date(ci + 'T00:00:00')
    co.setDate(co.getDate() + 1)
    return { ...s, check_in: ci, check_out: co.toLocaleDateString('en-CA'), room_ids: q.get('room') ? [Number(q.get('room'))] : [] }
  })
  const [quote, setQuote] = useState<Quote | null>(null)
  const [guest, setGuest] = useState({ full_name: '', mobile: '', email: '', channel: 'VOICE' })
  const [read, setRead] = useState(false)
  const [link, setLink] = useState({ payment_option: 'ADVANCE', send_whatsapp: true, send_email: false, whatsapp_opt_in: false })
  const [disc, setDisc] = useState({ manual_discount_percent: '', manual_discount_reason: '', promo_code: '' })
  const discBody = () => ({
    ...(disc.manual_discount_percent ? { manual_discount_percent: disc.manual_discount_percent, manual_discount_reason: disc.manual_discount_reason } : {}),
    ...(disc.promo_code.trim() ? { promo_code: disc.promo_code.trim() } : {}),
  })
  const enquiryId = new URLSearchParams(window.location.search).get('enquiry')
  useEffect(() => {
    if (!enquiryId) return
    api<{ full_name: string; mobile: string; channel: string; check_in: string; check_out: string; adults: number; child_ages: number[]; room_ids: number[]; whole_resort: boolean; package: 'CORPORATE' | null }>(`/api/staff/enquiries/${enquiryId}`).then((e) => {
      setGuest((g) => ({ ...g, full_name: e.full_name, mobile: e.mobile, channel: e.channel === 'WHATSAPP' ? 'WHATSAPP' : 'VOICE' }))
      if (e.check_in) setStay({ check_in: e.check_in, check_out: e.check_out, adults: e.adults ?? 2, child_ages: e.child_ages ?? [], room_ids: e.room_ids ?? [], whole_resort: e.whole_resort,
        package: e.package === 'CORPORATE' ? 'CORPORATE' : null })
    }).catch(() => null)
  }, [enquiryId])
  const [held, setHeld] = useState<Held | null>(null)
  const [shared, setShared] = useState<Shared | null>(null)
  const [err, setErr] = useState('')
  const errRef = useScrollIntoView<HTMLDivElement>(err)

  const run = async (fn: () => Promise<void>) => {
    setErr('')
    try {
      await fn()
    } catch (e) {
      const ae = e as ApiError
      const d = ae.detail as { errors?: string[] }
      setErr(`${ae.status}: ${d?.errors?.length ? d.errors.join(' · ') : ae.message}`)
    }
  }
  return (
    <Page title="New phone, WhatsApp or walk-in booking" subtitle="Uses the same availability and price list as the website. The booking is confirmed only after a verified payment (Phase 3).">
      {err && <div ref={errRef} className="banner bad" data-testid="staff-booking-error">{err}</div>}
      {new URLSearchParams(window.location.search).get('check_in') && !held && (
        <div className="banner info" data-testid="from-calendar">Date picked on the availability calendar: check-in {stay.check_in}. Choose the nights and guests, then check the price.</div>
      )}
      {shared && <div className="banner ok" data-testid="wa-shared">{sharedText(shared)}</div>}
      {held && (
        <div className="banner ok" data-testid="staff-hold-ok">
          Held as <Link to={`/bookings/${held.reference}`}><strong data-testid="staff-hold-ref">{held.reference}</strong></Link> — total {inr(held.price.total)}, status {held.status}.
          {held.payment_detail.links[0] && <> Payment link for {inr(held.payment_detail.links[0].amount)} sent; the dates are held until {new Date(held.payment_detail.links[0].expires_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', timeStyle: 'short' })}. <a data-testid="staff-link-url" href={held.payment_detail.links[0].url} target="_blank" rel="noreferrer">Open link</a></>}
        </div>
      )}
      <div className="panel">
        <h2>{stay.package === 'CORPORATE' ? 'Corporate day outing' : 'Stay'}</h2>
        <StayForm staff value={stay} onChange={(s) => { setStay(s); setQuote(null) }} rooms={rooms} />
        <button data-testid="staff-quote" style={{ marginTop: 12 }} onClick={() => run(async () => setQuote(await send<Quote>('POST', '/api/staff/quotes', { ...stay, ...discBody() })))}>
          Check availability and price
        </button>
        <div className="row" style={{ marginTop: 10 }}>
          <label className="field"><span className="lbl">Manual discount % (optional, D-34)</span>
            <input data-testid="manual-pct" style={{ width: 120 }} value={disc.manual_discount_percent} onChange={(e) => { setDisc({ ...disc, manual_discount_percent: e.target.value }); setQuote(null) }} /></label>
          <label className="field" style={{ flex: 1 }}><span className="lbl">Reason</span>
            <input data-testid="manual-reason" value={disc.manual_discount_reason} onChange={(e) => { setDisc({ ...disc, manual_discount_reason: e.target.value }); setQuote(null) }} /></label>
          <label className="field"><span className="lbl">Guest's promo code (optional)</span>
            <input data-testid="staff-promo" style={{ width: 150 }} value={disc.promo_code} onChange={(e) => { setDisc({ ...disc, promo_code: e.target.value.toUpperCase() }); setQuote(null) }} /></label>
        </div>
      </div>
      {quote && <div className="panel"><QuoteView q={quote} /></div>}
      {quote?.available && (
        <div className="panel">
          <h2>Guest</h2>
          <div className="grid">
            <label className="field"><span className="lbl">Full name{enquiryId ? ' (from the enquiry: correct it if needed)' : ''}</span>
              <input data-testid="g-name" value={guest.full_name} onChange={(e) => setGuest({ ...guest, full_name: e.target.value })} /></label>
            <label className="field"><span className="lbl">Mobile</span>
              <input data-testid="g-mobile" value={guest.mobile} onChange={(e) => setGuest({ ...guest, mobile: e.target.value })} /></label>
            <label className="field"><span className="lbl">Email (optional)</span>
              <input data-testid="g-email" value={guest.email} onChange={(e) => setGuest({ ...guest, email: e.target.value })} /></label>
            <label className="field"><span className="lbl">Channel</span>
              <select data-testid="g-channel" value={guest.channel} onChange={(e) => setGuest({ ...guest, channel: e.target.value })}>
                <option value="VOICE">Phone call</option><option value="WHATSAPP">WhatsApp (number verified by platform)</option><option value="WALK_IN">Walk-in (pays at the desk)</option>
              </select></label>
          </div>
          {guest.channel === 'WALK_IN' ? <p className="banner info" data-testid="walkin-note">Walk-in (D-39): no payment link. After holding the dates, record the cash or UPI payment on the booking; a second person verifies it and the booking is confirmed.</p> : <>
          <h3>Payment link (A6.5)</h3>
          <div className="row">
            <label className="row"><input type="radio" name="opt" checked={link.payment_option === 'ADVANCE'} onChange={() => setLink({ ...link, payment_option: 'ADVANCE' })} /> Advance {quote && inr(quote.payment_options.ADVANCE.pay_now)}</label>
            <label className="row"><input type="radio" name="opt" data-testid="link-full" checked={link.payment_option === 'FULL'} onChange={() => setLink({ ...link, payment_option: 'FULL' })} /> Full {quote && inr(quote.payment_options.FULL.pay_now)}</label>
            <span className="spacer" />
            <label className="row"><input type="checkbox" data-testid="link-whatsapp" checked={link.send_whatsapp} onChange={(e) => setLink({ ...link, send_whatsapp: e.target.checked })} /> WhatsApp</label>
            <label className="row"><input type="checkbox" data-testid="wa-opt-in" checked={link.whatsapp_opt_in} onChange={(e) => setLink({ ...link, whatsapp_opt_in: e.target.checked })} /> Guest agreed to WhatsApp updates</label>
            <label className="row"><input type="checkbox" data-testid="link-email" checked={link.send_email} onChange={(e) => setLink({ ...link, send_email: e.target.checked })} /> Email</label>
          </div></>}
          <label className="row" style={{ margin: '14px 0' }}>
            <input type="checkbox" data-testid="terms-read" checked={read} onChange={(e) => setRead(e.target.checked)} />
            I have read the {stay.package === 'CORPORATE' ? 'corporate package terms' : 'terms'} and house rules to the guest and the guest accepted them.
          </label>
          <button data-testid="staff-hold" disabled={!read || !!held}
            onClick={() => {
              const hold = async () => {
                const h = await api<Held>('/api/staff/bookings', {
                  method: 'POST', headers: { 'Idempotency-Key': crypto.randomUUID() },
                  body: JSON.stringify({ ...stay, ...discBody(), ...guest, ...link, email: guest.email || null, terms_read_to_guest: read, enquiry_id: enquiryId ? Number(enquiryId) : null }),
                })
                setHeld(h)
                return h
              }
              // 9 Dec 2026: with WhatsApp ticked, the payment link and the UPI QR code are shared on the guest's
              // WhatsApp straight after the hold, and the WhatsApp simulator opens to show the message.
              if (guest.channel === 'WALK_IN' || !link.send_whatsapp) return run(async () => { await hold() })
              let ref = ''
              return run(async () => {
                setShared(await shareOnWhatsApp(async () => { ref = (await hold()).reference; return ref }, guest.full_name).catch((e) => {
                  if (ref) throw new ApiError((e as ApiError).status ?? 0, `Dates held as ${ref}, but sharing on WhatsApp failed: ${(e as ApiError).message}`)
                  throw e
                }))
              })
            }}>
            {guest.channel === 'WALK_IN' ? 'Hold dates (pay at the desk)' : link.send_whatsapp ? 'Hold dates and share link on WhatsApp' : 'Hold dates and send payment link'}
          </button>
        </div>
      )}
    </Page>
  )
}
