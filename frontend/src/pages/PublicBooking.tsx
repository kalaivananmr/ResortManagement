// Customer booking (web): dates & guests (whole villa) -> price -> OTP -> accept terms -> hold (A5.3, A5.5, A5.11, A9.2).
// D-16 (decided): no customer login account; the verified mobile number identifies the guest.
import { useEffect, useState } from 'react'
import { marked } from 'marked'
import { ApiError, api, get, send } from '../api'
import { Countdown, QuoteView, StayForm, defaultStay, fmtDate, fmtTime, useRooms, type Quote, type Stay } from '../booking'
import { inr, useScrollIntoView, useBranding } from '../ui'
import { BookingStatusView, PayPanel } from './GuestPayment'
import { GuestMeals, MealPicker, type FoodSel } from './Food'

type Docs = Record<'TERMS' | 'HOUSE_RULES' | 'PRIVACY_NOTICE' | 'CORPORATE_TERMS', { version: string; rendered: string | null }>
type Held = {
  reference: string
  status: string
  check_in: string
  check_out: string
  rooms: { name: string }[]
  whole_resort: boolean
  allocation: { status: string; hold_expires_at: string }
  price: { total: number; non_refundable: number }
  terms_accepted: { document: string; version: string }[]
  payment: { note: string }
  package?: 'CORPORATE' | null
  outing?: { date: string; start: string; end: string; persons: number } | null
}

export default function PublicBooking() {
  const returnRef = new URLSearchParams(window.location.search).get('ref')
  if (returnRef) return <PublicShell><BookingStatusView reference={returnRef} /></PublicShell>
  return <BookingFlow />
}

/** The chatbot's booking link carries the stay: ?check_in&check_out&adults&ages=8,4&rooms=R2,R3|whole. */
function stayFromLink(s: Stay): Stay {
  const q = new URLSearchParams(window.location.search)
  if (!q.get('check_in')) return s
  const rooms = q.get('rooms') ?? ''
  return { ...s, check_in: q.get('check_in')!, check_out: q.get('check_out') ?? s.check_out, adults: Number(q.get('adults') ?? s.adults),
    child_ages: (q.get('ages') ?? '').split(',').filter(Boolean).map(Number), whole_resort: rooms === 'whole',
    room_ids: [] }
}

/** CR-1 / CR-3: the property's name and what it is called when booked as a whole (administrator settings). */
function PublicHeadText() {
  const b = useBranding()
  return (
    <>
      <div className="brand-lg" data-testid="public-name">{b?.property_name ?? 'Lakshmi Resort'}</div>
      <div className="row" style={{ justifyContent: 'space-between' }}><span className="subtitle" style={{ margin: 0, color: 'var(--brand-ink-soft)' }}>Book the whole {(b?.property_type ?? 'resort').toLowerCase()}</span><a href="/my" className="head-link" data-testid="my-link">My bookings</a></div>
    </>
  )
}

function PublicShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="public">
      <header className="public-head">
        <PublicHeadText />
      </header>
      <main className="public-main">{children}</main>
    </div>
  )
}

function BookingFlow() {
  const rooms = useRooms()
  const [stay, setStay] = useState<Stay>(() => stayFromLink(defaultStay()))
  const [waOptIn, setWaOptIn] = useState(false)
  const [marketing, setMarketing] = useState(false)
  const [promo, setPromo] = useState('')
  const [quote, setQuote] = useState<Quote | null>(null)
  const [food, setFood] = useState<FoodSel[]>([])
  const [err, setErr] = useState('')
  const [mobile, setMobile] = useState('')
  const [name, setName] = useState('')
  const [otpInfo, setOtpInfo] = useState<{ dev_code?: string; mobile: string; delivery?: { channel?: string; provider: string; delivered_to_phone: boolean } } | null>(null)
  const [code, setCode] = useState('')
  const [token, setToken] = useState<string | null>(sessionStorage.getItem('guest_token'))
  const [docs, setDocs] = useState<Docs | null>(null)
  const [accept, setAccept] = useState(false)
  const [held, setHeld] = useState<Held | null>(null)
  const errRef = useScrollIntoView<HTMLDivElement>(err)
  useEffect(() => {   // room codes from the chatbot's link become room ids once the rooms are loaded
    const codes = (new URLSearchParams(window.location.search).get('rooms') ?? '').split(',')
    if (rooms.length && codes[0] && codes[0] !== 'whole') setStay((s) => ({ ...s, room_ids: rooms.filter((r) => codes.includes(r.code)).map((r) => r.id) }))
  }, [rooms])

  useEffect(() => {
    get<Docs>('/api/booking-documents').then(setDocs).catch(() => null)
  }, [])

  const run = async (fn: () => Promise<void>) => {
    setErr('')
    try {
      await fn()
    } catch (e) {
      const ae = e as ApiError
      const d = ae.detail as { errors?: string[] }
      setErr(d?.errors?.length ? d.errors.join(' · ') : ae.message)
    }
  }
  const getQuote = () => run(async () => setQuote(await send<Quote>('POST', '/api/quotes', { ...stay, food: stay.package ? [] : food, promo_code: promo.trim() || null, mobile: mobile.trim() || null })))
  const requestOtp = () => run(async () => setOtpInfo(await send('POST', '/api/auth/otp/request', { mobile })))
  const verifyOtp = () =>
    run(async () => {
      const r = await send<{ guest_token: string }>('POST', '/api/auth/otp/verify', { mobile, code })
      sessionStorage.setItem('guest_token', r.guest_token)
      setToken(r.guest_token)
    })
  const createHold = () =>
    run(async () => {
      const r = await api<Held>('/api/holds', {
        method: 'POST',
        headers: { 'X-Guest-Token': token!, 'Idempotency-Key': crypto.randomUUID() },
        body: JSON.stringify({ ...stay, food: stay.package ? [] : food, promo_code: promo.trim() || null, whatsapp_opt_in: waOptIn, marketing_opt_in: marketing, full_name: name, accept_terms: accept }),
      })
      setHeld(r)
    })

  return (
    <div className="public">
      <header className="public-head">
        <PublicHeadText />
      </header>
      <main className="public-main">
        {err && <div ref={errRef} className="banner bad" data-testid="booking-error">{err}</div>}
        {held ? (
          <div className="panel" data-testid="hold-confirmation">
            <h2>Your dates are held</h2>
            <div className="banner ok">
              Booking reference <strong data-testid="hold-reference">{held.reference}</strong> — {held.outing
                ? <>corporate day outing on {fmtDate(held.outing.date)}, {fmtTime(held.outing.start)}–{fmtTime(held.outing.end)}, {held.outing.persons} persons</>
                : <>{held.whole_resort ? 'the whole villa' : held.rooms.map((r) => r.name).join(' + ')}, {fmtDate(held.check_in)} → {fmtDate(held.check_out)}</>}. Status: <strong data-testid="hold-status">{held.status.replace('_', ' ')}</strong>.
            </div>
            <div className="cards">
              <div className="card"><div className="k">Hold expires in</div><div className="v"><Countdown until={held.allocation.hold_expires_at} /></div></div>
              <div className="card"><div className="k">Total</div><div className="v" data-testid="hold-total">{inr(held.price.total)}</div></div>
              <div className="card"><div className="k">Non-refundable advance</div><div className="v">{inr(held.price.non_refundable)}</div></div>
            </div>
            <p>Accepted: {held.terms_accepted.map((t) => `${t.document.replaceAll('_', ' ').toLowerCase()} ${t.version}`).join(', ')}.</p>
            {held.outing && <p data-testid="corporate-terms-note">The corporate package terms are sent to you on WhatsApp and e-mail when the booking is confirmed.</p>}
            {token && !held.outing && <GuestMeals reference={held.reference} token={token} />}
            {quote && token && <PayPanel reference={held.reference} token={token} total={Number(held.price.total)} advance={Number(quote.payment_options.ADVANCE.pay_now)} />}
          </div>
        ) : (
          <>
            <section className="panel">
              <h2>1. {stay.package === 'CORPORATE' ? 'Corporate day outing' : 'Dates and guests'}</h2>
              <StayForm value={stay} onChange={(s) => { setStay(s); setQuote(null); if (s.check_in !== stay.check_in || s.check_out !== stay.check_out) setFood([]) }} rooms={rooms} />
              {!stay.package && <details className="doc-box" data-testid="meals-step" style={{ marginTop: 12 }}>
                <summary>Meals (optional){food.length ? ` — ${food.length} chosen` : ''}</summary>
                <MealPicker checkIn={stay.check_in} checkOut={stay.check_out} guests={stay.adults + stay.child_ages.length} value={food}
                  onChange={(f) => { setFood(f); setQuote(null) }} />
              </details>}
              <div className="row" style={{ marginTop: 12 }}>
                <label className="field"><span className="lbl">Promo code (optional)</span>
                  <input data-testid="promo-code" value={promo} autoComplete="off" onChange={(e) => { setPromo(e.target.value.toUpperCase()); setQuote(null) }} /></label>
                <button data-testid="get-quote" onClick={getQuote} style={{ marginTop: 18 }}>See price</button>
              </div>
            </section>
            {quote && (
              <section className="panel">
                <h2>2. Price</h2>
                <QuoteView q={quote} />
              </section>
            )}
            {quote?.available && (
              <section className="panel">
                <h2>3. Verify your mobile number</h2>
                {token ? (
                  <div className="banner ok" data-testid="otp-verified">Mobile number verified.</div>
                ) : (
                  <>
                    <div className="row">
                      <label className="field"><span className="lbl">Mobile number</span>
                        <input data-testid="mobile" value={mobile} onChange={(e) => setMobile(e.target.value)} placeholder="98765 43210" /></label>
                      <button data-testid="send-otp" onClick={requestOtp} style={{ marginTop: 18 }}>Send code</button>
                    </div>
                    {otpInfo && (
                      <>
                        {otpInfo.dev_code && (
                          <div className="banner warn" data-testid="dev-code">
                            Test environment: the code was sent by the {otpInfo.delivery?.channel === 'WHATSAPP' ? 'WhatsApp' : 'SMS'} test sender ({otpInfo.delivery?.provider}) and does not reach your phone. Your code is <strong>{otpInfo.dev_code}</strong>.
                          </div>
                        )}
                        {!otpInfo.dev_code && (
                          <div className="banner ok" data-testid="otp-sent">
                            We sent a 6-digit code to {otpInfo.delivery?.channel === 'WHATSAPP' ? 'your WhatsApp' : 'your mobile by SMS'} ({otpInfo.mobile}).
                          </div>
                        )}
                        <div className="row">
                          <label className="field"><span className="lbl">6-digit code</span>
                            <input data-testid="otp-code" value={code} onChange={(e) => setCode(e.target.value)} /></label>
                          <button data-testid="verify-otp" onClick={verifyOtp} style={{ marginTop: 18 }}>Verify</button>
                        </div>
                      </>
                    )}
                  </>
                )}
              </section>
            )}
            {quote?.available && token && (
              <section className="panel">
                <h2>4. Your details and the house rules</h2>
                <label className="field" style={{ maxWidth: 360 }}><span className="lbl">Full name</span>
                  <input data-testid="full-name" value={name} onChange={(e) => setName(e.target.value)} /></label>
                {docs && (() => {
                  const terms = stay.package === 'CORPORATE' ? docs.CORPORATE_TERMS : docs.TERMS   // CR-8: own terms
                  return (
                    <details className="doc-box" open>
                      <summary>House rules ({docs.HOUSE_RULES.version}) and {stay.package === 'CORPORATE' ? 'corporate package terms' : 'terms'} ({terms.version})</summary>
                      <div className="doc" data-testid="house-rules-text" dangerouslySetInnerHTML={{ __html: marked.parse(docs.HOUSE_RULES.rendered ?? '', { async: false }) as string }} />
                      <div className="doc" data-testid="terms-text" dangerouslySetInnerHTML={{ __html: marked.parse(terms.rendered ?? '', { async: false }) as string }} />
                    </details>
                  )
                })()}
                <label className="row" style={{ margin: '12px 0' }}>
                  <input type="checkbox" data-testid="accept-terms" checked={accept} onChange={(e) => setAccept(e.target.checked)} />
                  I accept the terms and house rules, and I have read the privacy notice.
                </label>
                <label className="row" style={{ margin: '0 0 12px' }}>
                  <input type="checkbox" data-testid="wa-opt-in" checked={waOptIn} onChange={(e) => setWaOptIn(e.target.checked)} />
                  Send me booking updates on WhatsApp (optional; reply STOP to end them).
                </label>
                <label className="row" style={{ margin: '0 0 12px' }}>
                  <input type="checkbox" data-testid="marketing-opt-in" checked={marketing} onChange={(e) => setMarketing(e.target.checked)} />
                  Send me offers and news (optional; separate from this booking).
                </label>
                <button data-testid="hold-dates" disabled={!accept || name.trim().length < 2} onClick={createHold}>
                  Hold these dates
                </button>
              </section>
            )}
          </>
        )}
      </main>
    </div>
  )
}
