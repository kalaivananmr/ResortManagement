// Phase 8: the customer's own area (web and installable mobile app), discounts (D-34), privacy requests and
// retention (A20, D-38), system health (A19, B11.1), and the walk-in desk payment (D-39).
import { useEffect, useState } from 'react'
import { ApiError, api, send } from '../api'
import { useBranding } from '../ui'
import { fmtDate, stayDates } from '../booking'
import { ErrorPanel, Page, can, fmtDateTime, inr, useApi, useMe, useScrollIntoView } from '../ui'
import { GuestRequestForm } from './Changes'
import { GuestMeals } from './Food'
import { BookingStatusView } from './GuestPayment'

const channel = () => (window.matchMedia?.('(display-mode: standalone)').matches ? 'MOBILE' : 'WEB')

// ---------------------------------------------------------------- customer: My bookings

type MyBooking = { reference: string; status: string; check_in: string; check_out: string; package_code?: string | null; guest_count: number; total_amount: number
  amount_due: number; payment_state: string; rooms: string | null; whole_resort: boolean; discount_amount: number }
type Profile = { full_name: string; mobile: string; email: string | null; consents: { whatsapp: boolean; marketing: boolean }
  requests: { id: number; request_type: string; status: string; details: string | null; resolution_notes: string | null; received_at: string; closed_at: string | null }[]
  response_days: number }

const LABEL: Record<string, string> = { ACCESS: 'See my data', CORRECTION: 'Correct my data', DELETION: 'Delete my data', WITHDRAW_CONSENT: 'Withdraw consent' }

export function MyBookings() {
  const brand = useBranding()
  const [token, setToken] = useState<string | null>(sessionStorage.getItem('guest_token'))
  const [mobile, setMobile] = useState('')
  const [otp, setOtp] = useState<{ dev_code?: string } | null>(null)
  const [code, setCode] = useState('')
  const [err, setErr] = useState('')
  const [list, setList] = useState<MyBooking[] | null>(null)
  const [profile, setProfile] = useState<Profile | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [req, setReq] = useState({ type: 'CORRECTION', details: '' })
  const [msg, setMsg] = useState('')
  const g = { 'X-Guest-Token': token ?? '' }
  const gsend = (method: string, path: string, data: unknown) => api(path, { method, headers: g, body: JSON.stringify(data) })
  const load = async () => {
    try {
      setList(await api<MyBooking[]>('/api/my/bookings', { headers: g }))
      setProfile(await api<Profile>('/api/my/profile', { headers: g }))
    } catch (e) {
      if ((e as ApiError).status === 401) { sessionStorage.removeItem('guest_token'); setToken(null) } else setErr((e as ApiError).message)
    }
  }
  useEffect(() => { if (token) load() // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token])
  const run = async (fn: () => Promise<unknown>, ok?: string) => {
    setErr(''); setMsg('')
    try { await fn(); if (ok) setMsg(ok) } catch (e) { setErr((e as ApiError).message) }
  }
  const setConsent = (kind: 'whatsapp' | 'marketing', on: boolean) => {
    setProfile((p) => (p ? { ...p, consents: { ...p.consents, [kind]: on } } : p))     // show the change at once
    run(async () => { await gsend('PUT', '/api/my/consents', { [kind]: on, channel: channel() }); await load() }, 'Saved.')
  }
  const download = () => run(async () => {
    const r = await fetch(`${import.meta.env.VITE_API_URL ?? 'http://localhost:8010'}/api/my/data`, { headers: g })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(await r.blob()); a.download = 'my-data.json'; a.click()
    await load()
  }, 'Your data file has been downloaded.')
  return (
    <div className="public">
      <header className="public-head">
        <div className="brand-lg">{brand?.property_name ?? ''}</div>
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <span className="subtitle" style={{ margin: 0, color: 'var(--brand-ink-soft)' }}>My bookings</span>
          <a href="/book" className="head-link">Book a stay</a>
        </div>
      </header>
      <main className="public-main">
        {err && <div className="banner bad" role="alert" data-testid="my-error">{err}</div>}
        {msg && <div className="banner ok" role="status" data-testid="my-message">{msg}</div>}
        {!token ? (
          <section className="panel" aria-labelledby="signin">
            <h1 id="signin" className="h2">Sign in with your mobile number</h1>
            <p className="subtitle">We send a one-time code to the number you booked with.</p>
            <div className="row">
              <label className="field"><span className="lbl">Mobile number</span>
                <input data-testid="my-mobile" inputMode="tel" autoComplete="tel" value={mobile} onChange={(e) => setMobile(e.target.value)} /></label>
              <button data-testid="my-send-otp" style={{ marginTop: 18 }} onClick={() => run(async () => setOtp(await send('POST', '/api/auth/otp/request', { mobile })))}>Send code</button>
            </div>
            {otp && (
              <>
                {otp.dev_code && <div className="banner warn" data-testid="my-dev-code">Test environment (dummy SMS): your code is <strong>{otp.dev_code}</strong>.</div>}
                <div className="row">
                  <label className="field"><span className="lbl">6-digit code</span>
                    <input data-testid="my-otp" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} /></label>
                  <button data-testid="my-verify" style={{ marginTop: 18 }} onClick={() => run(async () => {
                    const r = await send<{ guest_token: string }>('POST', '/api/auth/otp/verify', { mobile, code })
                    sessionStorage.setItem('guest_token', r.guest_token); setToken(r.guest_token)
                  })}>Verify</button>
                </div>
              </>
            )}
          </section>
        ) : (
          <>
            <section className="panel" aria-labelledby="mine">
              <h1 id="mine" className="h2">Your bookings</h1>
              {list?.length === 0 && <p>No bookings yet. <a href="/book">Book a stay</a>.</p>}
              <div className="my-list" data-testid="my-list">
                {list?.map((b) => (
                  <article key={b.reference} className="my-card" data-testid={`my-${b.reference}`}>
                    <div className="row" style={{ justifyContent: 'space-between' }}>
                      <strong>{b.reference}</strong><span className={`badge st-${b.status}`}>{b.status.replace(/_/g, ' ')}</span>
                    </div>
                    <div>{b.whole_resort ? 'Whole villa' : b.rooms} · {stayDates(b.check_in, b.check_out, b.package_code)} · {b.guest_count} guests</div>
                    <div>Total {inr(b.total_amount)}{Number(b.discount_amount) > 0 ? ` (discount ${inr(b.discount_amount)})` : ''}{Number(b.amount_due) > 0 ? ` · due ${inr(b.amount_due)}` : ''}</div>
                    <button className="secondary" data-testid={`my-open-${b.reference}`} aria-expanded={open === b.reference}
                      onClick={() => setOpen(open === b.reference ? null : b.reference)}>{open === b.reference ? 'Hide details' : 'Details, payment and requests'}</button>
                    {open === b.reference && token && (
                      <div className="my-detail">
                        <BookingStatusView reference={b.reference} />
                        <GuestMeals reference={b.reference} token={token} />
                        {['CONFIRMED', 'PENDING_PAYMENT'].includes(b.status) && <GuestRequestForm reference={b.reference} token={token} />}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            </section>
            {profile && (
              <section className="panel" aria-labelledby="privacy" data-testid="my-privacy">
                <h2 id="privacy">Your data and privacy</h2>
                <p>{profile.full_name} · {profile.mobile}{profile.email ? ` · ${profile.email}` : ''}</p>
                <fieldset className="plain">
                  <legend>Messages from us</legend>
                  <label className="row"><input type="checkbox" data-testid="my-wa" checked={profile.consents.whatsapp}
                    onChange={(e) => setConsent('whatsapp', e.target.checked)} />
                    Booking updates on WhatsApp</label>
                  <label className="row"><input type="checkbox" data-testid="my-marketing" checked={profile.consents.marketing}
                    onChange={(e) => setConsent('marketing', e.target.checked)} />
                    Offers and news (separate from your bookings; you can stop at any time)</label>
                </fieldset>
                <div className="row" style={{ marginTop: 10 }}>
                  <button className="secondary" data-testid="my-download" onClick={download}>Download my data</button>
                </div>
                <h3>Ask us to correct or delete your data</h3>
                <p className="subtitle">We answer within {profile.response_days} days. Records of payments and invoices are kept as the law requires.</p>
                <div className="row">
                  <label className="field"><span className="lbl">Request</span>
                    <select data-testid="my-req-type" value={req.type} onChange={(e) => setReq({ ...req, type: e.target.value })}>
                      <option value="CORRECTION">Correct my data</option><option value="DELETION">Delete my data</option></select></label>
                  <label className="field" style={{ flex: 1 }}><span className="lbl">Details</span>
                    <input data-testid="my-req-details" value={req.details} onChange={(e) => setReq({ ...req, details: e.target.value })} placeholder="e.g. my email is …" /></label>
                  <button data-testid="my-req-send" style={{ marginTop: 18 }} onClick={() => run(async () => {
                    await gsend('POST', '/api/my/requests', { request_type: req.type, details: req.details || null }); setReq({ ...req, details: '' }); await load()
                  }, 'Request sent.')}>Send request</button>
                </div>
                {profile.requests.length > 0 && (
                  <table data-testid="my-requests" style={{ marginTop: 10 }}>
                    <thead><tr><th>Received</th><th>Request</th><th>Status</th><th>Answer</th></tr></thead>
                    <tbody>{profile.requests.map((r) => <tr key={r.id}><td>{fmtDateTime(r.received_at)}</td><td>{LABEL[r.request_type]}{r.details ? `: ${r.details}` : ''}</td><td>{r.status}</td><td>{r.resolution_notes ?? '—'}</td></tr>)}</tbody>
                  </table>
                )}
                <button className="secondary" style={{ marginTop: 12 }} data-testid="my-signout" onClick={() => { sessionStorage.removeItem('guest_token'); setToken(null); setList(null); setProfile(null) }}>Sign out</button>
              </section>
            )}
          </>
        )}
      </main>
    </div>
  )
}

// ---------------------------------------------------------------- admin: discounts (D-34)

type Rule = { id: number; rule_name: string; kind: string; code: string | null; discount_type: string; value: number; max_percent: number
  min_nights: number | null; valid_from: string; valid_to: string | null; max_uses: number | null; is_active: boolean; uses: number; given: number
  customer_mobile_e164: string | null; expires_on: string | null; generated: boolean }
const blank = { rule_name: '', kind: 'PROMO_CODE', code: '', discount_type: 'PERCENT', value: '', max_percent: '', min_nights: '', valid_from: new Date().toLocaleDateString('en-CA'), valid_to: '', max_uses: '', is_active: true, customer_mobile: '', expires_on: '' }
const todayLocal = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
const plusDays = (iso: string, n: number) => { const d = new Date(iso + 'T00:00:00'); d.setDate(d.getDate() + n); return d.toLocaleDateString('en-CA') }

/** CR-4 (1 Dec 2026): a code made from the guest's mobile number, valid for that number only, until its expiry date. */
function GenerateCode({ onDone }: { onDone: () => void }) {
  const blankGen = { mobile: '', discount_type: 'PERCENT', value: '', max_percent: '', expires_on: plusDays(todayLocal(), 30), max_uses: '1', min_nights: '', rule_name: '', send_sms: false }
  const [g, setG] = useState(blankGen)
  const [made, setMade] = useState<Rule | null>(null)
  const [err, setErr] = useState('')
  const set = (p: Partial<typeof g>) => setG({ ...g, ...p })
  return (
    <div className="panel" data-testid="gen-panel">
      <h2>Generate a code for a guest's mobile number</h2>
      <p className="subtitle">The code is made from the mobile number (its last 4 digits and 4 random letters). It works only on a booking for that number, and only until the expiry date; after that it gives no discount.</p>
      {err && <div className="banner bad" data-testid="gen-error">{err}</div>}
      {made && (
        <div className="banner ok" data-testid="gen-result">
          Code <strong className="mono" data-testid="gen-code">{made.code}</strong> for {made.customer_mobile_e164}: {made.discount_type === 'PERCENT' ? `${Number(made.value)}%` : inr(made.value)} off, valid until {fmtDate(made.expires_on!)}{made.max_uses ? `, ${made.max_uses} use${made.max_uses > 1 ? 's' : ''}` : ''}.{g.send_sms ? ' Sent to the guest by SMS.' : ''}
        </div>
      )}
      <div className="grid">
        <label className="field"><span className="lbl">Guest's mobile number</span><input data-testid="gen-mobile" placeholder="98765 43210" value={g.mobile} onChange={(e) => set({ mobile: e.target.value })} /></label>
        <label className="field"><span className="lbl">Type</span><select data-testid="gen-type" value={g.discount_type} onChange={(e) => set({ discount_type: e.target.value })}><option value="PERCENT">Percentage</option><option value="FIXED">Fixed amount (₹)</option></select></label>
        <label className="field"><span className="lbl">{g.discount_type === 'PERCENT' ? 'Percentage' : 'Amount (₹)'}</span><input data-testid="gen-value" value={g.value} onChange={(e) => set({ value: e.target.value })} /></label>
        <label className="field"><span className="lbl">Maximum % of the stay (D-34)</span><input data-testid="gen-max" value={g.max_percent} onChange={(e) => set({ max_percent: e.target.value })} /></label>
        <label className="field"><span className="lbl">Expiry date (last day it can be used)</span><input type="date" data-testid="gen-expires" min={todayLocal()} value={g.expires_on} onChange={(e) => set({ expires_on: e.target.value })} /></label>
        <label className="field"><span className="lbl">Number of uses</span><input data-testid="gen-uses" value={g.max_uses} onChange={(e) => set({ max_uses: e.target.value })} /></label>
        <label className="field"><span className="lbl">Minimum nights (optional)</span><input value={g.min_nights} onChange={(e) => set({ min_nights: e.target.value })} /></label>
        <label className="field"><span className="lbl">Name (optional)</span><input placeholder="e.g. Repeat guest offer" value={g.rule_name} onChange={(e) => set({ rule_name: e.target.value })} /></label>
      </div>
      <label className="row" style={{ margin: '10px 0' }}><input type="checkbox" data-testid="gen-sms" checked={g.send_sms} onChange={(e) => set({ send_sms: e.target.checked })} /> Send the code to the guest by SMS</label>
      <button data-testid="gen-make" onClick={async () => {
        setErr(''); setMade(null)
        try {
          const r = await send<Rule>('POST', '/api/admin/discounts/generate', { ...g, rule_name: g.rule_name || null, min_nights: g.min_nights || null, max_uses: g.max_uses || null })
          setMade(r); setG({ ...blankGen, send_sms: g.send_sms }); onDone()
        } catch (e) { setErr(`${(e as ApiError).status}: ${(e as ApiError).message}`) }
      }}>Generate code</button>
    </div>
  )
}

export function DiscountsAdmin() {
  const d = useApi<Rule[]>('/api/admin/discounts')
  const [f, setF] = useState<typeof blank & { id?: number }>(blank)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const save = async () => {
    setMsg(null)
    const body = { ...f, code: f.kind === 'PROMO_CODE' ? f.code : null, min_nights: f.min_nights || null, valid_to: f.valid_to || null, max_uses: f.max_uses || null,
      customer_mobile: f.kind === 'PROMO_CODE' && f.customer_mobile ? f.customer_mobile : null, expires_on: f.expires_on || null }
    delete (body as { id?: number }).id
    try {
      await (f.id ? send('PUT', `/api/admin/discounts/${f.id}`, body) : send('POST', '/api/admin/discounts', body))
      setMsg({ ok: true, text: `Discount "${f.rule_name}" saved.` }); setF(blank); d.reload()
    } catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  if (d.error) return <ErrorPanel error={d.error} />
  const set = (p: Partial<typeof f>) => setF({ ...f, ...p })
  return (
    <Page title="Discounts" subtitle="Decided (D-34): discounts are included; each has a maximum percentage of the stay charges, set here. One discount per booking (the larger one); food is not discounted; tax is charged on the discounted price. Staff manual discounts are capped in Resort configuration.">
      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="disc-message">{msg.text}</div>}
      <GenerateCode onDone={d.reload} />
      <div className="panel">
        <table data-testid="disc-table">
          <thead><tr><th>Name</th><th>Kind</th><th>Code</th><th>For mobile</th><th>Discount</th><th>Max %</th><th>Min nights</th><th>Valid</th><th>Expires</th><th>Uses</th><th className="num">Given</th><th>Active</th><th /></tr></thead>
          <tbody>{d.data?.map((r) => (
            <tr key={r.id} data-testid={`disc-row-${r.code ?? r.id}`}><td>{r.rule_name}</td><td>{r.kind === 'PROMO_CODE' ? (r.generated ? 'Generated code' : 'Promo code') : 'Automatic'}</td><td className="mono">{r.code ?? '—'}</td>
              <td>{r.customer_mobile_e164 ?? 'Anyone'}</td>
              <td>{r.discount_type === 'PERCENT' ? `${Number(r.value)}%` : inr(r.value)}</td><td>{Number(r.max_percent)}%</td><td>{r.min_nights ?? '—'}</td>
              <td>{fmtDate(r.valid_from)}{r.valid_to ? ` – ${fmtDate(r.valid_to)}` : ' onwards'}</td>
              <td data-testid={`disc-expires-${r.code ?? r.id}`}>{r.expires_on ? <>{fmtDate(r.expires_on)}{r.expires_on < todayLocal() && <> <span className="badge bad">Expired</span></>}</> : '—'}</td>
              <td>{r.uses}{r.max_uses ? ` of ${r.max_uses}` : ''}</td>
              <td className="num">{inr(r.given)}</td><td>{r.is_active ? 'Yes' : 'No'}</td>
              <td><button className="secondary" data-testid={`disc-edit-${r.code ?? r.id}`} onClick={() => setF({ ...blank, ...r, code: r.code ?? '', value: String(r.value), max_percent: String(r.max_percent), min_nights: r.min_nights ? String(r.min_nights) : '', valid_to: r.valid_to ?? '', max_uses: r.max_uses ? String(r.max_uses) : '', customer_mobile: r.customer_mobile_e164 ?? '', expires_on: r.expires_on ?? '' })}>Edit</button></td></tr>
          ))}</tbody>
        </table>
      </div>
      <div className="panel" data-testid="disc-form">
        <h2>{f.id ? `Edit "${f.rule_name}"` : 'New discount'}</h2>
        <div className="grid">
          <label className="field"><span className="lbl">Name</span><input data-testid="disc-name" value={f.rule_name} onChange={(e) => set({ rule_name: e.target.value })} /></label>
          <label className="field"><span className="lbl">Kind</span><select data-testid="disc-kind" value={f.kind} onChange={(e) => set({ kind: e.target.value })}><option value="PROMO_CODE">Promo code</option><option value="AUTOMATIC">Automatic offer</option></select></label>
          {f.kind === 'PROMO_CODE' && <label className="field"><span className="lbl">Code</span><input data-testid="disc-code" value={f.code} onChange={(e) => set({ code: e.target.value.toUpperCase() })} /></label>}
          <label className="field"><span className="lbl">Type</span><select data-testid="disc-type" value={f.discount_type} onChange={(e) => set({ discount_type: e.target.value })}><option value="PERCENT">Percentage</option><option value="FIXED">Fixed amount (₹)</option></select></label>
          <label className="field"><span className="lbl">{f.discount_type === 'PERCENT' ? 'Percentage' : 'Amount (₹)'}</span><input data-testid="disc-value" value={f.value} onChange={(e) => set({ value: e.target.value })} /></label>
          <label className="field"><span className="lbl">Maximum % of the stay (D-34)</span><input data-testid="disc-max" value={f.max_percent} onChange={(e) => set({ max_percent: e.target.value })} /></label>
          <label className="field"><span className="lbl">Minimum nights</span><input data-testid="disc-min" value={f.min_nights} onChange={(e) => set({ min_nights: e.target.value })} /></label>
          <label className="field"><span className="lbl">Valid for check-ins from</span><input type="date" value={f.valid_from} onChange={(e) => set({ valid_from: e.target.value })} /></label>
          <label className="field"><span className="lbl">until (optional)</span><input type="date" value={f.valid_to} onChange={(e) => set({ valid_to: e.target.value })} /></label>
          <label className="field"><span className="lbl">Maximum uses (optional)</span><input value={f.max_uses} onChange={(e) => set({ max_uses: e.target.value })} /></label>
          <label className="field"><span className="lbl">Expiry date (optional; last day the code can be used)</span><input type="date" data-testid="disc-expires" value={f.expires_on} onChange={(e) => set({ expires_on: e.target.value })} /></label>
          {f.kind === 'PROMO_CODE' && <label className="field"><span className="lbl">Only for mobile number (optional)</span><input data-testid="disc-mobile" placeholder="Anyone" value={f.customer_mobile} onChange={(e) => set({ customer_mobile: e.target.value })} /></label>}
        </div>
        <label className="row" style={{ margin: '10px 0' }}><input type="checkbox" data-testid="disc-active" checked={f.is_active} onChange={(e) => set({ is_active: e.target.checked })} /> Active</label>
        <div className="row"><button data-testid="disc-save" onClick={save}>Save discount</button>{f.id && <button className="secondary" onClick={() => setF(blank)}>New instead</button>}</div>
      </div>
    </Page>
  )
}

// ---------------------------------------------------------------- admin: privacy requests and retention (A20, D-38)

type Req = { id: number; request_type: string; status: string; details: string | null; resolution_notes: string | null; channel: string; received_at: string
  due_at: string | null; closed_at: string | null; customer: string; mobile: string; email: string | null; handled_by: string | null }
type Retention = { years: number | null; months: number | null; cutoff: string | null; due: number; runs: { cutoff_date: string; customers_anonymised: number; ran_at: string }[] }

export function PrivacyAdmin() {
  const [status, setStatus] = useState('OPEN')
  const list = useApi<Req[]>(`/api/admin/privacy/requests?status=${status}`, [status])
  const ret = useApi<Retention>('/api/admin/privacy/retention')
  const [sel, setSel] = useState<Req | null>(null)
  const [dec, setDec] = useState({ notes: '', full_name: '', email: '' })
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null)
    try { await fn(); setMsg({ ok: true, text: ok }); setSel(null); list.reload(); ret.reload() }
    catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  const decide = (approve: boolean) => run(() => send('POST', `/api/admin/privacy/requests/${sel!.id}/decide`, {
    approve, notes: dec.notes, full_name: dec.full_name || null, email: dec.email || null }), approve ? 'Request completed.' : 'Request rejected.')
  if (list.error) return <ErrorPanel error={list.error} />
  return (
    <Page title="Privacy requests and data retention" subtitle="A20 and the DPDP Act 2023: customers can see, correct or delete their data and withdraw consent; every request and how it was handled is recorded. Payment, invoice and booking amounts are kept as accounting law requires.">
      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="priv-message">{msg.text}</div>}
      {ret.data && (
        <div className="panel" data-testid="retention">
          <h2>Retention (D-38)</h2>
          {ret.data.years === null ? <div className="banner warn">The retention period is not set (Resort configuration): nothing is anonymised.</div> : (
            <p>Personal data is kept for <strong data-testid="ret-period">{ret.data.years} year{ret.data.years === 1 ? '' : 's'} {ret.data.months} month{ret.data.months === 1 ? '' : 's'}</strong> after
              the customer's last stay or contact. Customers whose last activity was before <strong>{fmtDate(ret.data.cutoff!)}</strong> are anonymised daily;
              due now: <strong data-testid="ret-due">{ret.data.due}</strong>.</p>
          )}
          <button className="secondary" data-testid="ret-run" disabled={ret.data.years === null}
            onClick={() => run(() => send('POST', '/api/admin/privacy/retention/run', {}), 'Retention run finished.')}>Run now</button>
          {ret.data.runs.length > 0 && <p className="subtitle">Last runs: {ret.data.runs.slice(0, 3).map((r) => `${fmtDateTime(r.ran_at)} (${r.customers_anonymised} anonymised)`).join('; ')}</p>}
        </div>
      )}
      <div className="row" style={{ marginBottom: 10 }}>
        <select data-testid="priv-status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="OPEN">Open</option><option value="COMPLETED">Completed</option><option value="REJECTED">Rejected</option></select>
      </div>
      <div className="panel">
        <table data-testid="priv-table">
          <thead><tr><th>Received</th><th>Customer</th><th>Request</th><th>Details</th><th>Answer by</th><th>Status</th><th>Handled</th><th /></tr></thead>
          <tbody>{list.data?.map((r) => (
            <tr key={r.id}><td>{fmtDateTime(r.received_at)}</td><td>{r.customer}<br /><small>{r.mobile}</small></td><td>{LABEL[r.request_type]} ({r.channel.toLowerCase()})</td>
              <td>{r.details ?? '—'}</td><td>{r.due_at ? fmtDate(r.due_at.slice(0, 10)) : '—'}</td><td>{r.status}</td><td>{r.handled_by ?? '—'}{r.resolution_notes ? `: ${r.resolution_notes}` : ''}</td>
              <td>{r.status === 'OPEN' && <button className="secondary" data-testid={`priv-open-${r.id}`} onClick={() => { setSel(r); setDec({ notes: '', full_name: '', email: '' }) }}>Handle</button>}</td></tr>
          ))}</tbody>
        </table>
        {list.data?.length === 0 && <p className="subtitle">No requests.</p>}
      </div>
      {sel && (
        <div className="panel" data-testid="priv-form">
          <h2>{LABEL[sel.request_type]}: {sel.customer}</h2>
          {sel.request_type === 'DELETION' && <p>Completing removes the name, mobile number, email, guests' names and ID numbers, WhatsApp messages and notes. Bookings, payments and invoices keep their amounts and references.</p>}
          {sel.request_type === 'CORRECTION' && (
            <div className="grid">
              <label className="field"><span className="lbl">Corrected name</span><input data-testid="priv-name" value={dec.full_name} onChange={(e) => setDec({ ...dec, full_name: e.target.value })} /></label>
              <label className="field"><span className="lbl">Corrected email</span><input data-testid="priv-email" value={dec.email} onChange={(e) => setDec({ ...dec, email: e.target.value })} /></label>
            </div>
          )}
          <label className="field"><span className="lbl">How it was handled (shown to the customer)</span><input data-testid="priv-notes" value={dec.notes} onChange={(e) => setDec({ ...dec, notes: e.target.value })} /></label>
          <div className="row" style={{ marginTop: 8 }}>
            <button data-testid="priv-complete" disabled={dec.notes.length < 3} onClick={() => decide(true)}>Complete</button>
            <button className="secondary" data-testid="priv-reject" disabled={dec.notes.length < 3} onClick={() => decide(false)}>Reject</button>
            <button className="secondary" onClick={() => setSel(null)}>Cancel</button>
          </div>
        </div>
      )}
    </Page>
  )
}

// ---------------------------------------------------------------- admin: system health (A19, B11.1)

type Health = { checked_at: string; alerts: number; checks: { check: string; ok: boolean; value: unknown; detail: string }[]
  backups: { kind: string; started_at: string; finished_at: string; succeeded: boolean; details: Record<string, unknown> }[]
  security_events: { event_type: string; source: string; details: Record<string, unknown>; created_at: string }[] }

export function SystemHealth() {
  const h = useApi<Health>('/api/admin/health')
  if (h.error) return <ErrorPanel error={h.error} />
  if (!h.data) return null
  return (
    <Page title="System health" subtitle="Alerts from B11.1 and the recovery targets of D-37 (at most 30 minutes of data loss; restored within 30 minutes).">
      <div className={`banner ${h.data.alerts ? 'warn' : 'ok'}`} data-testid="health-summary">{h.data.alerts ? `${h.data.alerts} check(s) need attention` : 'All checks are fine'} · checked {fmtDateTime(h.data.checked_at)}
        <button className="secondary" style={{ marginLeft: 12 }} onClick={h.reload}>Check again</button></div>
      <div className="panel">
        <table data-testid="health-table">
          <thead><tr><th>Check</th><th>Status</th><th>Value</th><th>What it means</th></tr></thead>
          <tbody>{h.data.checks.map((c) => (
            <tr key={c.check}><td>{c.check}</td><td><span className={`badge ${c.ok ? 'ok' : 'bad'}`}>{c.ok ? 'OK' : 'Attention'}</span></td><td>{String(c.value)}</td><td>{c.detail}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <div className="panel">
        <h2>Backups and restore tests</h2>
        <table data-testid="health-backups">
          <thead><tr><th>Kind</th><th>Finished</th><th>Result</th><th>Details</th></tr></thead>
          <tbody>{h.data.backups.map((b, i) => <tr key={i}><td>{b.kind === 'BASE_BACKUP' ? 'Base backup' : 'Restore test'}</td><td>{fmtDateTime(b.finished_at)}</td>
            <td>{b.succeeded ? 'Succeeded' : 'Failed'}</td><td className="mono">{Object.entries(b.details).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${v}`).join(' · ')}</td></tr>)}</tbody>
        </table>
        <p className="subtitle">Base backup: infra/backup/base_backup.sh (daily). Restore test: infra/backup/restore_test.sh (at least every quarter).</p>
      </div>
      {h.data.security_events.length > 0 && (
        <div className="panel"><h2>Security events</h2>
          <ul>{h.data.security_events.map((e, i) => <li key={i}>{fmtDateTime(e.created_at)}: {e.event_type.replace(/_/g, ' ').toLowerCase()} ({e.source})</li>)}</ul></div>
      )}
    </Page>
  )
}

// ---------------------------------------------------------------- staff: walk-in paid at the desk (D-39)

export function WalkInPayment({ reference, advance, total, reload, walkIn = true }: { reference: string; advance: number; total: number; reload: () => void; walkIn?: boolean }) {
  // 20 Dec 2026: staff enter the money received (advance of any amount below the total, or the full amount); the
  // booking is confirmed at once, and a second person checks the payment later on Offline payments.
  const me = useMe()
  const [method, setMethod] = useState(walkIn ? 'CASH' : 'UPI')
  const [ref, setRef] = useState('')
  const [kind, setKind] = useState<'ADVANCE' | 'FULL'>('ADVANCE')
  const [amount, setAmount] = useState(String(advance || ''))
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  if (!can(me, 'payment.record_offline')) return null
  const value = kind === 'FULL' ? total : Number(amount)
  const record = async () => {
    setMsg(null)
    try {
      await send('POST', `/api/staff/bookings/${reference}/offline-payments`, { amount: String(value), method, reference: ref || null, kind })
      setMsg({ ok: true, text: 'Booking confirmed. A second person checks this payment on Offline payments.' }); reload()
    } catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  return (
    <div className="panel" data-testid="walkin-pay">
      <h2>{walkIn ? 'Payment received at the desk' : 'Payment received (no payment link)'}</h2>
      <p className="muted">For money paid to the resort without a payment link: cash, the resort's UPI, or a booking site or agent. The booking is confirmed when you record it; a second person checks the payment later on Offline payments.</p>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="walkin-message">{msg.text}</div>}
      <div className="row" style={{ alignItems: 'center' }}>
        <label><input type="radio" name={`rk-${reference}`} data-testid="walkin-kind-advance" checked={kind === 'ADVANCE'} onChange={() => setKind('ADVANCE')} /> Advance ₹</label>
        <input data-testid="walkin-amount" type="number" min={1} style={{ width: 120 }} value={amount} placeholder={String(advance)} disabled={kind !== 'ADVANCE'}
          onChange={(e) => setAmount(e.target.value)} />
        <label><input type="radio" name={`rk-${reference}`} data-testid="walkin-kind-full" checked={kind === 'FULL'} onChange={() => setKind('FULL')} /> Full {inr(total)}</label>
        <select data-testid="walkin-method" value={method} onChange={(e) => setMethod(e.target.value)}><option value="CASH">Cash</option><option value="UPI">UPI</option></select>
        {method === 'UPI' && <input data-testid="walkin-ref" placeholder="UPI transaction ref" value={ref} onChange={(e) => setRef(e.target.value)} />}
        <button data-testid="walkin-record" disabled={!(value > 0) || (method === 'UPI' && !ref.trim())} onClick={record}>
          Record {value > 0 ? inr(value) : ''} received and confirm
        </button>
      </div>
      {kind === 'ADVANCE' && Number(amount) !== advance && Number(amount) > 0 && <small data-testid="walkin-advance-note">The advance (non-refundable part) becomes {inr(Number(amount))}.</small>}
    </div>
  )
}
