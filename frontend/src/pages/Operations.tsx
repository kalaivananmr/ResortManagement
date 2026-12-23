// Phase 5 screens: front desk (arrivals, in-house, departures, late arrivals), check-in with photo ID and deposit,
// booking operations (early/late, check-out, no-show, guests, contact, ID copies), enquiries and reports.
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, api, authHeaders, isApp, saveBlob, send } from '../api'
import { AgeList, StayForm, defaultStay, fmtDate, stayDates, useRooms, type Stay } from '../booking'
import { ErrorPanel, Page, can, fmtDateTime, inr, useApi, useMe, useScrollIntoView } from '../ui'

const API = import.meta.env.VITE_API_URL ?? 'http://localhost:8010'

type Row = { reference: string; status: string; check_in: string; check_out: string; package_code?: string | null; guest: string; mobile: string; guest_count: number
  amount_due: number; payment_state: string; rooms: string; deposit: string | null; checked_in_at: string | null }
type Desk = { today: string; arrivals: Row[]; in_house: Row[]; departures: Row[]; late_arrivals: { reference: string; guest: string; mobile: string; check_in: string; payment_state: string }[] }

function useMsg() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const show = msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="ops-message">{msg.text}</div>
  const run = async (fn: () => Promise<unknown>, ok: string | ((r: unknown) => string)) => {
    setMsg(null)
    try {
      const r = await fn()
      setMsg({ ok: true, text: typeof ok === 'string' ? ok : ok(r) })
      return r
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
    }
  }
  return { show, run, setMsg }
}

export function FrontDesk() {
  const { data, error, reload } = useApi<Desk>('/api/staff/front-desk')
  const { show, run } = useMsg()
  const table = (rows: Row[], id: string, action?: (r: Row) => React.ReactNode) => (
    <table data-testid={id}><thead><tr><th>Booking</th><th>Guest</th><th>Booked for</th><th>Stay</th><th>Guests</th><th>Payment</th><th className="num">Due</th><th>Deposit</th><th /></tr></thead>
      <tbody>{rows.map((r) => <tr key={r.reference}><td><Link to={`/bookings/${r.reference}`}>{r.reference}</Link><br /><small>{r.status.replace('_', ' ')}</small></td>
        <td>{r.guest}<br /><small>{r.mobile}</small></td><td>{r.rooms}</td><td>{stayDates(r.check_in, r.check_out, r.package_code)}</td><td>{r.guest_count}</td>
        <td>{r.payment_state.replace(/_/g, ' ')}</td><td className="num">{inr(r.amount_due)}</td><td>{r.deposit ?? '—'}</td><td>{action?.(r)}</td></tr>)}</tbody></table>
  )
  if (error) return <ErrorPanel error={error} />
  if (!data) return null
  return (
    <Page title="Front desk" subtitle={`Today, ${fmtDate(data.today)}`}>
      {show}
      <div className="panel"><h2>Arrivals today ({data.arrivals.length})</h2>
        {table(data.arrivals, 'fd-arrivals', (r) => r.status === 'CONFIRMED' && <Link className="btn-link" data-testid={`checkin-${r.reference}`} to={`/bookings/${r.reference}/check-in`}>Check in</Link>)}</div>
      <div className="panel"><h2>Late arrivals (not checked in)</h2>
        <p className="subtitle">Guests who have not arrived some time after check-in time. Mark a no-show only after trying to reach them (D-21: no refund).</p>
        <table data-testid="fd-late"><thead><tr><th>Booking</th><th>Guest</th><th>Check-in</th><th>Payment</th><th /></tr></thead>
          <tbody>{data.late_arrivals.map((r) => <tr key={r.reference}><td><Link to={`/bookings/${r.reference}`}>{r.reference}</Link></td><td>{r.guest}<br /><small>{r.mobile}</small></td>
            <td>{fmtDate(r.check_in)}</td><td>{r.payment_state.replace(/_/g, ' ')}</td>
            <td><button className="secondary" data-testid={`noshow-${r.reference}`} onClick={() => { const reason = window.prompt('Reason for the no-show', 'Guest did not arrive; phone not answered'); if (reason) run(() => send('POST', `/api/staff/bookings/${r.reference}/no-show`, { reason }), `${r.reference} marked as a no-show; the villa released; no refund.`).then(reload) }}>Mark no-show</button></td></tr>)}</tbody></table>
      </div>
      <div className="panel"><h2>In house ({data.in_house.length})</h2>{table(data.in_house, 'fd-inhouse', (r) => <Link className="btn-link" to={`/bookings/${r.reference}`}>Check out…</Link>)}</div>
      <div className="panel"><h2>Departures today ({data.departures.length})</h2>{table(data.departures, 'fd-departures')}</div>
    </Page>
  )
}

type GuestRow = { id: number; type: string; age: number | null; name: string | null; id_type: string | null; id_number: string | null; id_verified_at: string | null }
type Detail = { reference: string; status: string; check_in: string; check_out: string; package?: string | null; guest_rows: GuestRow[]; customer: { name: string }; payment_detail: { amount_due: number; state: string }
  deposit: { status: string; amount: number; method: string } | null; deposit_default: number | null; id_copies_enabled: boolean
  id_copies: { id: number; booking_guest_id: number; purged_at: string | null }[] }
const ID_TYPES = ['AADHAAR', 'PASSPORT', 'DRIVING_LICENCE', 'VOTER_ID', 'PAN', 'OTHER']

export function CheckIn() {
  const { reference } = useParams()
  const nav = useNavigate()
  const { data, error } = useApi<Detail>(`/api/staff/bookings/${reference}`, [reference])
  const [rows, setRows] = useState<Record<number, { name: string; id_type: string; id_number: string; file?: File }>>({})
  const [dep, setDep] = useState({ method: '', reference: '', amount: '' })
  const [exception, setException] = useState('')
  const [needsException, setNeedsException] = useState(false)
  // 23 Dec 2026: one guest's name and photo ID are asked for; more guests are added only if the desk wants to
  const [shown, setShown] = useState(1)
  const { show, setMsg } = useMsg()
  useEffect(() => {
    if (data) setDep((d) => ({ ...d, amount: d.amount || (data.deposit_default ? String(Number(data.deposit_default)) : '') }))
    if (data) setRows(Object.fromEntries(data.guest_rows.map((g, i) => [g.id, { name: g.name ?? (i === 0 ? data.customer.name : ''), id_type: g.id_type ?? (i === 0 ? 'AADHAAR' : ''), id_number: g.id_number ?? '' }])))
    if (data) setShown(Math.max(1, data.guest_rows.reduce((n, g, i) => (g.id_number ? i + 1 : n), 0)))
  }, [data])
  if (error) return <ErrorPanel error={error} />
  if (!data) return null
  const visible = data.guest_rows.slice(0, shown)
  const submit = async () => {
    setMsg(null)
    try {
      for (const g of visible) {
        const f = rows[g.id]?.file
        if (f) {
          const fd = new FormData()
          fd.append('file', f)
          const r = await fetch(`${API}/api/staff/bookings/${reference}/guests/${g.id}/id-copy`, { method: 'POST', body: fd, headers: await authHeaders() })
          if (!r.ok) throw new ApiError(r.status, (await r.json()).detail)
        }
      }
      await send('POST', `/api/staff/bookings/${reference}/check-in`, {
        guests: visible.map((g) => ({ guest_id: g.id, name: rows[g.id]?.name || null, id_type: rows[g.id]?.id_type || null, id_number: rows[g.id]?.id_number || null })),
        deposit: dep.method && !data.deposit ? { method: dep.method, reference: dep.reference || null, amount: dep.amount || null } : null, balance_exception_reason: exception || null })
      nav(`/bookings/${reference}?checkedin=1`)
    } catch (e) {
      const ae = e as ApiError
      if (ae.status === 409 && ae.message.includes('due before check-in')) setNeedsException(true)
      setMsg({ ok: false, text: `${ae.status}: ${ae.message}` })
    }
  }
  return (
    <Page title={`Check in ${data.reference}`} subtitle={`${data.customer.name} · ${stayDates(data.check_in, data.check_out, data.package)}. Enter the guest's name and a valid government photo ID; add another guest only if needed.`}>
      {show}
      <div className="panel">
        <table data-testid="checkin-guests"><thead><tr><th>Name</th><th>Photo ID type</th><th>ID number</th><th>Photo of the ID (stored encrypted, deleted automatically)</th><th /></tr></thead>
          <tbody>{visible.map((g, i) => <tr key={g.id}>
            <td><input data-testid={`ci-name-${i}`} value={rows[g.id]?.name ?? ''} onChange={(e) => setRows({ ...rows, [g.id]: { ...rows[g.id], name: e.target.value } })} /></td>
            <td><select data-testid={`ci-idtype-${i}`} value={rows[g.id]?.id_type ?? ''} onChange={(e) => setRows({ ...rows, [g.id]: { ...rows[g.id], id_type: e.target.value } })}><option value="">—</option>{ID_TYPES.map((t) => <option key={t}>{t}</option>)}</select></td>
            <td><input data-testid={`ci-idnum-${i}`} value={rows[g.id]?.id_number ?? ''} onChange={(e) => setRows({ ...rows, [g.id]: { ...rows[g.id], id_number: e.target.value } })} /></td>
            <td>{!data.id_copies_enabled ? <small data-testid={`ci-copy-off-${i}`}>Off: set "keep ID copies (days)" in Resort configuration</small> : rows[g.id]?.file ? (
              <span className="row"><small data-testid={`ci-file-name-${i}`}>{rows[g.id]?.file?.name}</small>
                <button type="button" className="secondary" data-testid={`ci-file-remove-${i}`} onClick={() => setRows({ ...rows, [g.id]: { ...rows[g.id], file: undefined } })}>Remove</button></span>
            ) : (
              <span className="row">
                {data.id_copies.some((c) => c.booking_guest_id === g.id && !c.purged_at) && <small>stored ✓</small>}
                <label className="btn-link secondary" style={{ cursor: 'pointer' }}>Take photo
                  <input type="file" hidden data-testid={`ci-camera-${i}`} accept="image/*" capture="environment" onChange={(e) => setRows({ ...rows, [g.id]: { ...rows[g.id], file: e.target.files?.[0] } })} /></label>
                <label className="btn-link secondary" style={{ cursor: 'pointer' }}>Choose file
                  <input type="file" hidden data-testid={`ci-file-${i}`} accept="image/png,image/jpeg,application/pdf" onChange={(e) => setRows({ ...rows, [g.id]: { ...rows[g.id], file: e.target.files?.[0] } })} /></label>
              </span>
            )}</td>
            <td>{i > 0 && i === shown - 1 && <button type="button" className="secondary" data-testid={`ci-row-remove-${i}`}
              onClick={() => { setRows({ ...rows, [g.id]: { name: '', id_type: '', id_number: '' } }); setShown(shown - 1) }}>Remove guest</button>}</td></tr>)}</tbody></table>
        {shown < data.guest_rows.length && <button type="button" className="secondary" style={{ marginTop: 8 }} data-testid="ci-add" onClick={() => setShown(shown + 1)}>+ Add another guest</button>}
        <h3>Security deposit</h3>
        {data.deposit ? <p data-testid="ci-dep-taken">Already taken: {inr(data.deposit.amount)} ({data.deposit.method}).</p> : (
        <div className="row"><select data-testid="ci-dep-method" value={dep.method} onChange={(e) => setDep({ ...dep, method: e.target.value })}>
            <option value="">No deposit</option><option value="CASH">Cash</option><option value="UPI">UPI</option></select>
          {dep.method && <input data-testid="ci-dep-amount" style={{ width: 110 }} inputMode="decimal" placeholder="Deposit ₹" value={dep.amount} onChange={(e) => setDep({ ...dep, amount: e.target.value.replace(/[^0-9.]/g, '') })} />}
          {dep.method === 'UPI' && <input placeholder="UPI reference" data-testid="ci-dep-ref" value={dep.reference} onChange={(e) => setDep({ ...dep, reference: e.target.value })} />}
          <small>Optional (D-23). Refunded after check-out in cash or by UPI.</small></div>)}
        {needsException && <div className="row" style={{ marginTop: 10 }}><strong>Manager exception:</strong>
          <input style={{ flex: 1 }} data-testid="ci-exception" placeholder="Reason to allow check-in with the balance unpaid (Administrator only)" value={exception} onChange={(e) => setException(e.target.value)} /></div>}
        <button style={{ marginTop: 14 }} data-testid="ci-submit" onClick={submit}>Check in</button>
      </div>
    </Page>
  )
}

type OpsDetail = { reference: string; status: string; guests: { adults: number; children: number }; customer: { name: string }
  deposit: { amount: number; method: string; status: string; deduction: number; deduction_reason: string | null; collected_stage: string; refund_method: string | null; refund_reference: string | null } | null
  deposit_default: number | null; booking_source: string | null
  guest_rows: GuestRow[]; id_copies: { id: number; booking_guest_id: number; uploaded_at: string; delete_after: string; purged_at: string | null }[]
  checked_in_at: string | null; checked_out_at: string | null }

export function OperationsPanel({ d, reload }: { d: OpsDetail; reload: () => void }) {
  const me = useMe()
  const { show, run } = useMsg()
  const [ded, setDed] = useState({ amount: '', reason: '', method: '', reference: '' })
  const [newDep, setNewDep] = useState({ amount: d.deposit_default ? String(Number(d.deposit_default)) : '', method: 'CASH', reference: '' })
  const [g, setG] = useState<{ adults: string; ages: number[] }>({ adults: String(d.guests.adults), ages: [] })
  const [contact, setContact] = useState({ name: d.customer.name, email: '' })
  const [copyUrl, setCopyUrl] = useState('')
  if (!can(me, 'booking.check_in_out')) return null
  const openCopy = async (id: number) => {
    const r = await fetch(`${API}/api/staff/id-copies/${id}`, { headers: await authHeaders() })
    if (!r.ok) return run(async () => { throw new ApiError(r.status, (await r.json()).detail) }, '')
    const url = URL.createObjectURL(await r.blob())
    if (isApp()) setCopyUrl(url)            // the phone apps cannot open a new window: shown here instead
    else window.open(url, '_blank')
  }
  return (
    <div className="panel" data-testid="ops-panel">
      <h2>Front desk</h2>
      {show}
      <div className="row">
        {d.status === 'CONFIRMED' && <Link className="btn-link" data-testid="go-checkin" to={`/bookings/${d.reference}/check-in`}>Check in</Link>}
        {d.status === 'CONFIRMED' && <button className="secondary" data-testid="early-checkin" onClick={() => run(() => send('POST', `/api/staff/bookings/${d.reference}/early-check-in`, {}), (r) => `Early check-in granted; charge ${inr((r as { charge: number }).charge)} added.`).then(reload)}>Grant early check-in</button>}
        {['CONFIRMED', 'CHECKED_IN'].includes(d.status) && <button className="secondary" data-testid="late-checkout" onClick={() => run(() => send('POST', `/api/staff/bookings/${d.reference}/late-check-out`, {}), (r) => `Late check-out granted; charge ${inr((r as { charge: number }).charge)} added.`).then(reload)}>Grant late check-out</button>}
      </div>
      {d.checked_in_at && <p className="subtitle">Checked in {fmtDateTime(d.checked_in_at)}{d.checked_out_at ? ` · checked out ${fmtDateTime(d.checked_out_at)}` : ''}</p>}
      {d.deposit && <p data-testid="ops-deposit">Security deposit {inr(d.deposit.amount)} ({d.deposit.method}, taken at {d.deposit.collected_stage === 'BOOKING' ? 'booking' : 'check-in'}): {d.deposit.status === 'RETURNED' ? 'REFUNDED' : d.deposit.status}{Number(d.deposit.deduction) > 0 ? `, ${inr(d.deposit.deduction)} kept: ${d.deposit.deduction_reason}` : ''}{d.deposit.refund_method ? ` · refunded by ${d.deposit.refund_method}${d.deposit.refund_reference ? ` (${d.deposit.refund_reference})` : ''}` : ''}</p>}
      {!d.deposit && ['PENDING_PAYMENT', 'CONFIRMED', 'CHECKED_IN'].includes(d.status) && (
        <div className="row" style={{ marginTop: 8 }} data-testid="dep-collect">
          <strong>Security deposit:</strong>
          <input style={{ width: 110 }} data-testid="dep-collect-amount" inputMode="decimal" placeholder="Deposit ₹" value={newDep.amount} onChange={(e) => setNewDep({ ...newDep, amount: e.target.value.replace(/[^0-9.]/g, '') })} />
          <select data-testid="dep-collect-method" value={newDep.method} onChange={(e) => setNewDep({ ...newDep, method: e.target.value })}><option value="CASH">Cash</option><option value="UPI">UPI</option></select>
          {newDep.method === 'UPI' && <input data-testid="dep-collect-ref" placeholder="UPI reference" value={newDep.reference} onChange={(e) => setNewDep({ ...newDep, reference: e.target.value })} />}
          <button className="secondary" data-testid="dep-collect-save" onClick={() => run(() => send('POST', `/api/staff/bookings/${d.reference}/deposit`, { amount: newDep.amount, method: newDep.method, reference: newDep.reference || null }), 'Security deposit recorded.').then(reload)}>Take deposit</button>
        </div>
      )}
      {d.deposit?.status === 'HELD' && ['CHECKED_OUT', 'CANCELLED', 'EXPIRED', 'NO_SHOW'].includes(d.status) && (
        <div className="row" style={{ marginTop: 8 }} data-testid="dep-refund">
          <strong>Refund deposit:</strong>
          <input style={{ width: 110 }} data-testid="dep-refund-deduction" placeholder="Deduction ₹" value={ded.amount} onChange={(e) => setDed({ ...ded, amount: e.target.value })} />
          <input style={{ width: 200 }} placeholder="Reason for deduction" value={ded.reason} onChange={(e) => setDed({ ...ded, reason: e.target.value })} />
          <select data-testid="dep-refund-method" value={ded.method} onChange={(e) => setDed({ ...ded, method: e.target.value })}><option value="">Refund by…</option><option value="CASH">Cash</option><option value="UPI">UPI</option></select>
          {ded.method === 'UPI' && <input data-testid="dep-refund-ref" placeholder="UPI reference" value={ded.reference} onChange={(e) => setDed({ ...ded, reference: e.target.value })} />}
          <button data-testid="dep-refund-save" onClick={() => run(() => send('POST', `/api/staff/bookings/${d.reference}/deposit/refund`, { deduction: ded.amount || '0', deduction_reason: ded.reason || null, method: ded.method, reference: ded.reference || null }),
            (r) => `Deposit refunded: ${inr((r as { refunded: number }).refunded)}.`).then(reload)}>Refund deposit</button>
        </div>
      )}
      {d.guest_rows.some((x) => x.id_number) && (
        <table data-testid="ops-ids"><thead><tr><th>Guest</th><th>Photo ID</th><th>Copy</th></tr></thead>
          <tbody>{d.guest_rows.map((x) => { const c = d.id_copies.find((k) => k.booking_guest_id === x.id)
            return <tr key={x.id}><td>{x.name}</td><td>{x.id_type} {x.id_number}</td><td>{c ? (c.purged_at ? 'deleted (retention ended)' : <><button className="secondary" onClick={() => openCopy(c.id)}>View</button> <small>deleted after {fmtDate(c.delete_after.slice(0, 10))}</small></>) : '—'}</td></tr> })}</tbody></table>
      )}
      {copyUrl && <div data-testid="id-copy-view" style={{ marginTop: 8 }}><button className="secondary" onClick={() => setCopyUrl('')}>Close photo ID</button><br /><img src={copyUrl} alt="Photo ID copy" style={{ maxWidth: '100%' }} /></div>}
      {d.status === 'CHECKED_IN' && (
        <div className="row" style={{ marginTop: 12 }}>
          <strong>Check out:</strong>
          {d.deposit?.status === 'HELD' && <><input style={{ width: 110 }} data-testid="co-deduction" placeholder="Deduction ₹" value={ded.amount} onChange={(e) => setDed({ ...ded, amount: e.target.value })} />
            <input style={{ width: 220 }} data-testid="co-reason" placeholder="Reason for deduction" value={ded.reason} onChange={(e) => setDed({ ...ded, reason: e.target.value })} />
            <select data-testid="co-refund-method" value={ded.method} onChange={(e) => setDed({ ...ded, method: e.target.value })}><option value="">Refund deposit later</option><option value="CASH">Refund now in cash</option><option value="UPI">Refund now by UPI</option></select>
            {ded.method === 'UPI' && <input data-testid="co-refund-ref" placeholder="UPI reference" value={ded.reference} onChange={(e) => setDed({ ...ded, reference: e.target.value })} />}</>}
          <button data-testid="check-out" onClick={() => run(() => send('POST', `/api/staff/bookings/${d.reference}/check-out`, { deposit_deduction: ded.amount || '0', deduction_reason: ded.reason || null, deposit_refund_method: ded.method || null, deposit_refund_reference: ded.reference || null }),
            (r) => { const o = r as { payment_state: string; deposit_returned: number | null; deposit_held: boolean; invoice: string | null; invoice_note: string | null }
              return `Checked out. ${o.deposit_returned !== null ? `Deposit refunded ${inr(o.deposit_returned)}. ` : o.deposit_held ? 'Deposit still held: refund it below. ' : ''}${o.invoice ? `Tax invoice ${o.invoice} issued. ` : `Invoice not issued: ${o.invoice_note}. `}Payment: ${o.payment_state.replace(/_/g, ' ')}.` }).then(reload)}>Check out</button>
        </div>
      )}
      {d.status === 'CONFIRMED' && can(me, 'booking.amend') && (
        <details style={{ marginTop: 12 }}><summary>Change guests or contact details</summary>
          <div className="row" style={{ marginTop: 8 }}>Adults <input style={{ width: 70 }} data-testid="cg-adults" value={g.adults} onChange={(e) => setG({ ...g, adults: e.target.value })} />
            Children's ages <AgeList value={g.ages} onChange={(ages) => setG({ ...g, ages })} testPrefix="cg-age" noun="Child" addLabel="+ Add child" />
            <button className="secondary" data-testid="cg-save" onClick={() => run(() => send('POST', `/api/staff/bookings/${d.reference}/guests`, { adults: Number(g.adults), child_ages: g.ages }),
              (r) => `Guests changed; price difference ${inr((r as { difference: number }).difference)}.`).then(reload)}>Save guests</button></div>
          <div className="row" style={{ marginTop: 8 }}>Name <input value={contact.name} onChange={(e) => setContact({ ...contact, name: e.target.value })} /> Email <input value={contact.email} onChange={(e) => setContact({ ...contact, email: e.target.value })} />
            <button className="secondary" onClick={() => run(() => send('POST', `/api/staff/bookings/${d.reference}/contact`, { full_name: contact.name, email: contact.email || null }), 'Contact details updated (no change to the price).').then(reload)}>Save contact</button></div>
        </details>
      )}
    </div>
  )
}

type Enquiry = { id: number; channel: string; status: string; check_in: string | null; check_out: string | null; adults: number | null; food_requirements: string | null
  availability_result: string | null; quoted_total: number | null; follow_up_at: string | null; remarks: string | null; created_at: string; full_name: string; mobile: string
  assigned_to: string | null; booking_reference: string | null; room_ids: number[]; whole_resort: boolean; child_ages: number[]; package: 'CORPORATE' | null }

export function Enquiries() {
  const rooms = useRooms()
  const [status, setStatus] = useState('')
  const { data, error, reload } = useApi<Enquiry[]>(`/api/staff/enquiries${status ? `?status=${status}` : ''}`, [status])
  const [stay, setStay] = useState<Stay>(defaultStay())
  const [f, setF] = useState({ full_name: '', mobile: '', channel: 'VOICE', food_requirements: '', follow_up_at: '', remarks: '' })
  const { show, run } = useMsg()
  const nav = useNavigate()
  return (
    <Page title="Enquiries" subtitle="Phone, WhatsApp and walk-in enquiries. The availability and price come from the same engines as the website (A11).">
      {show}
      <div className="panel">
        <h2>New enquiry</h2>
        <div className="grid">
          <label className="field"><span className="lbl">Name</span><input data-testid="enq-name" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></label>
          <label className="field"><span className="lbl">Mobile</span><input data-testid="enq-mobile" value={f.mobile} onChange={(e) => setF({ ...f, mobile: e.target.value })} /></label>
          <label className="field"><span className="lbl">Channel</span><select value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })}><option value="VOICE">Phone</option><option value="WHATSAPP">WhatsApp</option><option value="WALK_IN">Walk-in</option></select></label>
          <label className="field"><span className="lbl">Follow up on</span><input type="datetime-local" value={f.follow_up_at} onChange={(e) => setF({ ...f, follow_up_at: e.target.value })} /></label>
        </div>
        <StayForm staff value={stay} onChange={setStay} rooms={rooms} />
        <div className="grid" style={{ marginTop: 10 }}>
          <label className="field"><span className="lbl">Food requirements</span><input data-testid="enq-food" value={f.food_requirements} onChange={(e) => setF({ ...f, food_requirements: e.target.value })} /></label>
          <label className="field"><span className="lbl">Remarks</span><input data-testid="enq-remarks" value={f.remarks} onChange={(e) => setF({ ...f, remarks: e.target.value })} /></label>
        </div>
        <button style={{ marginTop: 12 }} data-testid="enq-save" onClick={() => run(() => send('POST', '/api/staff/enquiries', { ...f, ...stay, follow_up_at: f.follow_up_at ? new Date(f.follow_up_at).toISOString() : null, food_requirements: f.food_requirements || null, remarks: f.remarks || null }),
          (r) => { const e = r as Enquiry; return `Enquiry #${e.id} saved: ${e.availability_result}${e.quoted_total ? `, quoted ${inr(e.quoted_total)}` : ''}.` }).then(reload)}>Save enquiry and check price</button>
      </div>
      <div className="row" style={{ marginBottom: 10 }}>Status <select data-testid="enq-filter" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All</option>{['OPEN', 'QUOTED', 'FOLLOW_UP', 'CONVERTED', 'LOST', 'CLOSED'].map((s) => <option key={s}>{s}</option>)}</select></div>
      {error && <ErrorPanel error={error} />}
      <div className="panel">
        <table data-testid="enq-table"><thead><tr><th>#</th><th>Guest</th><th>Channel</th><th>Type</th><th>Dates</th><th>Availability / quote</th><th>Food</th><th>Follow-up</th><th>Assigned</th><th>Status</th><th /></tr></thead>
          <tbody>{data?.map((e) => <tr key={e.id}><td>{e.id}</td><td>{e.full_name}<br /><small>{e.mobile}</small></td><td>{e.channel}</td>
            <td data-testid={`enq-type-${e.id}`}>{e.package === 'CORPORATE' ? <span className="badge brand">Corporate day outing</span> : 'Whole villa stay'}</td>
            <td>{e.check_in ? (e.package === 'CORPORATE' ? `${fmtDate(e.check_in)} · ${e.adults ?? '?'} persons` : `${fmtDate(e.check_in)} → ${fmtDate(e.check_out!)}`) : '—'}</td><td>{e.availability_result}{e.quoted_total ? <><br /><strong>{inr(e.quoted_total)}</strong></> : null}</td>
            <td>{e.food_requirements}</td><td>{e.follow_up_at ? fmtDateTime(e.follow_up_at) : '—'}</td><td>{e.assigned_to}</td>
            <td><select value={e.status} data-testid={`enq-status-${e.id}`} onChange={(ev) => run(() => send('PATCH', `/api/staff/enquiries/${e.id}`, { status: ev.target.value }), 'Status updated.').then(reload)}>{['OPEN', 'QUOTED', 'FOLLOW_UP', 'CONVERTED', 'LOST', 'CLOSED'].map((s) => <option key={s}>{s}</option>)}</select></td>
            <td>{e.booking_reference ? <Link to={`/bookings/${e.booking_reference}`}>{e.booking_reference}</Link> : e.check_in && <button className="secondary" data-testid={`enq-book-${e.id}`} onClick={() => nav(`/new-booking?enquiry=${e.id}`)}>Make booking</button>}</td></tr>)}</tbody></table>
      </div>
    </Page>
  )
}

type ReportList = { code: string; title: string; allowed: boolean }[]
type Report = { title: string; columns: string[]; rows: (string | number | null)[][]; totals?: Record<string, unknown> & { taxable?: number; tax?: number; total?: number; by_rate?: { tax_name: string; rate: number; taxable: number; tax: number }[] } }
const totalsText = (t: Record<string, unknown>) => Object.entries(t).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${Array.isArray(v) ? v.map((x) => Object.values(x as object).join(' ')).join(', ') || '—' : String(v)}`).join(' · ')

export function Reports() {
  const list = useApi<ReportList>('/api/reports')
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
  const [code, setCode] = useState('arrivals-departures')
  const [range, setRange] = useState({ start: today, end: today })
  const [rep, setRep] = useState<Report | null>(null)
  const { show, run } = useMsg()
  const download = async () => {
    const r = await fetch(`${API}/api/reports/${code}?start=${range.start}&end=${range.end}&format=csv`, { headers: await authHeaders() })
    await saveBlob(await r.blob(), `${code}_${range.start}_${range.end}.csv`)
  }
  return (
    <Page title="Reports" subtitle="Export any report as CSV for a spreadsheet. Money reports are for Accounts and the Administrator.">
      {show}
      <div className="row" style={{ marginBottom: 12 }}>
        <select data-testid="rep-code" value={code} onChange={(e) => { setCode(e.target.value); setRep(null) }}>{list.data?.filter((r) => r.allowed).map((r) => <option key={r.code} value={r.code}>{r.title}</option>)}</select>
        <input type="date" data-testid="rep-start" value={range.start} onChange={(e) => setRange({ ...range, start: e.target.value })} />
        <input type="date" data-testid="rep-end" value={range.end} onChange={(e) => setRange({ ...range, end: e.target.value })} />
        <button data-testid="rep-run" onClick={() => run(async () => setRep(await api<Report>(`/api/reports/${code}?start=${range.start}&end=${range.end}`)), 'Report ready.')}>Run</button>
        {rep && <button className="secondary" data-testid="rep-csv" onClick={download}>Download CSV</button>}
      </div>
      {rep && (
        <div className="panel"><h2>{rep.title}</h2>
          <table data-testid="rep-table"><thead><tr>{rep.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>{rep.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{v === null ? '' : String(v)}</td>)}</tr>)}</tbody></table>
          {rep.rows.length === 0 && <p className="subtitle">No rows for these dates.</p>}
          {rep.totals && (rep.totals.by_rate
            ? <p data-testid="rep-totals"><strong>Totals:</strong> taxable {inr(rep.totals.taxable)}, tax {inr(rep.totals.tax)}, total {inr(rep.totals.total)}. {rep.totals.by_rate.map((b) => `${b.tax_name} @ ${Number(b.rate)}%: ${inr(b.tax)} on ${inr(b.taxable)}`).join('; ')}</p>
            : <p data-testid="rep-totals"><strong>Totals:</strong> {totalsText(rep.totals)}</p>)}
        </div>
      )}
    </Page>
  )
}
