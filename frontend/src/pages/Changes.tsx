// Phase 4 screens: cancellation with refund preview (A7.6), date change (Administrator only, A5.6),
// amendment history, cancellation policies (A7.1) and guest change/cancellation requests.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api, send } from '../api'
import { addDays, fmtDate } from '../booking'
import { ErrorPanel, Page, can, fmtDateTime, inr, useApi, useMe, useScrollIntoView } from '../ui'

type Preview = {
  hours_before_check_in: number; tier: { tier: number; refund_percentage: string } | null; refund_percentage: number
  stay_charges_before_tax: number; food: number; amount_paid: number; non_refundable: number; refund: number; rule: string
  allocation: { payment_id: number; kind: string; method: string | null; amount: number }[]; policy: string | null
  unpaid: boolean
}

export function CancelPanel({ reference, status, reload }: { reference: string; status: string; reload: () => void }) {
  const me = useMe()
  const [by, setBy] = useState<'CUSTOMER' | 'RESORT'>('CUSTOMER')
  const [p, setP] = useState<Preview | null>(null)
  const [reason, setReason] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  if (!(can(me, 'booking.cancel_on_behalf') || can(me, 'booking.resort_cancel'))) return null
  if (!['CONFIRMED', 'PENDING_PAYMENT'].includes(status)) {
    // After cancelling, the booking reloads as CANCELLED: keep the confirmation visible.
    return msg ? <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="cancel-message">{msg.text}</div> : null
  }
  const preview = async (who: 'CUSTOMER' | 'RESORT') => {
    setBy(who)
    setMsg(null)
    try { setP(await api<Preview>(`/api/staff/bookings/${reference}/cancellation-preview?by=${who}`)) }
    catch (e) { setP(null); setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  const confirm = async () => {
    try {
      await send('POST', `/api/staff/bookings/${reference}/cancel`, { by, reason })
      setMsg({ ok: true, text: p?.unpaid
        ? 'Booking cancelled before payment. The held dates are available again and the guest has been told.'
        : 'Booking cancelled. The dates are available again. The guest has been told the refund; refunds wait for Administrator approval.' })
      setP(null)
      reload()
    } catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  return (
    <div className="panel" data-testid="cancel-panel">
      <h2>Cancel this booking</h2>
      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="cancel-message">{msg.text}</div>}
      <div className="row">
        {can(me, 'booking.cancel_on_behalf') && <button className="secondary" data-testid="cancel-preview" onClick={() => preview('CUSTOMER')}>Guest asked to cancel: show refund</button>}
        {can(me, 'booking.resort_cancel') && <button className="secondary" data-testid="cancel-preview-resort" onClick={() => preview('RESORT')}>Resort must cancel: show refund</button>}
      </div>
      {p && (
        <div data-testid="cancel-preview-result" style={{ marginTop: 12 }}>
          {p.unpaid ? (
            <div className="banner info" data-testid="cancel-unpaid">
              This booking has not been paid. Cancelling it releases the held dates straight away; there is nothing to refund.
            </div>
          ) : (<>
          <div className="cards">
            <div className="card"><div className="k">Hours before check-in</div><div className="v">{Number(p.hours_before_check_in).toFixed(1)}</div></div>
            <div className="card"><div className="k">{by === 'RESORT' ? 'Resort cancellation' : 'Tier applied'}</div><div className="v" data-testid="cx-tier">{by === 'RESORT' ? `${Number(p.refund_percentage)}%` : p.tier ? `Tier ${p.tier.tier} · ${Number(p.refund_percentage)}%` : 'none'}</div></div>
            <div className="card"><div className="k">Refund</div><div className="v" data-testid="cx-refund">{inr(p.refund)}</div></div>
            <div className="card"><div className="k">Non-refundable</div><div className="v" data-testid="cx-nonref">{inr(p.non_refundable)}</div></div>
          </div>
          <p className="subtitle">{p.rule}. Paid {inr(p.amount_paid)}; stay charges before tax {inr(p.stay_charges_before_tax)}{Number(p.food) ? `; food ${inr(p.food)}` : ''}.{p.policy && ` Policy: ${p.policy}.`}
            {p.allocation.length > 0 && <> Refund from: {p.allocation.map((a) => `payment #${a.payment_id} (${a.kind}${a.method ? `, ${a.method}` : ''}) ${inr(a.amount)}`).join('; ')}.</>}</p>
          </>)}
          <div className="row">
            <input style={{ flex: 1 }} data-testid="cancel-reason" placeholder="Reason (sent to the guest)" value={reason} onChange={(e) => setReason(e.target.value)} />
            <button data-testid="cancel-confirm" disabled={reason.trim().length < 3} onClick={confirm}>Confirm cancellation</button>
          </div>
        </div>
      )}
    </div>
  )
}

type Quote = {
  old: { check_in: string; check_out: string; total: number }; new: { check_in: string; check_out: string; nights: number }
  price_list_as_of: string; lines: { service_date: string; description: string; unit_amount: number; line_total: number; tax_amount: number }[]
  stay_total: number; fee: number; fee_type: string; new_total: number; amount_paid: number; difference: number; amount_due_after: number
  refund: number; retained: number; missing_rates: { key: string; room: string; date: string }[]; available: boolean; unavailable: string[]
  changes_used: number; changes_allowed: number; horizon_limit: string | null; booked_on: string
  new_policy: { policy_name: string; tiers: { tier: number; min_hours: string; max_hours: string | null; refund_percentage: string }[] }; policy_changed: boolean
}

export function DateChangePanel({ reference, status, reload, corporate = false }: { reference: string; status: string; reload: () => void; corporate?: boolean }) {
  const me = useMe()
  const [dates, setDates] = useState({ check_in: '', check_out: '' })
  const [rates, setRates] = useState<Record<string, string>>({})
  const [q, setQ] = useState<Quote | null>(null)
  const [accepted, setAccepted] = useState(false)
  const [via, setVia] = useState('VOICE')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  if (status !== 'CONFIRMED' || !can(me, 'booking.change_dates')) return null
  const body = () => ({ ...dates, override_rates: Object.fromEntries(Object.entries(rates).filter(([, v]) => v)) })
  const getQuote = async () => {
    setMsg(null)
    try { setQ(await send<Quote>('POST', `/api/admin/bookings/${reference}/date-change-quote`, body())) }
    catch (e) { setQ(null); setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  const apply = async () => {
    try {
      const r = await send<{ new_total: number; amount_due: number; payment_state: string }>('POST', `/api/admin/bookings/${reference}/date-change`, { ...body(), requested_via: via, policy_accepted: accepted })
      setMsg({ ok: true, text: `Dates changed. New total ${inr(r.new_total)}; amount due ${inr(r.amount_due)} (${r.payment_state.replace(/_/g, ' ')}).` })
      setQ(null)
      reload()
    } catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  return (
    <div className="panel" data-testid="date-change-panel">
      <h2>Change dates (Administrator)</h2>
      <p className="subtitle">New nights are charged from the price list as it stood when the booking was made. Money paid carries over.</p>
      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="dc-message">{msg.text}</div>}
      <div className="row">
        <label className="field"><span className="lbl">New check-in</span><input type="date" data-testid="dc-in" value={dates.check_in} onChange={(e) => setDates({ check_in: e.target.value, check_out: e.target.value ? addDays(e.target.value, 1) : dates.check_out })} /></label>
        {corporate
          ? <label className="field"><span className="lbl">To date</span><input type="date" data-testid="dc-out" value={dates.check_in} readOnly disabled title="A corporate day outing ends the same day" /></label>
          : <label className="field"><span className="lbl">New check-out</span><input type="date" data-testid="dc-out" value={dates.check_out} min={dates.check_in ? addDays(dates.check_in, 1) : undefined} onChange={(e) => setDates({ ...dates, check_out: e.target.value })} /></label>}
        <button className="secondary" data-testid="dc-quote" style={{ marginTop: 18 }} disabled={!dates.check_in || !dates.check_out} onClick={getQuote}>Show the cost</button>
      </div>
      {q && (
        <div data-testid="dc-quote-result" style={{ marginTop: 12 }}>
          {!q.available && <div className="banner bad" data-testid="dc-unavailable">These dates are not available ({q.unavailable.join(', ')}).</div>}
          {q.missing_rates.length > 0 && (
            <div className="banner warn" data-testid="dc-missing">
              <strong>No price was set for these nights in the original price list.</strong> Enter a price for each to continue:
              {q.missing_rates.map((m) => (
                <div className="row" key={m.key} style={{ marginTop: 6 }}>{m.room}, {fmtDate(m.date)}:
                  <input style={{ width: 110 }} data-testid={`dc-rate-${m.date}`} placeholder="₹ per night" value={rates[m.key] ?? ''} onChange={(e) => setRates({ ...rates, [m.key]: e.target.value })} /></div>
              ))}
              <button className="secondary" style={{ marginTop: 8 }} onClick={getQuote}>Recalculate</button>
            </div>
          )}
          <table data-testid="dc-lines"><thead><tr><th>Night</th><th>Item</th><th className="num">Rate</th><th className="num">Tax</th></tr></thead>
            <tbody>{q.lines.map((l, i) => <tr key={i}><td>{fmtDate(l.service_date)}</td><td>{l.description}</td><td className="num">{inr(l.unit_amount)}</td><td className="num">{inr(l.tax_amount)}</td></tr>)}
              {Number(q.fee) > 0 && <tr><td /><td>Date change fee ({q.fee_type.toLowerCase()})</td><td className="num">{inr(q.fee)}</td><td /></tr>}</tbody></table>
          <div className="cards" style={{ marginTop: 10 }}>
            <div className="card"><div className="k">Was</div><div className="v">{inr(q.old.total)}</div><small>{fmtDate(q.old.check_in)} → {fmtDate(q.old.check_out)}</small></div>
            <div className="card"><div className="k">New total</div><div className="v" data-testid="dc-new-total">{inr(q.new_total)}</div><small>{q.new.nights} night(s)</small></div>
            <div className="card"><div className="k">Already paid</div><div className="v">{inr(q.amount_paid)}</div></div>
            <div className="card"><div className="k">{Number(q.difference) >= 0 ? 'To pay' : (Number(q.refund) > 0 ? 'Refund' : 'Retained (no refund)')}</div>
              <div className="v" data-testid="dc-difference">{Number(q.difference) >= 0 ? inr(q.amount_due_after) : inr(Number(q.refund) > 0 ? q.refund : q.retained)}</div></div>
          </div>
          <p className="subtitle">Price list as of {fmtDateTime(q.price_list_as_of)} · change {q.changes_used + 1} of {q.changes_allowed} · latest allowed check-in {q.horizon_limit ? fmtDate(q.horizon_limit) : 'no limit'} (from booking date {fmtDate(q.booked_on)}).</p>
          <div className="banner info">After the change the <strong>current</strong> cancellation policy applies: {q.new_policy.policy_name} — {q.new_policy.tiers.map((t) => `${t.max_hours ? `${t.min_hours}–${t.max_hours} h` : `${t.min_hours}+ h`}: ${Number(t.refund_percentage)}%`).join(', ')}{q.policy_changed ? ' (different from the policy at booking)' : ''}.</div>
          <div className="row">
            <label className="row"><input type="checkbox" data-testid="dc-accepted" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} /> The guest was shown and accepted this policy</label>
            <select value={via} onChange={(e) => setVia(e.target.value)}><option value="VOICE">Requested by phone</option><option value="WHATSAPP">by WhatsApp</option><option value="WEB">on the website</option></select>
            <button data-testid="dc-apply" disabled={!accepted || !q.available || q.missing_rates.length > 0} onClick={apply}>Change the dates</button>
          </div>
        </div>
      )}
    </div>
  )
}

type Amendment = { id: number; amendment_type: string; old_values: Record<string, string>; new_values: Record<string, string>; price_difference: number; fee_amount: number; via: string; created_at: string; by: string | null }

const AMEND: Record<string, string> = { FOOD: 'Meals changed', CONTACT: 'Contact details changed', EARLY_CHECKIN: 'Early check-in granted',
  LATE_CHECKOUT: 'Late check-out granted', GUESTS: 'Guests changed', DATES: 'Dates changed' }
const amendLabel = (t: string) => AMEND[t] ?? (t.charAt(0) + t.slice(1).toLowerCase()).replace(/_/g, ' ')

export function AmendmentList({ items }: { items: Amendment[] }) {
  if (!items?.length) return null
  return (
    <div className="panel" data-testid="amendments">
      <h2>Changes to this booking</h2>
      {/* 23 Dec 2026: only a date change has dates; meals, early check-in and the like show what changed */}
      <table><thead><tr><th>When</th><th>By</th><th>Change</th><th className="num">Fee</th><th className="num">Difference</th><th>Requested via</th></tr></thead>
        <tbody>{items.map((a) => <tr key={a.id}><td>{fmtDateTime(a.created_at)}</td><td>{a.by}</td>
          <td data-testid={`amend-${a.id}`}>{a.old_values?.check_in && a.new_values?.check_in
            ? <>Dates {fmtDate(a.old_values.check_in)} → {fmtDate(a.old_values.check_out)} changed to {fmtDate(a.new_values.check_in)} → {fmtDate(a.new_values.check_out)}</>
            : amendLabel(a.amendment_type)}</td>
          <td className="num">{inr(a.fee_amount)}</td><td className="num">{inr(a.price_difference)}</td><td>{a.via}</td></tr>)}</tbody></table>
    </div>
  )
}

type Policy = { id: number; policy_name: string; effective_from: string; effective_to: string | null; is_active: boolean; tiers: { tier: number; min_hours: string; max_hours: string | null; refund_percentage: string }[] }

export function PoliciesPage() {
  const { data, error, reload } = useApi<Policy[]>('/api/admin/cancellation-policies')
  const [name, setName] = useState('')
  const [from, setFrom] = useState('')
  const [tiers, setTiers] = useState([{ min_hours: '168', max_hours: '', refund_percentage: '100' }, { min_hours: '72', max_hours: '168', refund_percentage: '75' },
    { min_hours: '24', max_hours: '72', refund_percentage: '50' }, { min_hours: '0', max_hours: '24', refund_percentage: '25' }])
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const save = async () => {
    try {
      await send('POST', '/api/admin/cancellation-policies', { policy_name: name, effective_from: from,
        tiers: tiers.map((t) => ({ min_hours: t.min_hours, max_hours: t.max_hours || null, refund_percentage: t.refund_percentage })) })
      setMsg({ ok: true, text: 'Policy saved. Existing bookings keep the policy they were confirmed under.' })
      reload()
    } catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  return (
    <Page title="Cancellation policy" subtitle="Up to 9 tiers by hours before check-in. Tiers must cover all times with no gaps or overlaps. No cancellation after check-in. The advance is never refunded; food is refunded in full.">
      {error && <ErrorPanel error={error} />}
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="policy-message">{msg.text}</div>}
      <div className="panel">
        <table data-testid="policy-table"><thead><tr><th>Policy</th><th>Effective</th><th>Tiers (hours before check-in → refund)</th><th>Status</th></tr></thead>
          <tbody>{data?.map((p) => <tr key={p.id}><td>{p.policy_name}</td><td>{p.effective_from} → {p.effective_to ?? 'open'}</td>
            <td>{p.tiers.map((t) => `${t.max_hours ? `${Number(t.min_hours)}–${Number(t.max_hours)} h` : `${Number(t.min_hours)}+ h`}: ${Number(t.refund_percentage)}%`).join(' · ')}</td><td>{p.is_active ? 'Active' : 'Inactive'}</td></tr>)}</tbody></table>
      </div>
      <div className="panel">
        <h2>New policy version</h2>
        <div className="row"><input placeholder="Policy name" data-testid="pol-name" value={name} onChange={(e) => setName(e.target.value)} />
          <label className="row">From <input type="date" data-testid="pol-from" value={from} onChange={(e) => setFrom(e.target.value)} /></label></div>
        <table style={{ marginTop: 10 }}><thead><tr><th>From hours</th><th>To hours (blank = no limit)</th><th>Refund %</th><th /></tr></thead>
          <tbody>{tiers.map((t, i) => <tr key={i}>
            <td><input style={{ width: 90 }} data-testid={`pol-min-${i}`} value={t.min_hours} onChange={(e) => setTiers(tiers.map((x, j) => j === i ? { ...x, min_hours: e.target.value } : x))} /></td>
            <td><input style={{ width: 90 }} data-testid={`pol-max-${i}`} value={t.max_hours} onChange={(e) => setTiers(tiers.map((x, j) => j === i ? { ...x, max_hours: e.target.value } : x))} /></td>
            <td><input style={{ width: 70 }} data-testid={`pol-pct-${i}`} value={t.refund_percentage} onChange={(e) => setTiers(tiers.map((x, j) => j === i ? { ...x, refund_percentage: e.target.value } : x))} /></td>
            <td><button className="secondary" onClick={() => setTiers(tiers.filter((_, j) => j !== i))}>Remove</button></td></tr>)}</tbody></table>
        <div className="row" style={{ marginTop: 10 }}>
          <button className="secondary" disabled={tiers.length >= 9} onClick={() => setTiers([...tiers, { min_hours: '', max_hours: '', refund_percentage: '' }])}>Add tier</button>
          <button data-testid="pol-save" disabled={!name || !from} onClick={save}>Save policy</button>
        </div>
      </div>
    </Page>
  )
}

type Req = { id: number; request_type: string; status: string; requested_check_in: string | null; requested_check_out: string | null; message: string; created_at: string; booking_reference: string; full_name: string; mobile_e164: string }

export function RequestsPage() {
  const { data, error, reload } = useApi<Req[]>('/api/staff/requests')
  return (
    <Page title="Guest requests" subtitle="Guests ask to cancel or change dates; employees act on the booking (only an Administrator can change dates).">
      {error && <ErrorPanel error={error} />}
      <div className="panel">
        <table data-testid="requests-table"><thead><tr><th>#</th><th>Booking</th><th>Guest</th><th>Request</th><th>Message</th><th>Preferred dates</th><th>Received</th><th /></tr></thead>
          <tbody>{data?.map((r) => <tr key={r.id}><td>{r.id}</td><td><Link to={`/bookings/${r.booking_reference}`}>{r.booking_reference}</Link></td><td>{r.full_name}<br /><small>{r.mobile_e164}</small></td>
            <td>{r.request_type.replace('_', ' ')}</td><td>{r.message}</td><td>{r.requested_check_in ? `${fmtDate(r.requested_check_in)} → ${r.requested_check_out ? fmtDate(r.requested_check_out) : ''}` : '—'}</td>
            <td>{fmtDateTime(r.created_at)}</td><td><button className="secondary" onClick={async () => { await api(`/api/staff/requests/${r.id}/close`, { method: 'POST' }); reload() }}>Done</button></td></tr>)}</tbody></table>
        {data?.length === 0 && <p className="subtitle">No open requests.</p>}
      </div>
    </Page>
  )
}

export function GuestRequestForm({ reference, token }: { reference: string; token: string }) {
  const [type, setType] = useState('CANCEL')
  const [message, setMessage] = useState('')
  const [dates, setDates] = useState({ preferred_check_in: '', preferred_check_out: '' })
  const [done, setDone] = useState('')
  if (done) return <div className="banner ok" data-testid="guest-request-sent">{done}</div>
  return (
    <div className="panel" data-testid="guest-request">
      <h3>Need to cancel or change dates?</h3>
      <p className="subtitle">Send a request and the resort team will contact you. Cancellations and date changes are made by the resort.</p>
      <div className="row">
        <select data-testid="gr-type" value={type} onChange={(e) => setType(e.target.value)}><option value="CANCEL">Cancel my booking</option><option value="DATE_CHANGE">Change my dates</option><option value="OTHER">Something else</option></select>
        {type === 'DATE_CHANGE' && <><input type="date" value={dates.preferred_check_in} onChange={(e) => setDates({ preferred_check_in: e.target.value, preferred_check_out: e.target.value ? addDays(e.target.value, 1) : dates.preferred_check_out })} /><input type="date" value={dates.preferred_check_out} onChange={(e) => setDates({ ...dates, preferred_check_out: e.target.value })} /></>}
      </div>
      <textarea data-testid="gr-message" style={{ minHeight: 70, marginTop: 8 }} placeholder="Your message" value={message} onChange={(e) => setMessage(e.target.value)} />
      <button data-testid="gr-send" disabled={message.trim().length < 3} style={{ marginTop: 8 }} onClick={async () => {
        const r = await api<{ note: string }>(`/api/bookings/${reference}/requests`, { method: 'POST', headers: { 'X-Guest-Token': token },
          body: JSON.stringify({ request_type: type, message, preferred_check_in: dates.preferred_check_in || null, preferred_check_out: dates.preferred_check_out || null }) })
        setDone(`Request sent. ${r.note}`)
      }}>Send request</button>
    </div>
  )
}
