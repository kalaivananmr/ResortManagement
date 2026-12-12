// 10 Dec 2026: Expenses menu (the front desk app; the administrator can give it to any user). The person at the
// resort enters what was paid out (EB, maintenance, food, grocery, salary, other) and sees, for the month, only
// their own entries and the cash and UPI they recorded at the desk. No income or profit: that is in Accounts.
// A wrong entry can be voided the same day; after that the accountant corrects it.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, send } from '../api'
import { fmtDate } from '../booking'
import { ErrorPanel, Page, fmtDateTime, inr, useApi, useScrollIntoView } from '../ui'

type Entry = { id: number; expense_date: string; category: string; category_label: string; amount: number
  paid_to: string | null; payment_mode: string; bill_reference: string | null; note: string | null
  voided_at: string | null; void_reason: string | null; can_void: boolean }
type Received = { id: number; reference: string; guest: string | null; method: string; amount: number; status: string
  transaction_ref: string | null; created_at: string }
type Head = { code: string; label: string; needs_note: boolean }
type Desk = { month: string; today: string; expenses: Entry[]; received: Received[]; heads: Head[]
  totals: { expenses: number; expenses_cash: number; received_cash: number; received_upi: number } }

const MODES = ['CASH', 'UPI', 'BANK', 'CARD']
const nice = (m: string) => m[0] + m.slice(1).toLowerCase()
const todayIST = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
const STATUS: Record<string, string> = { PENDING: 'waiting for verification', SUCCESS: 'verified', FAILED: 'rejected' }

export default function Expenses() {
  const today = todayIST()
  const [month, setMonth] = useState(today.slice(0, 7))
  const { data, error, reload } = useApi<Desk>(`/api/staff/expenses?month=${month}`, [month])
  const blank = { expense_date: today, category: 'GROCERY', amount: '', paid_to: '', payment_mode: 'CASH', bill_reference: '', note: '' }
  const [f, setF] = useState(blank)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const set = (p: Partial<typeof blank>) => setF({ ...f, ...p })

  const add = async () => {
    setMsg(null)
    try {
      const r = await send<Entry & { warning: string | null }>('POST', '/api/staff/expenses', { ...f, category: head?.code })
      setMsg({ ok: !r.warning, text: r.warning ?? `Saved: ${r.category_label} ${inr(r.amount)} on ${fmtDate(r.expense_date)}.` })
      setF({ ...blank, expense_date: f.expense_date, payment_mode: f.payment_mode })
      if (r.expense_date.slice(0, 7) !== month) setMonth(r.expense_date.slice(0, 7))
      else reload()
    } catch (e) { setMsg({ ok: false, text: (e as ApiError).message }) }
  }
  const voidIt = async (e: Entry) => {
    const reason = window.prompt(`Void ${e.category_label} ${inr(e.amount)}? Give the reason:`)
    if (!reason) return
    try {
      await send('POST', `/api/staff/expenses/${e.id}/void`, { reason })
      setMsg({ ok: true, text: 'Voided. Enter it again if the amount or head was wrong.' })
      reload()
    } catch (err) { setMsg({ ok: false, text: (err as ApiError).message }) }
  }
  // The heads are set under Resort configuration > Account categories (11 Dec 2026).
  const heads = data?.heads ?? []
  const head = heads.find((h) => h.code === f.category) ?? heads.find((h) => h.code === 'GROCERY') ?? heads[0]
  const needsNote = !!head?.needs_note

  return (
    <Page title="Expenses" subtitle="What was paid out at the resort, and the cash and UPI you recorded from guests.">
      <div className="panel" data-testid="dx-add">
        <h2>Add an expense</h2>
        {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'warn'}`} data-testid="dx-message">{msg.text}</div>}
        <div className="row">
          <label className="field"><span className="lbl">Date paid</span>
            <input type="date" data-testid="dx-date" max={today} value={f.expense_date} onChange={(e) => set({ expense_date: e.target.value })} /></label>
          <label className="field"><span className="lbl">Head</span>
            <select data-testid="dx-head" value={head?.code ?? ''} onChange={(e) => set({ category: e.target.value })}>
              {heads.map((h) => <option key={h.code} value={h.code}>{h.label}</option>)}
            </select></label>
          <label className="field"><span className="lbl">Amount (₹)</span>
            <input type="number" inputMode="decimal" min={1} step="0.01" style={{ width: 130 }} data-testid="dx-amount" value={f.amount} onChange={(e) => set({ amount: e.target.value })} /></label>
          <label className="field"><span className="lbl">Paid by</span>
            <select data-testid="dx-mode" value={f.payment_mode} onChange={(e) => set({ payment_mode: e.target.value })}>
              {MODES.map((m) => <option key={m} value={m}>{nice(m)}</option>)}
            </select></label>
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <label className="field" style={{ flex: 1 }}><span className="lbl">Paid to (optional)</span>
            <input data-testid="dx-paid-to" value={f.paid_to} onChange={(e) => set({ paid_to: e.target.value })} placeholder="Shop, plumber, staff name…" /></label>
          <label className="field"><span className="lbl">Bill no. (optional)</span>
            <input data-testid="dx-bill" value={f.bill_reference} onChange={(e) => set({ bill_reference: e.target.value })} /></label>
          <label className="field" style={{ flex: 1 }}><span className="lbl">Note{needsNote ? ' (say what it was)' : ' (optional)'}</span>
            <input data-testid="dx-note" value={f.note} onChange={(e) => set({ note: e.target.value })} /></label>
          <button data-testid="dx-save" style={{ marginTop: 18 }} disabled={!f.amount || Number(f.amount) <= 0 || (needsNote && !f.note.trim())} onClick={add}>Save expense</button>
        </div>
      </div>

      <div className="row cal-toolbar">
        <label className="field"><span className="lbl">Month</span>
          <input type="month" data-testid="dx-month" value={month} max={today.slice(0, 7)} onChange={(e) => e.target.value && setMonth(e.target.value)} /></label>
      </div>
      {error && <ErrorPanel error={error} />}
      {data && (
        <>
          <div className="cards" data-testid="dx-cards">
            <div className="card"><div className="k">Expenses</div><div className="v" data-testid="dx-total">{inr(data.totals.expenses)}</div></div>
            <div className="card"><div className="k">of which paid in cash</div><div className="v">{inr(data.totals.expenses_cash)}</div></div>
            <div className="card"><div className="k">Cash received</div><div className="v" data-testid="dx-cash-in">{inr(data.totals.received_cash)}</div></div>
            <div className="card"><div className="k">UPI received</div><div className="v" data-testid="dx-upi-in">{inr(data.totals.received_upi)}</div></div>
          </div>
          <div className="panel">
            <h2>Your expenses this month</h2>
            {data.expenses.length === 0 ? <p className="subtitle">None yet.</p> : (
              <table data-testid="dx-entries">
                <thead><tr><th>Date</th><th>Head</th><th>Paid to</th><th>Paid by</th><th>Note</th><th className="num">Amount</th><th /></tr></thead>
                <tbody>{data.expenses.map((e) => (
                  <tr key={e.id} data-testid={`dx-row-${e.id}`} style={e.voided_at ? { color: 'var(--muted)', textDecoration: 'line-through' } : undefined}
                    title={e.voided_at ? `Voided: ${e.void_reason}` : undefined}>
                    <td>{fmtDate(e.expense_date)}</td><td>{e.category_label}</td><td>{e.paid_to ?? '—'}</td><td>{nice(e.payment_mode)}</td>
                    <td>{[e.bill_reference && `Bill ${e.bill_reference}`, e.note].filter(Boolean).join(' · ')}</td>
                    <td className="num">{inr(e.amount)}</td>
                    <td>{e.voided_at ? <small>voided</small> : e.can_void ? <button className="secondary" data-testid={`dx-void-${e.id}`} onClick={() => voidIt(e)}>Void</button> : null}</td>
                  </tr>))}</tbody>
              </table>
            )}
            <small className="subtitle">A wrong entry can be voided on the day it was entered; after that, ask the accountant.</small>
          </div>
          <div className="panel">
            <h2>Cash and UPI you recorded from guests</h2>
            {data.received.length === 0 ? <p className="subtitle">None this month. Record a payment on the booking (Front desk › the booking › Payments).</p> : (
              <table data-testid="dx-received">
                <thead><tr><th>When</th><th>Booking</th><th>Guest</th><th>Method</th><th>UPI ref.</th><th className="num">Amount</th><th>Status</th></tr></thead>
                <tbody>{data.received.map((p) => (
                  <tr key={p.id}><td>{fmtDateTime(p.created_at)}</td><td><Link to={`/bookings/${p.reference}`}>{p.reference}</Link></td><td>{p.guest ?? ''}</td>
                    <td>{nice(p.method)}</td><td className="mono">{p.transaction_ref ?? '—'}</td><td className="num">{inr(p.amount)}</td><td>{STATUS[p.status] ?? p.status}</td></tr>))}</tbody>
              </table>
            )}
            <small className="subtitle">A second person (the owner) verifies each payment before it counts in the accounts.</small>
          </div>
        </>
      )}
    </Page>
  )
}
