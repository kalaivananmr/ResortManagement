// Phone / WhatsApp booking by an employee (A5.5, A11, A16-16, A16-18): same availability
// and pricing engine as the website. The terms are read to the guest (STAFF_VERBAL).
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api, send } from '../api'
import { QuoteView, StayForm, defaultStay, useRooms, type Quote, type Stay } from '../booking'
import { Page, inr, useScrollIntoView } from '../ui'

type Held = { reference: string; status: string; price: { total: number }; allocation: { hold_expires_at: string } }

export default function NewBooking() {
  const rooms = useRooms()
  const [stay, setStay] = useState<Stay>(defaultStay())
  const [quote, setQuote] = useState<Quote | null>(null)
  const [guest, setGuest] = useState({ full_name: '', mobile: '', email: '', channel: 'VOICE' })
  const [read, setRead] = useState(false)
  const [held, setHeld] = useState<Held | null>(null)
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
    <Page title="New phone / WhatsApp booking" subtitle="Uses the same availability and price list as the website. The booking is confirmed only after a verified payment (Phase 3).">
      {err && <div ref={errRef} className="banner bad" data-testid="staff-booking-error">{err}</div>}
      {held && (
        <div className="banner ok" data-testid="staff-hold-ok">
          Held as <Link to={`/bookings/${held.reference}`}><strong data-testid="staff-hold-ref">{held.reference}</strong></Link> — total {inr(held.price.total)}, status {held.status}.
        </div>
      )}
      <div className="panel">
        <h2>Stay</h2>
        <StayForm value={stay} onChange={(s) => { setStay(s); setQuote(null) }} rooms={rooms} />
        <button data-testid="staff-quote" style={{ marginTop: 12 }} onClick={() => run(async () => setQuote(await send<Quote>('POST', '/api/quotes', stay)))}>
          Check availability and price
        </button>
      </div>
      {quote && <div className="panel"><QuoteView q={quote} /></div>}
      {quote?.available && (
        <div className="panel">
          <h2>Guest</h2>
          <div className="grid">
            <label className="field"><span className="lbl">Full name</span>
              <input data-testid="g-name" value={guest.full_name} onChange={(e) => setGuest({ ...guest, full_name: e.target.value })} /></label>
            <label className="field"><span className="lbl">Mobile</span>
              <input data-testid="g-mobile" value={guest.mobile} onChange={(e) => setGuest({ ...guest, mobile: e.target.value })} /></label>
            <label className="field"><span className="lbl">Email (optional)</span>
              <input value={guest.email} onChange={(e) => setGuest({ ...guest, email: e.target.value })} /></label>
            <label className="field"><span className="lbl">Channel</span>
              <select data-testid="g-channel" value={guest.channel} onChange={(e) => setGuest({ ...guest, channel: e.target.value })}>
                <option value="VOICE">Phone call</option><option value="WHATSAPP">WhatsApp (number verified by platform)</option>
              </select></label>
          </div>
          <label className="row" style={{ margin: '14px 0' }}>
            <input type="checkbox" data-testid="terms-read" checked={read} onChange={(e) => setRead(e.target.checked)} />
            I have read the terms and house rules to the guest and the guest accepted them.
          </label>
          <button data-testid="staff-hold" disabled={!read}
            onClick={() => run(async () => setHeld(await api<Held>('/api/staff/bookings', {
              method: 'POST', headers: { 'Idempotency-Key': crypto.randomUUID() },
              body: JSON.stringify({ ...stay, ...guest, email: guest.email || null, terms_read_to_guest: read }),
            })))}>
            Hold dates for this guest
          </button>
        </div>
      )}
    </Page>
  )
}
