// Booking list and detail for staff, plus repeated-expired-hold visibility (A5.10).
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { fmtDate } from '../booking'
import { ErrorPanel, Page, fmtDateTime, inr, useApi, useBranding } from '../ui'
import { ApiError, send } from '../api'
import { billText, openWhatsApp, type BillLine } from '../share'
import { PaymentPanel, stateBadge, type Doc, type PaymentDetail } from './StaffPayments'
import { AmendmentList, CancelPanel, DateChangePanel } from './Changes'
import { OperationsPanel } from './Operations'
import { MealsPanel } from './Food'
import { WalkInPayment } from './Phase8'
import { UpiQrPanel } from './UpiQr'

type Row = {
  reference: string; status: string; channel: string; check_in: string; check_out: string; guest_count: number
  total_amount: number; customer: string; mobile: string; mobile_verified: boolean; rooms: string
  hold_expires_at: string | null; allocation_status: string; created_by: string | null; created_at: string; payment_state: string
  package_code: string | null
  bill_sent_at?: string | null
}
type Activity = { customer: string; mobile: string; expired_holds: number; active_holds: number; holds_total: number; last_hold_at: string }

const statusBadge = (s: string) => <span className={`badge st-${s}`}>{s.replace('_', ' ')}</span>

export function BookingList() {
  const [status, setStatus] = useState('')
  const { data, error } = useApi<Row[]>(`/api/staff/bookings${status ? `?status=${status}` : ''}`, [status])
  const act = useApi<Activity[]>('/api/staff/hold-activity')
  return (
    <Page title="Bookings & holds" subtitle="Holds become bookings only after a verified payment (Phase 3). Expired holds release their dates automatically.">
      <div className="row" style={{ marginBottom: 12 }}>
        <label className="field"><span className="lbl">Status</span>
          <select data-testid="status-filter" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {['PENDING_PAYMENT', 'CONFIRMED', 'EXPIRED', 'CANCELLED'].map((s) => <option key={s} value={s}>{s}</option>)}
          </select></label>
      </div>
      {error && <ErrorPanel error={error} />}
      <div className="panel">
        <table data-testid="booking-table">
          <thead><tr><th>Reference</th><th>Status</th><th>Payment</th><th>Booked for</th><th>Stay</th><th>Guests</th><th>Total</th><th>Guest</th><th>Channel</th><th>Created by</th></tr></thead>
          <tbody>
            {data?.map((b) => (
              <tr key={b.reference}>
                <td><Link to={`/bookings/${b.reference}`}>{b.reference}</Link></td>
                <td>{statusBadge(b.status)}{b.bill_sent_at && <><br /><span className="badge ok" data-testid={`bill-sent-${b.reference}`}>Bill sent</span></>}</td><td>{stateBadge(b.payment_state)}</td><td>{b.rooms}</td>
                <td>{b.package_code === 'CORPORATE' ? <>{fmtDate(b.check_in)}<br /><small>Corporate day outing</small></> : <>{fmtDate(b.check_in)} → {fmtDate(b.check_out)}</>}</td><td>{b.guest_count}</td><td>{inr(b.total_amount)}</td>
                <td>{b.customer}<br /><small>{b.mobile} {b.mobile_verified ? '✓ verified' : 'not verified'}</small></td>
                <td>{b.channel}</td><td>{b.created_by ?? 'guest (web)'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="panel">
        <h2>Hold activity (last 30 days)</h2>
        <p className="subtitle">Customers who repeatedly let holds expire can keep the villa unavailable to others (A5.10).</p>
        <table data-testid="hold-activity">
          <thead><tr><th>Customer</th><th>Mobile</th><th>Expired holds</th><th>Active holds</th><th>All holds</th><th>Last hold</th></tr></thead>
          <tbody>
            {act.data?.map((a) => (
              <tr key={a.mobile} className={a.expired_holds >= 2 ? 'flag' : ''}>
                <td>{a.customer}</td><td>{a.mobile}</td><td>{a.expired_holds}</td><td>{a.active_holds}</td><td>{a.holds_total}</td><td>{fmtDateTime(a.last_hold_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Page>
  )
}

type Detail = {
  reference: string; status: string; channel: string; check_in: string; check_out: string; nights: number; whole_resort: boolean
  rooms: { name: string }[]; guests: { total: number; adults: number; children: number }
  allocation: { status: string; hold_expires_at: string | null; seconds_left: number }
  price: { subtotal: number; tax: number; rounding_adjustment: number; total: number; non_refundable: number; price_list_as_of: string
    lines: { service_date: string; description: string; quantity: number; unit_amount: number; line_total: number; tax_amount: number }[] }
  payment: { state: string; amount_paid: number; amount_due: number; note: string }
  terms_accepted: { document: string; version: string; accepted_by: string; via: string; at: string }[]
  customer: { name: string; mobile: string; mobile_verified: boolean }
  history: { old_status: string | null; new_status: string; change_reason: string; changed_at: string; by: string | null }[]
  payment_detail: PaymentDetail
  documents: Doc[]
  amendments: Parameters<typeof AmendmentList>[0]['items']
  cancelled_by: string | null
  cancellation_reason: string | null
  policy: { policy_name?: string }
  package: string | null
  outing: { date: string; start: string; end: string; persons: number } | null
  bill_sent_at: string | null
}

/** 10 Dec 2026: send the guest the bill (or only the food bill) on WhatsApp, ready to send from the desk's phone. */
type DiscountInfo = { manual_discount_percent?: number | string | null; manual_discount_flat?: number | string | null; manual_discount_reason?: string | null }
/** 20 Dec 2026: "manual ₹300" for a flat discount, "manual 10%" for a percentage */
function discountNote(p: DiscountInfo): string {
  const why = p.manual_discount_reason ? `: ${p.manual_discount_reason}` : ''
  if (Number(p.manual_discount_flat)) return ` (manual ${inr(Number(p.manual_discount_flat))}${why})`
  if (Number(p.manual_discount_percent)) return ` (manual ${Number(p.manual_discount_percent)}%${why})`
  return ''
}

function ShareBill({ data, reload }: { data: Detail; reload: () => void }) {
  const brand = useBranding()
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const invoice = data.documents.find((d) => d.type === 'INVOICE')
  // 12 Dec 2026: the bill (invoice PDF) goes to the guest's WhatsApp at check-out; it can be sent again from here
  const sendPdf = async () => {
    setMsg(null)
    try {
      const r = await send<{ queued: boolean; message: string }>('POST', `/api/staff/bookings/${data.reference}/send-bill`, {})
      setMsg({ ok: r.queued, text: r.message }); reload()
    } catch (e) { setMsg({ ok: false, text: (e as ApiError).message }) }
  }
  const lines = data.price.lines as unknown as BillLine[]
  const hasFood = lines.some((l) => l.line_type === 'FOOD')
  if (!['CONFIRMED', 'CHECKED_IN', 'CHECKED_OUT'].includes(data.status)) return null
  const share = (foodOnly: boolean) => openWhatsApp(data.customer.mobile, billText({
    property: brand?.property_name ?? 'Lakshmi Resort', reference: data.reference, guest: data.customer.name,
    checkIn: data.check_in, checkOut: data.check_out, pkg: data.package, lines, total: data.price.total,
    paid: data.payment_detail.amount_paid, due: data.payment_detail.amount_due, foodOnly }))
  return (
    <>
      <div className="action-row" data-testid="share-bill">
        {data.bill_sent_at && <span className="badge ok" data-testid="bill-sent" title="The bill (invoice PDF) went to the guest's WhatsApp">Bill sent {fmtDateTime(data.bill_sent_at)}</span>}
        {data.status === 'CHECKED_OUT' && invoice && <button className="secondary" data-testid="send-bill-pdf" onClick={sendPdf}>{data.bill_sent_at ? 'Send bill PDF again' : 'Send bill PDF on WhatsApp'}</button>}
        <button className="secondary" data-testid="share-bill-wa" onClick={() => share(false)}>Share bill on WhatsApp</button>
        {hasFood && <button className="secondary" data-testid="share-food-wa" onClick={() => share(true)}>Share food bill on WhatsApp</button>}
      </div>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'warn'}`} data-testid="send-bill-message">{msg.text}</div>}
    </>
  )
}

export function BookingDetail() {
  const { reference } = useParams()
  const { data, error, reload } = useApi<Detail>(`/api/staff/bookings/${reference}`, [reference])
  if (error) return <ErrorPanel error={error} />
  if (!data) return null
  const p = data.price
  return (
    <Page title={`Booking ${data.reference}`} subtitle={data.outing
      ? `Corporate day outing · whole villa · ${fmtDate(data.outing.date)} · ${data.outing.start.slice(0, 5)} to ${data.outing.end.slice(0, 5)} · ${data.outing.persons} persons`
      : `${data.whole_resort ? 'Whole villa' : data.rooms.map((r) => r.name).join(' + ')} · ${fmtDate(data.check_in)} → ${fmtDate(data.check_out)} · ${data.nights} night(s)`}>
      <div className="cards" data-testid="booking-detail">
        <div className="card"><div className="k">Status</div><div className="v" data-testid="detail-status">{statusBadge(data.status)}</div></div>
        <div className="card"><div className="k">Villa</div><div className="v">{data.allocation.status}</div></div>
        <div className="card"><div className="k">Total</div><div className="v" data-testid="detail-total">{inr(p.total)}</div></div>
        <div className="card"><div className="k">Payment</div><div className="v">{stateBadge(data.payment_detail.state)}</div></div>
        <div className="card"><div className="k">Guest</div><div className="v" style={{ fontSize: '1rem' }}>{data.customer.name}<br /><small>{data.customer.mobile} · {data.customer.mobile_verified ? 'verified' : 'not verified'}</small></div></div>
      </div>
      <div className="panel">
        <h2>Price snapshot</h2>
        <p className="subtitle">Kept as recorded; later price-list changes do not alter it (A9). Price list as of {fmtDateTime(p.price_list_as_of)}.</p>
        <table data-testid="detail-lines">
          <thead><tr><th>Date</th><th>Item</th><th className="num">Qty</th><th className="num">Rate</th><th className="num">Amount</th><th className="num">Tax</th></tr></thead>
          <tbody>{p.lines.map((l, i) => (
            <tr key={i}><td>{fmtDate(l.service_date)}</td><td>{l.description}</td><td className="num">{l.quantity}</td>
              <td className="num">{inr(l.unit_amount)}</td>
              {/* 20 Dec 2026: the amount before the discount; the discount row below takes it off (the subtotal is after it) */}
              <td className="num">{inr(Number(l.line_total) + Number((l as unknown as { discount_amount?: number }).discount_amount ?? 0))}</td><td className="num">{inr(l.tax_amount)}</td></tr>
          ))}</tbody>
          <tfoot>
            {Number((p as unknown as { discount?: number }).discount) > 0 && <tr data-testid="detail-discount"><td colSpan={4}>Discount {(p as unknown as { discount_code?: string }).discount_code ?? ''}{discountNote(p as unknown as DiscountInfo)}</td><td className="num">−{inr((p as unknown as { discount: number }).discount)}</td><td /></tr>}
            <tr><td colSpan={4}>Subtotal</td><td className="num">{inr(p.subtotal)}</td><td /></tr>
            <tr><td colSpan={4}>Tax</td><td className="num">{inr(p.tax)}</td><td /></tr>
            <tr><td colSpan={4}>Rounding</td><td className="num">{inr(p.rounding_adjustment)}</td><td /></tr>
            <tr className="total"><td colSpan={4}>Total</td><td className="num">{inr(p.total)}</td><td /></tr>
          </tfoot>
        </table>
        <ShareBill data={data} reload={reload} />
      </div>
      {data.status === 'CANCELLED' && <div className="banner warn" data-testid="cancelled-banner">Cancelled {data.cancelled_by === 'RESORT' ? 'by the resort' : 'at the guest\'s request'}: {data.cancellation_reason}</div>}
      <PaymentPanel reference={data.reference} status={data.status} pd={data.payment_detail} docs={data.documents} checkOut={data.check_out} reload={reload} />
      <UpiQrPanel reference={data.reference} status={data.status} />
      {data.status === 'PENDING_PAYMENT' && (
        <WalkInPayment walkIn={(data as unknown as { channel: string }).channel === 'WALK_IN'} reference={data.reference} advance={Number(p.non_refundable ?? 0)} total={Number(p.total)} reload={reload} />
      )}
      <OperationsPanel d={data as never} reload={reload} />
      <MealsPanel reference={data.reference} status={data.status} guests={(data as unknown as { guests: { total: number } }).guests.total} reload={reload} />
      <DateChangePanel reference={data.reference} status={data.status} reload={reload} corporate={data.package === 'CORPORATE'} />
      <CancelPanel reference={data.reference} status={data.status} reload={reload} />
      <AmendmentList items={data.amendments} />
      <div className="panel">
        <h2>Terms accepted</h2>
        <p className="subtitle">Cancellation policy on this booking: {data.policy?.policy_name ?? '—'}</p>
        <ul>{data.terms_accepted.map((t) => <li key={t.document}>{t.document} {t.version} — {t.accepted_by} via {t.via}, {fmtDateTime(t.at)}</li>)}</ul>
        <h2>Status history</h2>
        <ul data-testid="detail-history">{data.history.map((h, i) => (
          <li key={i}>{fmtDateTime(h.changed_at)}: {h.old_status ?? '—'} → {h.new_status} ({h.change_reason}{h.by ? `, ${h.by}` : ''})</li>
        ))}</ul>
      </div>
    </Page>
  )
}
