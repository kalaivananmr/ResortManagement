// Accounts (change request of 10 Dec 2026; design: docs/designs/accounts.md). Income comes from the booking
// payments (cash basis, India dates); expenses are entered here under fixed heads. Net profit or loss for each month,
// and the financial-year summary (1 April - 31 March) for income tax, downloadable as CSV for the accountant.
// Mistakes are voided with a reason and entered again; nothing is edited or deleted.
import { useState } from 'react'
import { ApiError, BASE, authHeaders, saveBlob, send } from '../api'
import { fmtDate } from '../booking'
import { ErrorPanel, Page, inr, useApi, useScrollIntoView } from '../ui'

type Income = { received_cash: number; received_digital: number; received: number; refunds: number; gst: number
  deposit_deductions: number; turnover: number }
type Summary = { income: Income; expenses: Record<string, number>; total_expenses: number; profit: number; assets: number }
type Entry = { id: number; expense_date: string; category: string; category_label: string; amount: number
  paid_to: string | null; payment_mode: string; bill_reference: string | null; note: string | null
  entered_by: string | null; voided_at: string | null; void_reason: string | null; cash_limit_exceeded: boolean }
type Month = Summary & { month: string; financial_year: string; categories: Record<string, string>
  not_counted: { count: number; amount: number }; entries: Entry[] }
type Year = { financial_year: string; fy: number; start: string; end: string; categories: Record<string, string>
  months: (Summary & { month: string })[]; total: Summary }

const HEADS: Record<string, string> = { EB: 'Electricity (EB)', MAINTENANCE: 'Maintenance', FOOD: 'Food', GROCERY: 'Grocery',
  SALARY: 'Salary', BANK_CHARGES: 'Bank & gateway charges', OTHER: 'Other expenses', ASSET: 'Asset purchase (not in profit)' }
const MODES = ['CASH', 'UPI', 'BANK', 'CARD', 'CHEQUE']
const todayIST = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
const fyOf = (d: string) => (Number(d.slice(5, 7)) >= 4 ? Number(d.slice(0, 4)) : Number(d.slice(0, 4)) - 1)
const monthName = (m: string) => new Date(m + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
const short = (m: string) => new Date(m + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })
const PL = ({ v, id }: { v: number; id?: string }) =>
  <span data-testid={id} style={{ color: Number(v) < 0 ? 'var(--bad)' : 'var(--ok)', fontWeight: 600 }}>
    {Number(v) < 0 ? `Loss ${inr(-v)}` : `Profit ${inr(v)}`}</span>

export default function Accounts() {
  const today = todayIST()
  const [tab, setTab] = useState<'month' | 'year'>('month')
  return (
    <Page title="Accounts" subtitle="Money received from guests (cash basis), expenses, and the profit or loss for each month and for the financial year (1 April – 31 March).">
      <div className="row" style={{ marginBottom: 12 }} role="tablist">
        <button className={tab === 'month' ? '' : 'secondary'} data-testid="acc-tab-month" onClick={() => setTab('month')}>Month</button>
        <button className={tab === 'year' ? '' : 'secondary'} data-testid="acc-tab-year" onClick={() => setTab('year')}>Financial year</button>
      </div>
      {tab === 'month' ? <MonthView today={today} /> : <YearView today={today} />}
    </Page>
  )
}

function MonthView({ today }: { today: string }) {
  const [month, setMonth] = useState(today.slice(0, 7))
  const { data, error, reload } = useApi<Month>(`/api/finance/accounts/month?month=${month}`, [month])
  const blank = { expense_date: today, category: 'EB', amount: '', paid_to: '', payment_mode: 'CASH', bill_reference: '', note: '' }
  const [f, setF] = useState(blank)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const set = (p: Partial<typeof blank>) => setF({ ...f, ...p })

  const add = async () => {
    setMsg(null)
    try {
      const r = await send<Entry & { warning: string | null }>('POST', '/api/finance/accounts/expenses', { ...f, amount: f.amount })
      setMsg({ ok: !r.warning, text: r.warning ?? `Saved: ${r.category_label} ${inr(r.amount)} on ${fmtDate(r.expense_date)}.` })
      setF({ ...blank, expense_date: f.expense_date, payment_mode: f.payment_mode })
      if (r.expense_date.slice(0, 7) !== month) setMonth(r.expense_date.slice(0, 7))
      else reload()
    } catch (e) { setMsg({ ok: false, text: (e as ApiError).message }) }
  }
  const voidIt = async (e: Entry) => {
    const reason = window.prompt(`Void ${e.category_label} ${inr(e.amount)} of ${fmtDate(e.expense_date)}? Give the reason:`)
    if (!reason) return
    try {
      await send('POST', `/api/finance/accounts/expenses/${e.id}/void`, { reason })
      setMsg({ ok: true, text: 'Expense voided. Enter it again if the amount or head was wrong.' })
      reload()
    } catch (err) { setMsg({ ok: false, text: (err as ApiError).message }) }
  }

  return (
    <>
      <div className="row cal-toolbar">
        <label className="field"><span className="lbl">Month</span>
          <input type="month" data-testid="acc-month" value={month} max={today.slice(0, 7)} onChange={(e) => e.target.value && setMonth(e.target.value)} /></label>
        {data && <span className="subtitle" style={{ alignSelf: 'center' }}>Financial year {data.financial_year}</span>}
      </div>
      {error && <ErrorPanel error={error} />}
      {data && (
        <>
          <div className="cards" data-testid="acc-cards">
            <div className="card"><div className="k">Turnover (excl. GST)</div><div className="v" data-testid="acc-turnover">{inr(data.income.turnover)}</div></div>
            <div className="card"><div className="k">Expenses</div><div className="v" data-testid="acc-expenses">{inr(data.total_expenses)}</div></div>
            <div className="card"><div className="k">Net profit / loss — {monthName(data.month)}</div><div className="v"><PL v={data.profit} id="acc-profit" /></div></div>
          </div>
          {data.not_counted.count > 0 && (
            <div className="banner warn" data-testid="acc-not-counted">
              {data.not_counted.count} payment{data.not_counted.count > 1 ? 's' : ''} ({inr(data.not_counted.amount)}) recorded this month {data.not_counted.count > 1 ? 'are' : 'is'} not counted yet: waiting for a second person to verify (Offline payments) or for review of a gateway amount mismatch.
            </div>
          )}
          <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', alignItems: 'start' }}>
            <div className="panel">
              <h2>Income</h2>
              <table data-testid="acc-income"><tbody>
                <tr><td>Received in cash</td><td className="num">{inr(data.income.received_cash)}</td></tr>
                <tr><td>Received digitally (UPI, card, bank)</td><td className="num">{inr(data.income.received_digital)}</td></tr>
                <tr><td>Less refunds paid</td><td className="num">−{inr(data.income.refunds)}</td></tr>
                <tr><td>Less GST collected (estimated)</td><td className="num">−{inr(data.income.gst)}</td></tr>
                <tr><td>Security deposit deductions kept</td><td className="num">{inr(data.income.deposit_deductions)}</td></tr>
                <tr className="total"><td><strong>Turnover (excl. GST)</strong></td><td className="num"><strong>{inr(data.income.turnover)}</strong></td></tr>
              </tbody></table>
              <small className="subtitle">From booking payments, by the date the money was verified. Security deposits are not income. File GST from Reports › GST summary.</small>
            </div>
            <div className="panel">
              <h2>Expenses</h2>
              <table data-testid="acc-heads"><tbody>
                {Object.entries(data.categories).map(([k, v]) => <tr key={k}><td>{v}</td><td className="num" data-testid={`acc-head-${k}`}>{inr(data.expenses[k])}</td></tr>)}
                <tr className="total"><td><strong>Total expenses</strong></td><td className="num"><strong>{inr(data.total_expenses)}</strong></td></tr>
                <tr className="total"><td><strong>Net profit / loss</strong></td><td className="num"><PL v={data.profit} /></td></tr>
                {Number(data.assets) > 0 && <tr><td>Asset purchases (not in profit; for depreciation)</td><td className="num" data-testid="acc-assets">{inr(data.assets)}</td></tr>}
              </tbody></table>
            </div>
          </div>
        </>
      )}

      <div className="panel" data-testid="acc-add">
        <h2>Add an expense</h2>
        {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'warn'}`} data-testid="acc-message">{msg.text}</div>}
        <div className="row">
          <label className="field"><span className="lbl">Date paid</span>
            <input type="date" data-testid="exp-date" max={today} value={f.expense_date} onChange={(e) => set({ expense_date: e.target.value })} /></label>
          <label className="field"><span className="lbl">Head</span>
            <select data-testid="exp-head" value={f.category} onChange={(e) => set({ category: e.target.value })}>
              {Object.entries(HEADS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select></label>
          <label className="field"><span className="lbl">Amount (₹, incl. any GST)</span>
            <input type="number" min={1} step="0.01" style={{ width: 140 }} data-testid="exp-amount" value={f.amount} onChange={(e) => set({ amount: e.target.value })} /></label>
          <label className="field"><span className="lbl">Paid by</span>
            <select data-testid="exp-mode" value={f.payment_mode} onChange={(e) => set({ payment_mode: e.target.value })}>
              {MODES.map((m) => <option key={m} value={m}>{m[0] + m.slice(1).toLowerCase()}</option>)}
            </select></label>
          <label className="field" style={{ flex: 1 }}><span className="lbl">Paid to (optional)</span>
            <input data-testid="exp-paid-to" value={f.paid_to} onChange={(e) => set({ paid_to: e.target.value })} placeholder="TNEB, plumber, staff name…" /></label>
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <label className="field"><span className="lbl">Bill / receipt no. (optional)</span>
            <input data-testid="exp-bill" value={f.bill_reference} onChange={(e) => set({ bill_reference: e.target.value })} /></label>
          <label className="field" style={{ flex: 1 }}><span className="lbl">Note{['OTHER', 'ASSET'].includes(f.category) ? ' (say what it was)' : ' (optional)'}</span>
            <input data-testid="exp-note" value={f.note} onChange={(e) => set({ note: e.target.value })} /></label>
          <button data-testid="exp-save" style={{ marginTop: 18 }} disabled={!f.amount || Number(f.amount) <= 0 || (['OTHER', 'ASSET'].includes(f.category) && !f.note.trim())} onClick={add}>Save expense</button>
        </div>
      </div>

      {data && (
        <div className="panel">
          <h2>Expenses entered for {monthName(data.month)}</h2>
          {data.entries.length === 0 ? <p className="subtitle">None yet.</p> : (
            <table data-testid="acc-entries">
              <thead><tr><th>Date</th><th>Head</th><th>Paid to</th><th>Paid by</th><th>Bill no.</th><th>Note</th><th className="num">Amount</th><th>Entered by</th><th /></tr></thead>
              <tbody>
                {data.entries.map((e) => (
                  <tr key={e.id} data-testid={`exp-row-${e.id}`} style={e.voided_at ? { color: 'var(--muted)', textDecoration: 'line-through' } : undefined}
                    title={e.voided_at ? `Voided: ${e.void_reason}` : undefined}>
                    <td>{fmtDate(e.expense_date)}</td><td>{e.category_label}</td><td>{e.paid_to ?? '—'}</td>
                    <td>{e.payment_mode[0] + e.payment_mode.slice(1).toLowerCase()}{e.cash_limit_exceeded && <span className="badge bad" data-testid={`exp-40a-${e.id}`} title="Cash above ₹10,000 to one person in a day is not allowed as an expense for income tax (section 40A(3))"> over ₹10,000 cash</span>}</td>
                    <td>{e.bill_reference ?? '—'}</td><td>{e.note ?? ''}</td><td className="num">{inr(e.amount)}</td><td>{e.entered_by ?? ''}</td>
                    <td>{e.voided_at ? <small style={{ textDecoration: 'none' }}>voided</small>
                      : <button className="secondary" data-testid={`exp-void-${e.id}`} onClick={() => voidIt(e)}>Void</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </>
  )
}

function YearView({ today }: { today: string }) {
  const current = fyOf(today)
  const [fy, setFy] = useState(current)
  const { data, error } = useApi<Year>(`/api/finance/accounts/year?fy=${fy}`, [fy])
  const download = async () => {
    const r = await fetch(`${BASE}/api/finance/accounts/year?fy=${fy}&format=csv`, { headers: await authHeaders() })
    await saveBlob(await r.blob(), `profit_and_loss_FY${data?.financial_year ?? fy}.csv`)
  }
  const years = Array.from({ length: 6 }, (_, i) => current - i)
  return (
    <>
      <div className="row cal-toolbar">
        <label className="field"><span className="lbl">Financial year</span>
          <select data-testid="acc-fy" value={fy} onChange={(e) => setFy(Number(e.target.value))}>
            {years.map((y) => <option key={y} value={y}>FY {y}-{String((y + 1) % 100).padStart(2, '0')} (1 Apr {y} – 31 Mar {y + 1})</option>)}
          </select></label>
        <button className="secondary" data-testid="acc-csv" style={{ alignSelf: 'flex-end' }} onClick={download}>Download CSV for the accountant</button>
      </div>
      {error && <ErrorPanel error={error} />}
      {data && (
        <>
          <div className="cards" data-testid="acc-year-cards">
            <div className="card"><div className="k">Turnover FY {data.financial_year} (excl. GST)</div><div className="v" data-testid="acc-fy-turnover">{inr(data.total.income.turnover)}</div></div>
            <div className="card"><div className="k">Received in cash / digitally</div><div className="v" style={{ fontSize: '1.05rem' }}>{inr(data.total.income.received_cash)} / {inr(data.total.income.received_digital)}</div></div>
            <div className="card"><div className="k">Expenses</div><div className="v" data-testid="acc-fy-expenses">{inr(data.total.total_expenses)}</div></div>
            <div className="card"><div className="k">Net profit / loss for the year</div><div className="v"><PL v={data.total.profit} id="acc-fy-profit" /></div></div>
          </div>
          <div className="panel" style={{ overflowX: 'auto' }}>
            <h2>Month by month</h2>
            <table data-testid="acc-year">
              <thead><tr><th>Month</th><th className="num">Received</th><th className="num">Refunds</th><th className="num">GST (est.)</th>
                <th className="num">Deposits kept</th><th className="num">Turnover</th><th className="num">Expenses</th><th className="num">Profit / loss</th></tr></thead>
              <tbody>
                {[...data.months, { month: 'Total', ...data.total }].map((m) => (
                  <tr key={m.month} className={m.month === 'Total' ? 'total' : undefined} data-testid={`acc-year-${m.month}`}>
                    <td>{m.month === 'Total' ? <strong>Total</strong> : short(m.month)}</td>
                    <td className="num">{inr(m.income.received)}</td><td className="num">{inr(m.income.refunds)}</td>
                    <td className="num">{inr(m.income.gst)}</td><td className="num">{inr(m.income.deposit_deductions)}</td>
                    <td className="num">{inr(m.income.turnover)}</td><td className="num">{inr(m.total_expenses)}</td>
                    <td className="num"><PL v={m.profit} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="panel" style={{ overflowX: 'auto' }}>
            <h2>Expenses by head</h2>
            <table data-testid="acc-year-heads">
              <thead><tr><th>Month</th>{Object.values(data.categories).map((c) => <th key={c} className="num">{c}</th>)}<th className="num">Total</th><th className="num">Assets (not in profit)</th></tr></thead>
              <tbody>
                {[...data.months, { month: 'Total', ...data.total }].map((m) => (
                  <tr key={m.month} className={m.month === 'Total' ? 'total' : undefined}>
                    <td>{m.month === 'Total' ? <strong>Total</strong> : short(m.month)}</td>
                    {Object.keys(data.categories).map((c) => <td key={c} className="num">{inr(m.expenses[c])}</td>)}
                    <td className="num">{inr(m.total_expenses)}</td><td className="num">{inr(m.assets)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="subtitle" style={{ marginTop: 10 }}>Cash basis, India dates. GST collected is estimated from each booking; file GST returns from Reports › GST summary. Expense amounts include any GST paid. Asset purchases are shown for depreciation and are not taken off profit.</p>
          </div>
        </>
      )}
    </>
  )
}
