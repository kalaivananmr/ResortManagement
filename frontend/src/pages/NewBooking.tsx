// Phone / WhatsApp booking by an employee (A5.5, A11, A16-16, A16-18): same availability
// and pricing engine as the website. The terms are read to the guest (STAFF_VERBAL).
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api, send } from '../api'
import { QuoteView, StayForm, defaultStay, useRooms, type Quote, type Stay } from '../booking'
import { Page, inr, useScrollIntoView } from '../ui'
import { shareOnWhatsApp, sharedText, type Shared } from './UpiQr'

type Source = { id: number; source_name: string; channel: 'VOICE' | 'WHATSAPP' | 'WALK_IN'; sends_payment_link: boolean }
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
  // 18 Dec 2026: booking source (administrator's list) sets the channel and whether a payment link is sent.
  const [sources, setSources] = useState<Source[]>([])
  const [sourceId, setSourceId] = useState<number | null>(null)
  const [enqChannel, setEnqChannel] = useState('')
  useEffect(() => { api<Source[]>('/api/staff/booking-sources').then(setSources).catch(() => setSources([])) }, [])
  useEffect(() => {
    if (!sources.length || sourceId !== null) return
    const want = enqChannel === 'WHATSAPP' ? 'WHATSAPP' : 'VOICE'
    setSourceId((sources.find((x) => x.channel === want) ?? sources[0]).id)
  }, [sources, enqChannel, sourceId])
  const source = sources.find((x) => x.id === sourceId) ?? null
  const channel = source ? source.channel : guest.channel
  const linkSource = channel !== 'WALK_IN' && (source ? source.sends_payment_link : true)
  // 20 Dec 2026: money received while booking (a booking site, an agent, cash or UPI at the desk): entered here, the
  // booking is confirmed at once and a second person checks the payment later. Default on for sources without a link.
  const [paid, setPaid] = useState({ now: false, method: 'CASH', reference: '' })
  useEffect(() => { setPaid((p) => ({ ...p, now: !linkSource })) }, [linkSource])
  const sendsLink = linkSource && !paid.now
  // 18 Dec 2026: the advance is editable (default: the resort's advance setting).
  const [advance, setAdvance] = useState('')
  const [deposit, setDeposit] = useState({ take: false, amount: '', method: 'CASH', reference: '' })
  const [read, setRead] = useState(false)
  const [link, setLink] = useState({ payment_option: 'ADVANCE', send_whatsapp: true, send_email: false, whatsapp_opt_in: false })
  // 18 Dec 2026: one box: "10%" = a percentage, "1000" = a flat amount in rupees.
  const [disc, setDisc] = useState({ manual_discount: '', manual_discount_reason: '', promo_code: '' })
  const discKind = discountKind(disc.manual_discount)
  // 20 Dec 2026: the maximum manual discount is the administrator's setting (Resort configuration)
  const [maxPct, setMaxPct] = useState<number | null | undefined>(undefined)
  useEffect(() => {
    api<{ configuration: { manual_discount_max_percent: number | string | null } }>('/api/staff/overview')
      .then((o) => { const m = o.configuration.manual_discount_max_percent; setMaxPct(m === null || m === undefined ? null : Number(m)) })
      .catch(() => setMaxPct(undefined))
  }, [])
  const discPct = /%\s*$/.test(disc.manual_discount) ? Number(disc.manual_discount.replace(/[%\s]/g, '')) : null
  const overMax = maxPct != null && discPct != null && Number.isFinite(discPct) && discPct > maxPct
  const discBody = () => ({
    ...(disc.manual_discount.trim() ? { manual_discount: disc.manual_discount.trim(), manual_discount_reason: disc.manual_discount_reason } : {}),
    ...(disc.promo_code.trim() ? { promo_code: disc.promo_code.trim() } : {}),
  })
  const enquiryId = new URLSearchParams(window.location.search).get('enquiry')
  useEffect(() => {
    if (!enquiryId) return
    api<{ full_name: string; mobile: string; channel: string; check_in: string; check_out: string; adults: number; child_ages: number[]; room_ids: number[]; whole_resort: boolean; package: 'CORPORATE' | null }>(`/api/staff/enquiries/${enquiryId}`).then((e) => {
      setGuest((g) => ({ ...g, full_name: e.full_name, mobile: e.mobile, channel: e.channel === 'WHATSAPP' ? 'WHATSAPP' : 'VOICE' }))
      setEnqChannel(e.channel)
      setSourceId(null)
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
          {held.status === 'CONFIRMED' ? 'Booking confirmed as' : 'Held as'} <Link to={`/bookings/${held.reference}`}><strong data-testid="staff-hold-ref">{held.reference}</strong></Link> — total {inr(held.price.total)}, status {held.status}.
          {held.payment_detail.links[0] && <> Payment link for {inr(held.payment_detail.links[0].amount)} sent; the dates are held until {new Date(held.payment_detail.links[0].expires_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', timeStyle: 'short' })}. <a data-testid="staff-link-url" href={held.payment_detail.links[0].url} target="_blank" rel="noreferrer">Open link</a></>}
        </div>
      )}
      <div className="panel">
        <h2>{stay.package === 'CORPORATE' ? 'Corporate day outing' : 'Stay'}</h2>
        <StayForm staff value={stay} onChange={(s) => { setStay(s); setQuote(null) }} rooms={rooms} />
        <button data-testid="staff-quote" style={{ marginTop: 12 }} onClick={() => run(async () => {
          const q = await send<Quote & { deposit_default: number | null }>('POST', '/api/staff/quotes', { ...stay, ...discBody() })
          setQuote(q)
          setAdvance(String(q.payment_options.ADVANCE.pay_now))
          setDeposit((d) => ({ ...d, amount: d.amount || (q.deposit_default ? String(Number(q.deposit_default)) : '') }))
        })}>
          Check availability and price
        </button>
        <div className="row" style={{ marginTop: 10 }}>
          <label className="field"><span className="lbl">Discount (optional): 10% or 1000</span>
            <input data-testid="manual-pct" style={{ width: 140 }} placeholder="e.g. 10% or 1000" value={disc.manual_discount} onChange={(e) => { setDisc({ ...disc, manual_discount: e.target.value }); setQuote(null) }} />
            {discKind && <small data-testid="manual-kind">{discKind}</small>}
            {maxPct !== undefined && <small data-testid="manual-max" className={overMax ? 'bad' : undefined} style={overMax ? { color: 'var(--bad, #b42318)' } : undefined}>
              {maxPct === null ? 'Manual discounts are switched off (Resort configuration)'
                : overMax ? `More than the maximum of ${maxPct}% (Resort configuration)`
                : `Up to ${maxPct}% of the stay charges, or an amount up to that (Resort configuration)`}</small>}</label>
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
            <label className="field"><span className="lbl">Mode of booking</span>
              {sources.length ? (
                <select data-testid="g-source" value={sourceId ?? ''} onChange={(e) => setSourceId(Number(e.target.value))}>
                  {sources.map((x) => <option key={x.id} value={x.id}>{x.source_name}</option>)}
                </select>
              ) : (
                <select data-testid="g-channel" value={guest.channel} onChange={(e) => setGuest({ ...guest, channel: e.target.value })}>
                  <option value="VOICE">Phone call</option><option value="WHATSAPP">WhatsApp (number verified by platform)</option><option value="WALK_IN">Walk-in (pays at the desk)</option>
                </select>
              )}</label>
          </div>
          <h3>Payment</h3>
          <div className="row">
            <label className="row"><input type="radio" name="opt" data-testid="link-advance" checked={link.payment_option === 'ADVANCE'} onChange={() => setLink({ ...link, payment_option: 'ADVANCE' })} /> Advance ₹</label>
            <input data-testid="advance-amount" style={{ width: 120 }} inputMode="decimal" placeholder={quote ? `Advance, e.g. ${quote.payment_options.ADVANCE.pay_now}` : 'Advance amount'}
              value={advance} disabled={link.payment_option !== 'ADVANCE'} onChange={(e) => setAdvance(e.target.value.replace(/[^0-9.]/g, ''))} />
            <label className="row"><input type="radio" name="opt" data-testid="link-full" checked={link.payment_option === 'FULL'} onChange={() => setLink({ ...link, payment_option: 'FULL' })} /> Full {quote && inr(quote.payment_options.FULL.pay_now)}</label>
          </div>
          <small className="subtitle">The advance is the resort's setting ({quote && inr(quote.payment_options.ADVANCE.pay_now)}); change it for this booking if agreed with the guest. It is the non-refundable part.</small>
          <h3>Payment received</h3>
          <div className="row" data-testid="paid-now-box">
            <label className="row"><input type="checkbox" data-testid="paid-now" checked={paid.now} onChange={(e) => setPaid({ ...paid, now: e.target.checked })} />
              {' '}Payment already received ({link.payment_option === 'FULL' ? `full ${quote ? inr(quote.payment_options.FULL.pay_now) : ''}` : `advance ${advance ? inr(Number(advance)) : '…'}`})</label>
            {paid.now && <>
              <label className="row"><input type="radio" name="paidm" data-testid="paid-cash" checked={paid.method === 'CASH'} onChange={() => setPaid({ ...paid, method: 'CASH' })} /> Cash</label>
              <label className="row"><input type="radio" name="paidm" data-testid="paid-upi" checked={paid.method === 'UPI'} onChange={() => setPaid({ ...paid, method: 'UPI' })} /> UPI</label>
              {paid.method === 'UPI' && <input data-testid="paid-ref" placeholder="UPI transaction ref" value={paid.reference} onChange={(e) => setPaid({ ...paid, reference: e.target.value })} />}
            </>}
          </div>
          {paid.now ? <p className="banner info" data-testid="walkin-note">{linkSource ? 'No payment link will be sent.' : `${channel === 'WALK_IN' ? 'Walk-in' : source?.source_name}: no payment link.`} The booking is confirmed as soon as you save it with the amount received; a second person checks the payment later on Offline payments.</p>
            : !sendsLink ? <p className="banner info" data-testid="walkin-note">{channel === 'WALK_IN' ? 'Walk-in (D-39)' : source?.source_name}: no payment link. The dates are only held: record the amount received on the booking page to confirm it.</p> : null}
          {sendsLink && <>
          <h3>Payment link (A6.5)</h3>
          <div className="row">
            <label className="row"><input type="checkbox" data-testid="link-whatsapp" checked={link.send_whatsapp} onChange={(e) => setLink({ ...link, send_whatsapp: e.target.checked })} /> WhatsApp</label>
            <label className="row"><input type="checkbox" data-testid="wa-opt-in" checked={link.whatsapp_opt_in} onChange={(e) => setLink({ ...link, whatsapp_opt_in: e.target.checked })} /> Guest agreed to WhatsApp updates</label>
            <label className="row"><input type="checkbox" data-testid="link-email" checked={link.send_email} onChange={(e) => setLink({ ...link, send_email: e.target.checked })} /> Email</label>
          </div></>}
          <h3>Security deposit</h3>
          <div className="row">
            <label className="row"><input type="checkbox" data-testid="dep-take" checked={deposit.take} onChange={(e) => setDeposit({ ...deposit, take: e.target.checked })} /> Take the security deposit now</label>
            {deposit.take && <>
              <input data-testid="dep-amount" style={{ width: 110 }} inputMode="decimal" placeholder="Deposit ₹" value={deposit.amount} onChange={(e) => setDeposit({ ...deposit, amount: e.target.value.replace(/[^0-9.]/g, '') })} />
              <label className="row"><input type="radio" name="depm" checked={deposit.method === 'CASH'} onChange={() => setDeposit({ ...deposit, method: 'CASH' })} /> Cash</label>
              <label className="row"><input type="radio" name="depm" data-testid="dep-upi" checked={deposit.method === 'UPI'} onChange={() => setDeposit({ ...deposit, method: 'UPI' })} /> UPI</label>
              {deposit.method === 'UPI' && <input data-testid="dep-ref" placeholder="UPI reference" value={deposit.reference} onChange={(e) => setDeposit({ ...deposit, reference: e.target.value })} />}
            </>}
            <small>Optional; it can also be taken at check-in. Refunded after check-out in cash or by UPI.</small>
          </div>
          <label className="row" style={{ margin: '14px 0' }}>
            <input type="checkbox" data-testid="terms-read" checked={read} onChange={(e) => setRead(e.target.checked)} />
            I have read the {stay.package === 'CORPORATE' ? 'corporate package terms' : 'terms'} and house rules to the guest and the guest accepted them.
          </label>
          <button data-testid="staff-hold" disabled={!read || !!held || (paid.now && paid.method === 'UPI' && !paid.reference.trim())}
            onClick={() => {
              const hold = async () => {
                const h = await api<Held>('/api/staff/bookings', {
                  method: 'POST', headers: { 'Idempotency-Key': crypto.randomUUID() },
                  body: JSON.stringify({ ...stay, ...discBody(), ...guest, ...link, channel, booking_source_id: source?.id ?? null, email: guest.email || null, terms_read_to_guest: read, enquiry_id: enquiryId ? Number(enquiryId) : null,
                    advance_amount: link.payment_option === 'ADVANCE' && advance ? advance : null,
                    deposit: deposit.take ? { amount: deposit.amount, method: deposit.method, reference: deposit.reference || null } : null,
                    payment_received: paid.now ? { method: paid.method, reference: paid.reference || null } : null }),
                })
                setHeld(h)
                return h
              }
              // 9 Dec 2026: with WhatsApp ticked, the payment link and the UPI QR code are shared on the guest's
              // WhatsApp straight after the hold, and the WhatsApp simulator opens to show the message.
              if (!sendsLink || !link.send_whatsapp) return run(async () => { await hold() })
              let ref = ''
              return run(async () => {
                setShared(await shareOnWhatsApp(async () => { ref = (await hold()).reference; return ref }, guest.full_name).catch((e) => {
                  if (ref) throw new ApiError((e as ApiError).status ?? 0, `Dates held as ${ref}, but sharing on WhatsApp failed: ${(e as ApiError).message}`)
                  throw e
                }))
              })
            }}>
            {paid.now ? 'Confirm booking with the payment received' : !sendsLink ? 'Hold dates (payment recorded by staff)' : link.send_whatsapp ? 'Hold dates and share link on WhatsApp' : 'Hold dates and send payment link'}
          </button>
        </div>
      )}
    </Page>
  )
}

/** 18 Dec 2026: "10%" is a percentage, "1000" a flat amount. */
export function discountKind(raw: string): string {
  const t = raw.replace(/[,₹\s]/g, '').replace(/^Rs\.?/i, '')
  if (!t) return ''
  const pct = t.endsWith('%')
  const n = Number(pct ? t.slice(0, -1) : t)
  if (!Number.isFinite(n) || n <= 0) return 'Enter 10% or 1000'
  return pct ? `${n}% of the stay charges` : `Flat ${inr(n)} off`
}
