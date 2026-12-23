// Guest payment (A6.1, A6.2, A5.4): choose advance or full payment, pay on Razorpay (or the Razorpay
// simulator in test environments), then come back to a status page. The booking is confirmed only
// when the server has verified the payment with the gateway; the page just waits for that.
import { useEffect, useState } from 'react'
import { ApiError, api, get, send } from '../api'
import { stayDates } from '../booking'
import { fmtDateTime, inr, useBranding } from '../ui'
import { GuestRequestForm } from './Changes'

type Checkout =
  | { mode: 'redirect'; url: string; simulated?: boolean }
  | { mode: 'razorpay'; key_id: string; order_id: string; amount: number; currency: string; description: string; prefill: Record<string, string> }

declare global {
  interface Window { Razorpay?: new (o: Record<string, unknown>) => { open: () => void } }
}

function loadRazorpay(): Promise<void> {
  return new Promise((ok, fail) => {
    if (window.Razorpay) return ok()
    const s = document.createElement('script')
    s.src = 'https://checkout.razorpay.com/v1/checkout.js'
    s.onload = () => ok()
    s.onerror = () => fail(new Error('Could not load Razorpay Checkout'))
    document.body.appendChild(s)
  })
}

export function PayPanel({ reference, token, total, advance }: { reference: string; token: string; total: number; advance: number }) {
  const brand = useBranding()
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const payWith = async (option: 'ADVANCE' | 'FULL') => {
    setErr('')
    setBusy(true)
    try {
      const r = await api<{ checkout: Checkout }>(`/api/bookings/${reference}/payments`, {
        method: 'POST', headers: { 'X-Guest-Token': token }, body: JSON.stringify({ option }),
      })
      const c = r.checkout
      if (c.mode === 'redirect') {
        window.location.href = c.url
        return
      }
      await loadRazorpay()
      new window.Razorpay!({
        key: c.key_id, order_id: c.order_id, amount: c.amount, currency: c.currency, name: brand?.property_name ?? 'Booking',
        description: c.description, prefill: c.prefill,
        handler: async (resp: Record<string, string>) => {
          await api('/api/payments/razorpay/verify', { method: 'POST', headers: { 'X-Guest-Token': token }, body: JSON.stringify(resp) })
          window.location.href = `/book?ref=${reference}`
        },
      }).open()
    } catch (e) {
      setErr((e as ApiError).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="pay-panel" data-testid="pay-panel">
      <h2>Pay to confirm</h2>
      {err && <div className="banner bad" data-testid="pay-error">{err}</div>}
      <div className="pay-options">
        <button data-testid="pay-advance" disabled={busy} onClick={() => payWith('ADVANCE')}>
          Pay advance {inr(advance)}<small>non-refundable · balance {inr(total - advance)} later</small>
        </button>
        <button data-testid="pay-full" disabled={busy} className="secondary" onClick={() => payWith('FULL')}>
          Pay in full {inr(total)}<small>nothing more to pay</small>
        </button>
      </div>
      <p className="subtitle">Secure payment by Razorpay (UPI, cards, net banking). Your booking is confirmed only after the payment is verified.</p>
    </div>
  )
}

type Status = {
  reference: string; status: string; payment_state?: string; check_in: string; check_out: string; package?: string | null
  rooms?: { name: string }[]
  whole_resort?: boolean
  price?: { total: number }
  payment_detail?: {
    state: string; amount_paid: number; amount_due: number; next_due_at: string | null
    payments: { id: number; receipt: string | null; kind: string; amount: number; status: string; method: string | null; reference: string | null; verified_at: string | null }[]
    refunds: { amount: number; status: string; type: string; reason: string }[]
  }
}

const STATE_TEXT: Record<string, string> = {
  NOT_PAID: 'Not paid', ADVANCE_PAID: 'Advance paid, balance due', FULLY_PAID: 'Fully paid', PENDING_BILL: 'Pending bill',
  REFUND_DUE: 'Refund due', REFUNDED: 'Refunded', PARTIALLY_REFUNDED: 'Partially refunded', NEEDS_REVIEW: 'Being checked by the resort',
}

/** CR-3: the resort's UPI IDs, for guests who pay the balance at the resort. */
function UpiIds() {
  const b = useBranding()
  if (!b?.upi_ids.length) return null
  return (
    <div className="banner info" data-testid="guest-upi">
      <strong>Paying the balance at the resort?</strong> Pay by UPI to {b.upi_ids.length === 1 ? 'this ID' : 'any of these IDs'} and show the
      payment at the desk:
      <ul style={{ margin: '6px 0 0' }}>{b.upi_ids.map((u) => <li key={u.upi_id}><span className="mono">{u.upi_id}</span>{u.label ? ` (${u.label})` : ''}</li>)}</ul>
    </div>
  )
}

export function BookingStatusView({ reference }: { reference: string }) {
  const token = sessionStorage.getItem('guest_token')
  const [s, setS] = useState<Status | null>(null)
  const [tries, setTries] = useState(0)
  const [err, setErr] = useState('')
  useEffect(() => {
    let live = true
    const load = async () => {
      try {
        const r = token
          ? await api<Status>(`/api/bookings/${reference}/payment`, { headers: { 'X-Guest-Token': token } })
          : await get<Status>(`/api/booking-status/${reference}`)
        if (live) setS({ ...r, payment_state: r.payment_detail?.state ?? r.payment_state })
      } catch (e) {
        if (token && (e as ApiError).status === 401) {
          sessionStorage.removeItem('guest_token')
          window.location.reload()
        }
        if (live) setErr((e as ApiError).message)
      }
    }
    load()
    const t = setInterval(() => { setTries((n) => n + 1); load() }, 2000)
    const stop = setTimeout(() => clearInterval(t), 60000)
    return () => { live = false; clearInterval(t); clearTimeout(stop) }
  }, [reference, token])

  if (err && !s) return <div className="banner bad">{err}</div>
  if (!s) return <div className="panel">Loading…</div>
  const pd = s.payment_detail
  const waiting = s.status === 'PENDING_PAYMENT'
  const refunded = pd?.refunds.find((r) => r.type === 'LATE_PAYMENT')
  return (
    <div className="panel" data-testid="booking-status">
      <h2>Booking {s.reference}</h2>
      {s.status === 'CONFIRMED' && <div className="banner ok" data-testid="status-confirmed">Payment verified — your booking is <strong>CONFIRMED</strong>. A confirmation and receipt have been sent to you.</div>}
      {waiting && <div className="banner info" data-testid="status-waiting">Waiting for the payment to be verified with the bank… {tries > 10 ? 'This is taking longer than usual; we will confirm by WhatsApp/email as soon as it arrives.' : ''}</div>}
      {s.status === 'EXPIRED' && !refunded && <div className="banner warn" data-testid="status-expired">This hold has expired and the dates were released.</div>}
      {refunded && <div className="banner warn" data-testid="status-late-refund">Your payment arrived after the hold had ended and the dates were booked by someone else. The full amount of {inr(refunded.amount)} {refunded.status === 'SUCCESS' ? 'has been refunded to your original payment method' : 'is being refunded'}.</div>}
      <div className="cards">
        <div className="card"><div className="k">Stay</div><div className="v" style={{ fontSize: '1rem' }}>{s.whole_resort === false ? s.rooms?.map((r) => r.name).join(' + ') : 'Whole villa'} · {stayDates(s.check_in, s.check_out, s.package)}</div></div>
        <div className="card"><div className="k">Payment</div><div className="v" data-testid="status-payment-state">{STATE_TEXT[s.payment_state ?? ''] ?? s.payment_state}</div></div>
        {pd && <div className="card"><div className="k">Paid</div><div className="v" data-testid="status-paid">{inr(pd.amount_paid)}</div></div>}
        {pd && <div className="card"><div className="k">Still due</div><div className="v" data-testid="status-due">{inr(pd.amount_due)}</div>{pd.next_due_at && <small>by {fmtDateTime(pd.next_due_at)}</small>}</div>}
      </div>
      {pd && pd.payments.filter((p) => p.receipt).length > 0 && (
        <>
          <h3>Receipts</h3>
          <table data-testid="guest-receipts"><thead><tr><th>Receipt</th><th>Paid on</th><th>For</th><th>Method</th><th>Reference</th><th className="num">Amount</th></tr></thead>
            <tbody>{pd.payments.filter((p) => p.receipt).map((p) => (
              <tr key={p.id}><td>{p.receipt}</td><td>{p.verified_at ? fmtDateTime(p.verified_at) : ''}</td><td>{p.kind}</td><td>{p.method}</td><td className="mono">{p.reference}</td><td className="num">{inr(p.amount)}</td></tr>
            ))}</tbody></table>
          <p className="subtitle">The tax invoice is issued at check-out.</p>
        </>
      )}
      {pd && Number(pd.amount_due) > 0 && s.status === 'CONFIRMED' && <UpiIds />}
      {token && s.status === 'CONFIRMED' && <GuestRequestForm reference={s.reference} token={token} />}
      <p><a href="/book">Make another booking</a></p>
    </div>
  )
}

export const sendGuest = send
