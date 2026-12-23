// Staff payment screens (Phase 3): booking payment panel, payment links, offline-payment verification,
// refund approvals, reconciliation, and printable receipts / tax invoices / credit notes.
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, BASE, api, authHeaders, printPage, send } from '../api'
import { openWhatsApp } from '../share'
import { fmtDate, stayDates } from '../booking'
import { ErrorPanel, Page, can, fmtDateTime, inr, useApi, useMe, useScrollIntoView } from '../ui'

export type PaymentDetail = {
  state: string; total: number; amount_paid: number; amount_refunded: number; amount_due: number; next_due_at: string | null
  payments: { id: number; receipt: string | null; kind: string; amount: number; status: string; method: string | null; offline: boolean
    reference: string | null; failure_reason: string | null; created_at: string; verified_at: string | null }[]
  refunds: { id: number; payment_id: number; amount: number; status: string; type: string; reason: string; created_at: string }[]
  schedule: { component: string; due_at: string; amount_due: number; amount_paid: number; status: string }[]
  links: { id: number; amount: number; status: string; url: string; expires_at: string; whatsapp: boolean; email: boolean }[]
  history: { old: string | null; new: string; amount_paid: number; amount_due: number; source: string; ref: string | null; at: string }[]
}
export type Doc = { id: number; type: string; number: string; issued_at: string; total_amount: number; printed_count: number }

export const stateBadge = (s: string) => <span className={`badge ps-${s}`} data-testid="payment-state">{s.replace(/_/g, ' ')}</span>

export function PaymentPanel({ reference, status, pd, docs, checkOut, reload }: {
  reference: string; status: string; pd: PaymentDetail; docs: Doc[]; checkOut: string; reload: () => void
}) {
  const me = useMe()
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const msgRef = useScrollIntoView<HTMLDivElement>(msg?.text)
  const [off, setOff] = useState({ amount: '', method: 'UPI', reference: '' })
  const [rf, setRf] = useState({ payment_id: '', amount: '', reason: '' })
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null)
    try {
      await fn()
      setMsg({ ok: true, text: ok })
      reload()
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
    }
  }
  const confirmed = status === 'CONFIRMED'
  // 10 Dec 2026: the balance and the food bill are also collected at the desk while the guest is staying,
  // and the bill (tax invoice) is made at check-out.
  const staying = confirmed || status === 'CHECKED_IN'
  const billable = staying || status === 'CHECKED_OUT'
  const invoiced = docs.some((d) => d.type === 'INVOICE')
  return (
    <div className="panel" data-testid="payment-panel">
      <h2>Payments</h2>
      {msg && <div ref={msgRef} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="payment-message">{msg.text}</div>}
      <div className="cards">
        <div className="card"><div className="k">Payment state</div><div className="v">{stateBadge(pd.state)}</div></div>
        <div className="card"><div className="k">Paid</div><div className="v" data-testid="pd-paid">{inr(pd.amount_paid)}</div></div>
        <div className="card"><div className="k">Refunded</div><div className="v">{inr(pd.amount_refunded)}</div></div>
        <div className="card"><div className="k">Due</div><div className="v" data-testid="pd-due">{inr(pd.amount_due)}</div>{pd.next_due_at && <small>by {fmtDateTime(pd.next_due_at)}</small>}</div>
      </div>
      {pd.schedule.length > 0 && (
        <table data-testid="pd-schedule" style={{ marginBottom: 14 }}>
          <thead><tr><th>Schedule</th><th>Due</th><th className="num">Amount</th><th className="num">Paid</th><th>Status</th></tr></thead>
          <tbody>{pd.schedule.map((s) => <tr key={s.component}><td>{s.component}</td><td>{fmtDateTime(s.due_at)}</td><td className="num">{inr(s.amount_due)}</td><td className="num">{inr(s.amount_paid)}</td><td>{s.status}</td></tr>)}</tbody>
        </table>
      )}
      <table data-testid="pd-payments">
        <thead><tr><th>#</th><th>For</th><th>Method</th><th>Reference</th><th className="num">Amount</th><th>Status</th><th>Receipt</th></tr></thead>
        <tbody>{pd.payments.map((p) => (
          <tr key={p.id}><td>{p.id}</td><td>{p.kind}{p.offline ? ' (at resort)' : ''}</td><td>{p.method ?? '—'}</td><td className="mono">{p.reference ?? '—'}</td>
            <td className="num">{inr(p.amount)}</td><td>{p.status}{p.failure_reason ? <small><br />{p.failure_reason}</small> : null}</td>
            <td>{p.receipt ? <Link to={`/bookings/${reference}/receipts/${p.id}`}>{p.receipt}</Link> : '—'}</td></tr>
        ))}</tbody>
      </table>
      {pd.refunds.length > 0 && (
        <table data-testid="pd-refunds" style={{ marginTop: 12 }}>
          <thead><tr><th>Refund</th><th>Type</th><th>Reason</th><th className="num">Amount</th><th>Status</th></tr></thead>
          <tbody>{pd.refunds.map((r) => <tr key={r.id}><td>#{r.id} of payment {r.payment_id}</td><td>{r.type}</td><td>{r.reason}</td><td className="num">{inr(r.amount)}</td><td>{r.status}</td></tr>)}</tbody>
        </table>
      )}
      {pd.links.length > 0 && (
        <table data-testid="pd-links" style={{ marginTop: 12 }}>
          <thead><tr><th>Payment link</th><th>Sent by</th><th className="num">Amount</th><th>Expires</th><th>Status</th></tr></thead>
          <tbody>{pd.links.map((l) => <tr key={l.id}><td className="mono"><a href={l.url} target="_blank" rel="noreferrer">{l.url.split('/').pop()}</a></td>
            <td>{[l.whatsapp && 'WhatsApp', l.email && 'email'].filter(Boolean).join(' + ')}</td><td className="num">{inr(l.amount)}</td><td>{fmtDateTime(l.expires_at)}</td><td>{l.status}</td></tr>)}</tbody>
        </table>
      )}

      {staying && Number(pd.amount_due) > 0 && (
        <div className="action-row">
          {confirmed && can(me, 'payment_link.manage') && (
            <button className="secondary" data-testid="send-balance-link"
              onClick={() => run(() => send('POST', `/api/staff/bookings/${reference}/payment-link`, { send_whatsapp: true, send_email: false }), 'Balance payment link sent by WhatsApp.')}>
              Send balance link (WhatsApp)
            </button>
          )}
          {can(me, 'payment.record_offline') && (
            <div className="row">
              <strong>Balance paid at the resort:</strong>
              <input style={{ width: 110 }} data-testid="off-amount" placeholder={String(pd.amount_due)} value={off.amount} onChange={(e) => setOff({ ...off, amount: e.target.value })} />
              <select data-testid="off-method" value={off.method} onChange={(e) => setOff({ ...off, method: e.target.value })}><option>UPI</option><option>CASH</option></select>
              <input style={{ width: 170 }} data-testid="off-ref" placeholder="UPI transaction ref" value={off.reference} onChange={(e) => setOff({ ...off, reference: e.target.value })} />
              <button className="secondary" data-testid="off-record"
                onClick={() => run(() => send('POST', `/api/staff/bookings/${reference}/offline-payments`, { amount: off.amount || String(pd.amount_due), method: off.method, reference: off.reference || null }),
                  'Recorded. A second person must verify it before it counts (Offline payments page).')}>Record</button>
            </div>
          )}
        </div>
      )}
      <h3>Tax invoice and credit notes</h3>
      <table data-testid="pd-documents">
        <thead><tr><th>Document</th><th>Number</th><th>Issued</th><th className="num">Total</th><th>Prints</th><th /></tr></thead>
        <tbody>{docs.map((d) => <tr key={d.id}><td>{d.type === 'INVOICE' ? 'Tax invoice' : 'Credit note'}</td><td className="mono">{d.number}</td><td>{fmtDateTime(d.issued_at)}</td>
          <td className="num">{inr(d.total_amount)}</td><td>{d.printed_count}</td><td><Link data-testid={`print-${d.number}`} to={`/documents/${d.id}/print`}>{d.printed_count ? 'Reprint (duplicate)' : 'Print'}</Link></td></tr>)}</tbody>
      </table>
      {billable && !invoiced && can(me, 'invoice.issue') && (
        <button style={{ marginTop: 10 }} data-testid="issue-invoice"
          onClick={() => run(() => send('POST', `/api/staff/bookings/${reference}/invoice`, {}), 'Tax invoice issued.')}>
          Issue tax invoice (at check-out, {fmtDate(checkOut)})
        </button>
      )}
      {can(me, 'refund.process') && pd.payments.some((p) => p.status === 'SUCCESS' || p.status === 'PARTIALLY_REFUNDED') && (
        <div className="row" style={{ marginTop: 14 }}>
          <strong>Request a refund:</strong>
          <select data-testid="rf-payment" value={rf.payment_id} onChange={(e) => setRf({ ...rf, payment_id: e.target.value })}>
            <option value="">payment…</option>
            {pd.payments.filter((p) => p.status === 'SUCCESS' || p.status === 'PARTIALLY_REFUNDED').map((p) => <option key={p.id} value={p.id}>#{p.id} {p.kind} {inr(p.amount)}</option>)}
          </select>
          <input style={{ width: 100 }} data-testid="rf-amount" placeholder="Amount" value={rf.amount} onChange={(e) => setRf({ ...rf, amount: e.target.value })} />
          <input style={{ width: 240 }} data-testid="rf-reason" placeholder="Reason" value={rf.reason} onChange={(e) => setRf({ ...rf, reason: e.target.value })} />
          <button className="secondary" data-testid="rf-request" disabled={!rf.payment_id}
            onClick={() => run(() => send('POST', `/api/staff/bookings/${reference}/refunds`, { ...rf, payment_id: Number(rf.payment_id) }), 'Refund requested. It waits for Administrator approval.')}>Request</button>
        </div>
      )}
      <details style={{ marginTop: 14 }}>
        <summary>Payment state history</summary>
        <ul data-testid="pd-history">{pd.history.map((h, i) => <li key={i}>{fmtDateTime(h.at)}: {h.old ?? '—'} → {h.new} (paid {inr(h.amount_paid)}, due {inr(h.amount_due)}; {h.source}{h.ref ? ` ${h.ref}` : ''})</li>)}</ul>
      </details>
    </div>
  )
}

type OpenLink = { id: number; booking_reference: string; full_name: string; mobile_e164: string; amount: number; expires_at: string; short_url: string; sent_via_whatsapp: boolean; sent_via_email: boolean; created_by: string }

export function PaymentLinks() {
  const { data, error, reload } = useApi<OpenLink[]>('/api/staff/payment-links')
  const [msg, setMsg] = useState('')
  return (
    <Page title="Open payment links" subtitle="Each link holds its dates until it expires (A6.5). Cancel a link to release the dates.">
      {msg && <div className="banner ok" data-testid="links-message">{msg}</div>}
      {error && <ErrorPanel error={error} />}
      <div className="panel">
        <table data-testid="links-table">
          <thead><tr><th>Booking</th><th>Guest</th><th className="num">Amount</th><th>Sent by</th><th>Expires</th><th>Link</th><th>Created by</th><th /></tr></thead>
          <tbody>{data?.map((l) => (
            <tr key={l.id}><td><Link to={`/bookings/${l.booking_reference}`}>{l.booking_reference}</Link></td><td>{l.full_name}<br /><small>{l.mobile_e164}</small></td>
              <td className="num">{inr(l.amount)}</td><td>{[l.sent_via_whatsapp && 'WhatsApp', l.sent_via_email && 'email'].filter(Boolean).join(' + ')}</td>
              <td>{fmtDateTime(l.expires_at)}</td><td className="mono"><a href={l.short_url} target="_blank" rel="noreferrer" data-testid={`link-url-${l.booking_reference}`}>open</a></td><td>{l.created_by}</td>
              <td><button className="secondary" data-testid={`cancel-link-${l.booking_reference}`} onClick={async () => { await api(`/api/staff/payment-links/${l.id}/cancel`, { method: 'POST' }); setMsg(`Link for ${l.booking_reference} cancelled; dates released.`); reload() }}>Cancel</button></td></tr>
          ))}</tbody>
        </table>
        {data?.length === 0 && <p className="subtitle">No open links.</p>}
      </div>
    </Page>
  )
}

type Offline = { id: number; booking_reference: string; amount: number; method: string; offline_reference: string | null; recorded_by: string; recorded_by_user_id: number; created_at: string; status?: string
  package_code: string | null; proof_id: number | null; proof_amount: number | null }

/** 12 Dec 2026: the payment screenshot the guest sent on WhatsApp (needs the signed-in user, so fetched as a blob). */
function ProofThumb({ id }: { id: number }) {
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    let gone = false, made = ''
    ;(async () => {
      const r = await fetch(`${BASE}/api/staff/payment-proofs/${id}`, { headers: await authHeaders() })
      if (r.ok && !gone) { made = URL.createObjectURL(await r.blob()); setUrl(made) }
    })()
    return () => { gone = true; if (made) URL.revokeObjectURL(made) }
  }, [id])
  if (!url) return <small>Screenshot…</small>
  return <a href={url} target="_blank" rel="noreferrer" data-testid={`proof-${id}`}><img src={url} alt="Payment screenshot" style={{ maxWidth: 90, maxHeight: 120, borderRadius: 4, border: '1px solid #ddd' }} /></a>
}

export function OfflineQueue() {
  const me = useMe()
  const { data, error, reload } = useApi<Offline[]>('/api/staff/offline-payments')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const decide = async (id: number, approve: boolean) => {
    try {
      await send('POST', `/api/staff/offline-payments/${id}/verify`, { approve })
      setMsg({ ok: true, text: approve ? `Payment #${id} verified.` : `Payment #${id} rejected: the amount is due again on the booking.` })
      reload()
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
    }
  }
  return (
    <Page title="Offline payments to verify" subtitle="Paid straight to the resort by UPI or cash: balances (D-26), walk-ins and held bookings, including the payment screenshots and UPI references guests send on WhatsApp (recorded by the WhatsApp assistant). Check each one in the bank account; verify it here, or answer Yes on the resort's payment check WhatsApp number. A second person must verify before it counts. Payments marked “Booking confirmed” were entered by staff and the booking is already confirmed: check the money arrived.">
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="offline-message">{msg.text}</div>}
      {error && <ErrorPanel error={error} />}
      <div className="panel">
        <table data-testid="offline-table">
          <thead><tr><th>#</th><th>Booking</th><th>Method</th><th>Reference</th><th>Screenshot</th><th className="num">Amount</th><th>Recorded by</th><th /></tr></thead>
          <tbody>{data?.map((p) => (
            <tr key={p.id}><td>{p.id}</td><td><Link to={`/bookings/${p.booking_reference}`}>{p.booking_reference}</Link></td><td>{p.method}{p.package_code === 'CORPORATE' ? <><br /><small>Corporate</small></> : null}
              {p.status === 'SUCCESS' && <><br /><small className="badge ok" data-testid={`desk-confirmed-${p.id}`} title="Recorded by staff while booking or on the booking page; the booking is already confirmed">Booking confirmed: check the money</small></>}</td><td className="mono">{p.offline_reference ?? '—'}</td>
              <td>{p.proof_id ? <ProofThumb id={p.proof_id} /> : '—'}</td>
              <td className="num">{inr(p.amount)}{p.proof_amount != null && Number(p.proof_amount) !== Number(p.amount) && <><br /><small className="bad" data-testid={`proof-amount-${p.id}`}>Screenshot shows {inr(p.proof_amount)}</small></>}</td><td>{p.recorded_by}<br /><small>{fmtDateTime(p.created_at)}</small></td>
              <td className="row"><button data-testid={`verify-${p.id}`} onClick={() => decide(p.id, true)} title={p.recorded_by_user_id === me.user_id ? 'You recorded this payment' : ''}>{p.status === 'SUCCESS' ? 'Received' : 'Verify'}</button>
                <button className="secondary" data-testid={`reject-${p.id}`} onClick={() => decide(p.id, false)}>{p.status === 'SUCCESS' ? 'Not received' : 'Reject'}</button></td></tr>
          ))}</tbody>
        </table>
        {data?.length === 0 && <p className="subtitle">Nothing waiting.</p>}
      </div>
    </Page>
  )
}

type RefundRow = { id: number; booking_reference: string; amount: number; status: string; refund_type: string; reason: string; requested_by: string | null; created_at: string; method: string | null }

export function RefundApprovals() {
  const { data, error, reload } = useApi<RefundRow[]>('/api/admin/refunds?status=PENDING')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const decide = async (id: number, approve: boolean) => {
    try {
      const r = await send<{ status: string }>('POST', `/api/admin/refunds/${id}/decide`, { approve })
      setMsg({ ok: true, text: `Refund #${id}: ${r.status}` })
      reload()
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
    }
  }
  return (
    <Page title="Refund approvals" subtitle="Every refund needs Administrator approval (D-29). The person who requested a refund cannot approve it.">
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="refund-message">{msg.text}</div>}
      {error && <ErrorPanel error={error} />}
      <div className="panel">
        <table data-testid="refund-table">
          <thead><tr><th>#</th><th>Booking</th><th>Type</th><th>Reason</th><th className="num">Amount</th><th>Requested by</th><th /></tr></thead>
          <tbody>{data?.map((r) => (
            <tr key={r.id}><td>{r.id}</td><td><Link to={`/bookings/${r.booking_reference}`}>{r.booking_reference}</Link></td><td>{r.refund_type}</td><td>{r.reason}</td>
              <td className="num">{inr(r.amount)}</td><td>{r.requested_by}<br /><small>{fmtDateTime(r.created_at)}</small></td>
              <td className="row"><button data-testid={`approve-${r.id}`} onClick={() => decide(r.id, true)}>Approve</button><button className="secondary" onClick={() => decide(r.id, false)}>Reject</button></td></tr>
          ))}</tbody>
        </table>
        {data?.length === 0 && <p className="subtitle">No refunds waiting.</p>}
      </div>
    </Page>
  )
}

type Recon = {
  items: { id: number; date: string; type: string; status: string; provider_reference: string | null; booking: string | null; notes: string | null; created_at: string }[]
  runs: { id: number; settlement_date: string; fixed_count: number; open_count: number; started_at: string; summary: { gateway_payments_checked: number } }[]
}

export function Reconciliation() {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
  const [day, setDay] = useState(today)
  const { data, error, reload } = useApi<Recon>(`/api/finance/reconciliation?day=${day}`, [day])
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const runNow = async () => {
    try {
      const r = await send<{ fixed: unknown[]; open_items: number; checked: number }>('POST', '/api/finance/reconciliation/run', { settlement_date: day })
      setMsg({ ok: true, text: `Reconciliation for ${day}: ${r.checked} gateway payment(s) checked, ${r.fixed.length} fixed, ${r.open_items} item(s) open.` })
      reload()
    } catch (e) {
      setMsg({ ok: false, text: (e as ApiError).message })
    }
  }
  const resolve = async (id: number) => {
    await send('POST', `/api/finance/reconciliation/items/${id}/resolve`, { notes: 'Checked by Accounts' })
    reload()
  }
  return (
    <Page title="Payment reconciliation" subtitle="Compares the system's payments and refunds with Razorpay's records (runs daily for yesterday; can be run for any day).">
      <div className="row" style={{ marginBottom: 12 }}>
        <label className="field"><span className="lbl">Settlement day</span><input type="date" data-testid="recon-day" value={day} onChange={(e) => setDay(e.target.value)} /></label>
        <button data-testid="recon-run" style={{ marginTop: 18 }} onClick={runNow}>Run reconciliation</button>
      </div>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="recon-message">{msg.text}</div>}
      {error && <ErrorPanel error={error} />}
      <div className="panel">
        <h2>Items for Accounts</h2>
        <table data-testid="recon-items">
          <thead><tr><th>#</th><th>Type</th><th>Booking</th><th>Gateway reference</th><th>Notes</th><th>Status</th><th /></tr></thead>
          <tbody>{data?.items.map((i) => (
            <tr key={i.id}><td>{i.id}</td><td>{i.type.replace(/_/g, ' ')}</td><td>{i.booking ? <Link to={`/bookings/${i.booking}`}>{i.booking}</Link> : '—'}</td>
              <td className="mono">{i.provider_reference}</td><td>{i.notes}</td><td>{i.status}</td>
              <td>{i.status === 'OPEN' && <button className="secondary" onClick={() => resolve(i.id)}>Resolve</button>}</td></tr>
          ))}</tbody>
        </table>
        <h2 style={{ marginTop: 18 }}>Recent runs</h2>
        <table data-testid="recon-runs">
          <thead><tr><th>Run</th><th>Day</th><th>Checked</th><th>Fixed</th><th>Open</th><th>Started</th></tr></thead>
          <tbody>{data?.runs.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.settlement_date}</td><td>{r.summary.gateway_payments_checked}</td><td>{r.fixed_count}</td><td>{r.open_count}</td><td>{fmtDateTime(r.started_at)}</td></tr>)}</tbody>
        </table>
      </div>
    </Page>
  )
}

type Printed = {
  id: number; type: string; number: string; issued_at: string; taxable_amount: number; tax_amount: number; total_amount: number; copy_label: string; print_number: number
  details: {
    title: string; seller: { legal_name: string; trade_name: string; gstin: string | null; address: string; state: string; state_code: string | null }
    buyer: { name: string; mobile: string; email: string | null }; place_of_supply?: string; sac?: string; reverse_charge?: string
    stay: { reference: string; check_in: string; check_out: string; nights: number; guests: number; package?: string | null }
    lines?: { date: string; description: string; sac: string; quantity: string; rate: string; amount: string; tax: string; discount?: string }[]
    discount_total?: string
    taxes?: { tax_name: string; rate: string; taxable: string; amount: string }[]
    subtotal?: string; tax_total?: string; rounding?: string; total?: string; amount_paid?: string; amount_due?: string
    original_invoice?: string; original_invoice_date?: string; reason?: string
  }
}

export function DocumentPrint() {
  const { id } = useParams()
  const [doc, setDoc] = useState<Printed | null>(null)
  const [err, setErr] = useState<ApiError | null>(null)
  useEffect(() => {
    send<Printed>('POST', `/api/staff/invoices/${id}/print`, {}).then(setDoc).catch(setErr)
  }, [id])
  if (err) return <ErrorPanel error={err} />
  if (!doc) return null
  const d = doc.details
  // 23 Dec 2026: each line at its original amount, then the discount, then the subtotal after it
  const gross = (l: { amount: string; discount?: string }) => Number(l.amount) + Number(l.discount ?? 0)
  const disc = Number(d.discount_total ?? 0)
  // invoices issued before 1.12.0 do not record the package: their corporate line says so
  const corp = d.stay.package === 'CORPORATE' || (d.lines ?? []).some((l) => l.description.startsWith('Corporate day outing'))
  const stayLine = corp ? `${fmtDate(d.stay.check_in)}, corporate day outing` : `${fmtDate(d.stay.check_in)} to ${fmtDate(d.stay.check_out)}`
  return (
    <div>
      <div className="row no-print" style={{ marginBottom: 12 }}><Link to={`/bookings/${d.stay.reference}`}>← Back to booking</Link><span className="spacer" />
        <button className="secondary" data-testid="doc-share-wa" onClick={() => openWhatsApp(d.buyer.mobile, [
          `*${d.seller.trade_name || d.seller.legal_name}* - ${d.title}`, `${doc.type === 'INVOICE' ? 'Invoice' : 'Credit note'} no. ${doc.number}, ${fmtDate(doc.issued_at.slice(0, 10))}`,
          `Booking ${d.stay.reference}, ${stayLine}`, '',
          ...(d.lines ?? []).map((l) => `${fmtDate(l.date)} ${l.description}: ${inr(gross(l))}`), '',
          ...(disc ? [`Discount: -${inr(disc)}`] : []), `Subtotal: ${inr(doc.taxable_amount)}`, ...(d.taxes ?? []).map((t) => `${t.tax_name} @ ${Number(t.rate)}%: ${inr(t.amount)}`),
          `*Total: ${inr(doc.total_amount)}*`, ...(d.amount_paid ? [`Paid: ${inr(d.amount_paid)}`] : []),
          ...(d.amount_due ? [`*Balance due: ${inr(d.amount_due)}*`] : []), '', 'Thank you for staying with us.'].join('\n'))}>Share on WhatsApp</button>
        <button onClick={() => printPage(`${doc.number}`)}>Print / PDF</button></div>
      <div className="doc-print" data-testid="doc-print">
        <div className="copy" data-testid="doc-copy">{doc.copy_label}</div>
        <h1>{d.title}</h1>
        <div className="two-col">
          <div><strong>{d.seller.legal_name}</strong><br />({d.seller.trade_name})<br />{d.seller.address}{d.seller.gstin && <><br />GSTIN: <span data-testid="doc-gstin">{d.seller.gstin}</span></>}{d.seller.state && <><br />State: {d.seller.state}{d.seller.state_code ? ` (${d.seller.state_code})` : ''}</>}</div>
          <div style={{ textAlign: 'right' }}>{doc.type === 'INVOICE' ? 'Invoice' : 'Credit note'} no. <strong data-testid="doc-number">{doc.number}</strong><br />Date: {fmtDateTime(doc.issued_at)}<br />
            {d.original_invoice && <>Against invoice {d.original_invoice} ({d.original_invoice_date})<br /></>}
            {d.place_of_supply && <>Place of supply: {d.place_of_supply}<br /></>}{d.reverse_charge && <>Reverse charge: {d.reverse_charge}</>}</div>
        </div>
        <p><strong>Billed to:</strong> {d.buyer.name}, {d.buyer.mobile}{d.buyer.email ? `, ${d.buyer.email}` : ''}<br />
          <strong>Stay:</strong> booking {d.stay.reference}, {stayLine} ({corp ? '' : `${d.stay.nights} night(s), `}{d.stay.guests} guest(s))</p>
        {d.lines && (
          <table>
            <thead><tr><th>Date</th><th>Item</th><th>SAC</th><th className="num">Qty</th><th className="num">Rate</th><th className="num">Amount</th><th className="num">Tax</th></tr></thead>
            <tbody>{d.lines.map((l, i) => <tr key={i}><td>{fmtDate(l.date)}</td><td>{l.description}</td><td>{l.sac}</td><td className="num">{Number(l.quantity)}</td><td className="num">{inr(l.rate)}</td><td className="num">{inr(gross(l))}</td><td className="num">{inr(l.tax)}</td></tr>)}</tbody>
          </table>
        )}
        <table style={{ marginTop: 10 }}>
          <tbody>
            {d.lines && disc > 0 && <tr data-testid="doc-discount"><td>Discount</td><td className="num">−{inr(disc)}</td></tr>}
            <tr><td>{d.lines ? 'Subtotal (taxable value)' : 'Taxable value'}</td><td className="num" data-testid="doc-subtotal">{inr(doc.taxable_amount)}</td></tr>
            {d.taxes?.map((t) => <tr key={t.tax_name + t.rate}><td>{t.tax_name} @ {Number(t.rate)}% on {inr(t.taxable)}</td><td className="num">{inr(t.amount)}</td></tr>)}
            {!d.taxes && <tr><td>Tax reversed</td><td className="num">{inr(doc.tax_amount)}</td></tr>}
            {d.rounding && Number(d.rounding) !== 0 && <tr><td>Rounding</td><td className="num">{inr(d.rounding)}</td></tr>}
            <tr className="total"><td>Total</td><td className="num" data-testid="doc-total">{inr(doc.total_amount)}</td></tr>
            {d.amount_paid && <tr><td>Paid</td><td className="num">{inr(d.amount_paid)}</td></tr>}
            {d.amount_due && <tr><td>Balance due</td><td className="num">{inr(d.amount_due)}</td></tr>}
          </tbody>
        </table>
        {d.reason && <p>Reason: {d.reason}</p>}
        <p className="subtitle" style={{ marginTop: 20 }}>Print no. {doc.print_number}. Computer-generated document.</p>
      </div>
    </div>
  )
}

type Receipt = {
  receipt_number: string; issued_at: string; resort: { name: string; legal_name: string | null; gstin: string | null; address: string | null }
  customer: { name: string; mobile: string }; booking: { reference: string; check_in: string; check_out: string; total: number; package?: string | null }
  payment: { kind: string; amount: number; method: string | null; reference: string | null; offline: boolean }; amount_paid_to_date: number; amount_due: number; note: string
}

export function ReceiptView() {
  const { reference, paymentId } = useParams()
  const { data, error } = useApi<Receipt>(`/api/staff/bookings/${reference}/receipts/${paymentId}`)
  if (error) return <ErrorPanel error={error} />
  if (!data) return null
  return (
    <div>
      <div className="row no-print" style={{ marginBottom: 12 }}><Link to={`/bookings/${reference}`}>← Back to booking</Link><span className="spacer" />
        <button className="secondary" data-testid="receipt-share-wa" onClick={() => openWhatsApp(data.customer.mobile, [
          `*${data.resort.legal_name ?? data.resort.name}* - Payment receipt ${data.receipt_number}`,
          `Received from ${data.customer.name}: *${inr(data.payment.amount)}* by ${data.payment.method}${data.payment.reference ? ` (ref. ${data.payment.reference})` : ''}`,
          `Booking ${data.booking.reference}, ${stayDates(data.booking.check_in, data.booking.check_out, data.booking.package, ' to ')}`,
          `Booking total ${inr(data.booking.total)} · paid to date ${inr(data.amount_paid_to_date)} · balance ${inr(data.amount_due)}`, '', 'Thank you.'].join('\n'))}>Share on WhatsApp</button>
        <button onClick={() => printPage(`Receipt ${data.receipt_number}`)}>Print / PDF</button></div>
      <div className="doc-print" data-testid="receipt">
        <h1>PAYMENT RECEIPT</h1>
        <p><strong>{data.resort.legal_name ?? data.resort.name}</strong>{data.resort.gstin ? ` · GSTIN ${data.resort.gstin}` : ''}<br />{data.resort.address}</p>
        <p>Receipt <strong data-testid="receipt-number">{data.receipt_number}</strong> · {fmtDateTime(data.issued_at)}</p>
        <p>Received from <strong>{data.customer.name}</strong> ({data.customer.mobile}) <strong data-testid="receipt-amount">{inr(data.payment.amount)}</strong> by {data.payment.method}{data.payment.offline ? ' at the resort' : ' online'} (ref. {data.payment.reference}) towards the {data.payment.kind.toLowerCase()} for booking {data.booking.reference}, {stayDates(data.booking.check_in, data.booking.check_out, data.booking.package, ' to ')}.</p>
        <p>Booking total {inr(data.booking.total)} · paid to date {inr(data.amount_paid_to_date)} · balance {inr(data.amount_due)}</p>
        <p className="subtitle">{data.note}</p>
      </div>
    </div>
  )
}
