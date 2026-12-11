// Accounts (change request of 10 Dec 2026; design: docs/designs/accounts.md). Income comes from the booking
// payments (cash basis, India dates); expenses are entered here. Net profit or loss for each month, and the
// financial-year summary (1 April - 31 March) for income tax, downloadable as CSV for the accountant.
// Mistakes are voided with a reason and entered again; nothing is edited or deleted.
// 11 Dec 2026: the month view picks a year and a month; the heads of expense and of other income come from
// Resort configuration > Account categories; other income (hall rent, produce sold...) is entered here too.
import { useState } from 'react'
import { ApiError, BASE, authHeaders, saveBlob, send } from '../api'
import { fmtDate } from '../booking'
import { ErrorPanel, Page, inr, useApi, useScrollIntoView } from '../ui'

type Income = { received_cash: number; received_digital: number; received: number; refunds: number; gst: number
  deposit_deductions: number; turnover: number; other_income: number; total_income: number }
type Summary = { income: Income; other_income: Record<string, number>; expenses: Record<string, number>
  capital: Record<string, number>; total_expenses: number; profit: number; assets: number }
type Head = { code: string; label: string; in_profit: boolean; needs_note: boolean }
type Entry = { id: number; expense_date: string; category: string; category_label: string; amount: number
  paid_to: string | null; payment_mode: string; bill_reference: string | null; note: string | null
  entered_by: string | null; voided_at: string | null; void_reason: string | null; cash_limit_exceeded: boolean }
type IncomeEntry = { id: number; income_date: string; category: string; category_label: string; amount: number
  received_from: string | null; payment_mode: string; reference: string | null; note: string | null
  entered_by: string | null; voided_at: string | null; void_reason: string | null }
type Labels = Record<string, string>
type Month = Summary & { month: string; financial_year: string; categories: Labels; capital_categories: Labels
  income_categories: Labels; expense_heads: Head[]; income_heads: Head[]
  not_counted: { count: number; amount: number }; entries: Entry[]; incomes: IncomeEntry[] }
type Year = { financial_year: string; fy: number; start: string; end: string; categories: Labels
  capital_categories: Labels; income_categories: Labels; months: (Summary & { month: string })[]; total: Summary }

const MODES = ['CASH', 'UPI', 'BANK', 'CARD', 'CHEQUE']
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
  'November', 'December']
const nice = (m: string) => m[0] + m.slice(1).toLowerCase()
const todayIST = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
const fyOf = (d: string) => (Number(d.slice(5, 7)) >= 4 ? Number(d.slice(0, 4)) : Number(d.slice(0, 4)) - 1)
const monthName = (m: string) => new Date(m + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
const short = (m: string) => new Date(m + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })
const PL = ({ v, id }: { v: number; id?: string }) =>
  <span data-testid={id} style={{ color: Number(v) < 0 ? 'var(--bad)' : 'var(--ok)', fontWeight: 600 }}>
    {Number(v) < 0 ? `Loss ${inr(-v)}` : `Profit ${inr(v)}`}</span>
const struck = (voided: string | null) => voided ? { color: 'var(--muted)', textDecoration: 'line-through' } : undefined

export default function Accounts() {
  const today = todayIST()
  const [tab, setTab] = useState<'month' | 'year'>('month')
  return (
    <Page title="Accounts" subtitle="Money received from guests (cash basis), other income, expenses, and the profit or loss for each month and for the financial year (1 April – 31 March).">
      <div className="row" style={{ marginBottom: 12 }} role="tablist">
        <button className={tab === 'month' ? '' : 'secondary'} data-testid="acc-tab-month" onClick={() => setTab('month')}>Month</button>
        <button className={tab === 'year' ? '' : 'secondary'} data-testid="acc-tab-year" onClick={() => setTab('year')}>Financial year</button>
      </div>
      {tab === 'month' ? <MonthView today={today} /> : <YearView today={today} />}
    </Page>
  )
}

/** Year and month pickers, with the previous and next month. Months after this one cannot be chosen. */
function MonthPicker({ month, today, onChange }: { month: string; today: string; onChange: (m: string) => void }) {
  const [y, m] = [Number(month.slice(0, 4)), Number(month.slice(5, 7))]
  const [ty, tm] = [Number(today.slice(0, 4)), Number(today.slice(5, 7))]
  const years = Array.from({ length: 10 }, (_, i) => ty - i)
  const go = (yy: number, mm: number) => {
    if (yy > ty || (yy === ty && mm > tm)) [yy, mm] = [ty, tm]
    onChange(`${yy}-${String(mm).padStart(2, '0')}`)
  }
  const prev = () => (m === 1 ? go(y - 1, 12) : go(y, m - 1))
  const next = () => (m === 12 ? go(y + 1, 1) : go(y, m + 1))
  return (
    <div className="row" style={{ alignItems: 'flex-end', gap: 8 }} data-testid="acc-month-picker">
      <button className="secondary" data-testid="acc-prev" onClick={prev}>‹ Prev</button>
      <label className="field"><span className="lbl">Year</span>
        <select data-testid="acc-year-sel" value={y} onChange={(e) => go(Number(e.target.value), m)}>
          {(years.includes(y) ? years : [...years, y]).map((v) => <option key={v} value={v}>{v}</option>)}
        </select></label>
      <label className="field"><span className="lbl">Month</span>
        <select data-testid="acc-mon-sel" value={m} onChange={(e) => go(y, Number(e.target.value))}>
          {MONTHS.map((n, i) => <option key={n} value={i + 1} disabled={y === ty && i + 1 > tm}>{n}</option>)}
        </select></label>
      <button className="secondary" data-testid="acc-next" onClick={next} disabled={y === ty && m === tm}>Next ›</button>
      <button className="secondary" data-testid="acc-this-month" onClick={() => go(ty, tm)}>This month</button>
    </div>
  )
}

function MonthView({ today }: { today: string }) {
  const [month, setMonth] = useState(today.slice(0, 7))
  const { data, error, reload } = useApi<Month>(`/api/finance/accounts/month?month=${month}`, [month])
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const saved = (d: string, text: string, ok = true) => {
    setMsg({ ok, text })
    if (d.slice(0, 7) !== month) setMonth(d.slice(0, 7))
    else reload()
  }
  const voidIt = async (kind: 'expenses' | 'incomes', id: number, what: string) => {
    const reason = window.prompt(`Void ${what}? Give the reason:`)
    if (!reason) return
    try {
      await send('POST', `/api/finance/accounts/${kind}/${id}/void`, { reason })
      setMsg({ ok: true, text: `${kind === 'expenses' ? 'Expense' : 'Income'} voided. Enter it again if the amount or head was wrong.` })
      reload()
    } catch (err) { setMsg({ ok: false, text: (err as ApiError).message }) }
  }
  const capital = data ? Object.entries(data.capital_categories) : []
  const otherHeads = data ? Object.entries(data.income_categories) : []

  return (
    <>
      <div className="row cal-toolbar">
        <MonthPicker month={month} today={today} onChange={setMonth} />
        {data && <span className="subtitle" style={{ alignSelf: 'center' }}>{monthName(data.month)} · financial year {data.financial_year}</span>}
      </div>
      {error && <ErrorPanel error={error} />}
      {data && (
        <>
          <div className="cards" data-testid="acc-cards">
            <div className="card"><div className="k">Turnover (excl. GST)</div><div className="v" data-testid="acc-turnover">{inr(data.income.turnover)}</div></div>
            {Number(data.income.other_income) > 0 && <div className="card"><div className="k">Other income</div><div className="v" data-testid="acc-other-income">{inr(data.income.other_income)}</div></div>}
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
                <tr className="total"><td><strong>Turnover from guests (excl. GST)</strong></td><td className="num"><strong>{inr(data.income.turnover)}</strong></td></tr>
                {otherHeads.map(([k, v]) => <tr key={k}><td>{v}</td><td className="num" data-testid={`acc-inc-${k}`}>{inr(data.other_income[k])}</td></tr>)}
                <tr className="total"><td><strong>Total income</strong></td><td className="num" data-testid="acc-total-income"><strong>{inr(data.income.total_income)}</strong></td></tr>
              </tbody></table>
              <small className="subtitle">Guests' money by the date it was verified; security deposits are not income. Other income is entered below. File GST from Reports › GST summary.</small>
            </div>
            <div className="panel">
              <h2>Expenses</h2>
              <table data-testid="acc-heads"><tbody>
                {Object.entries(data.categories).map(([k, v]) => <tr key={k}><td>{v}</td><td className="num" data-testid={`acc-head-${k}`}>{inr(data.expenses[k])}</td></tr>)}
                <tr className="total"><td><strong>Total expenses</strong></td><td className="num"><strong>{inr(data.total_expenses)}</strong></td></tr>
                <tr className="total"><td><strong>Net profit / loss</strong></td><td className="num"><PL v={data.profit} /></td></tr>
                {capital.map(([k, v]) => <tr key={k}><td>{v} (not in profit)</td><td className="num" data-testid={`acc-capital-${k}`}>{inr(data.capital[k])}</td></tr>)}
              </tbody></table>
            </div>
          </div>
        </>
      )}

      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'warn'}`} data-testid="acc-message">{msg.text}</div>}
      {data && (
        <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(420px, 1fr))', alignItems: 'start' }}>
          <ExpenseForm today={today} heads={data.expense_heads} onSaved={saved} onError={(t) => setMsg({ ok: false, text: t })} />
          <IncomeForm today={today} heads={data.income_heads} onSaved={saved} onError={(t) => setMsg({ ok: false, text: t })} />
        </div>
      )}

      {data && (
        <div className="panel">
          <h2>Expenses entered for {monthName(data.month)}</h2>
          {data.entries.length === 0 ? <p className="subtitle">None yet.</p> : (
            <table data-testid="acc-entries">
              <thead><tr><th>Date</th><th>Head</th><th>Paid to</th><th>Paid by</th><th>Bill no.</th><th>Note</th><th className="num">Amount</th><th>Entered by</th><th /></tr></thead>
              <tbody>
                {data.entries.map((e) => (
                  <tr key={e.id} data-testid={`exp-row-${e.id}`} style={struck(e.voided_at)} title={e.voided_at ? `Voided: ${e.void_reason}` : undefined}>
                    <td>{fmtDate(e.expense_date)}</td><td>{e.category_label}</td><td>{e.paid_to ?? '—'}</td>
                    <td>{nice(e.payment_mode)}{e.cash_limit_exceeded && <span className="badge bad" data-testid={`exp-40a-${e.id}`} title="Cash above ₹10,000 to one person in a day is not allowed as an expense for income tax (section 40A(3))"> over ₹10,000 cash</span>}</td>
                    <td>{e.bill_reference ?? '—'}</td><td>{e.note ?? ''}</td><td className="num">{inr(e.amount)}</td><td>{e.entered_by ?? ''}</td>
                    <td>{e.voided_at ? <small style={{ textDecoration: 'none' }}>voided</small>
                      : <button className="secondary" data-testid={`exp-void-${e.id}`} onClick={() => voidIt('expenses', e.id, `${e.category_label} ${inr(e.amount)} of ${fmtDate(e.expense_date)}`)}>Void</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
      {data && data.incomes.length > 0 && (
        <div className="panel">
          <h2>Other income entered for {monthName(data.month)}</h2>
          <table data-testid="acc-incomes">
            <thead><tr><th>Date</th><th>Head</th><th>Received from</th><th>Received by</th><th>Reference</th><th>Note</th><th className="num">Amount</th><th>Entered by</th><th /></tr></thead>
            <tbody>
              {data.incomes.map((e) => (
                <tr key={e.id} data-testid={`inc-row-${e.id}`} style={struck(e.voided_at)} title={e.voided_at ? `Voided: ${e.void_reason}` : undefined}>
                  <td>{fmtDate(e.income_date)}</td><td>{e.category_label}</td><td>{e.received_from ?? '—'}</td><td>{nice(e.payment_mode)}</td>
                  <td>{e.reference ?? '—'}</td><td>{e.note ?? ''}</td><td className="num">{inr(e.amount)}</td><td>{e.entered_by ?? ''}</td>
                  <td>{e.voided_at ? <small style={{ textDecoration: 'none' }}>voided</small>
                    : <button className="secondary" data-testid={`inc-void-${e.id}`} onClick={() => voidIt('incomes', e.id, `${e.category_label} ${inr(e.amount)} of ${fmtDate(e.income_date)}`)}>Void</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

type FormProps = { today: string; heads: Head[]; onSaved: (date: string, text: string, ok?: boolean) => void; onError: (t: string) => void }

function ExpenseForm({ today, heads, onSaved, onError }: FormProps) {
  const blank = { expense_date: today, category: heads[0]?.code ?? '', amount: '', paid_to: '', payment_mode: 'CASH', bill_reference: '', note: '' }
  const [f, setF] = useState(blank)
  const set = (p: Partial<typeof blank>) => setF({ ...f, ...p })
  const head = heads.find((h) => h.code === f.category)
  const add = async () => {
    try {
      const r = await send<Entry & { warning: string | null }>('POST', '/api/finance/accounts/expenses', f)
      setF({ ...blank, category: f.category, expense_date: f.expense_date, payment_mode: f.payment_mode })
      onSaved(r.expense_date, r.warning ?? `Saved: ${r.category_label} ${inr(r.amount)} on ${fmtDate(r.expense_date)}.`, !r.warning)
    } catch (e) { onError((e as ApiError).message) }
  }
  return (
    <div className="panel" data-testid="acc-add">
      <h2>Add an expense</h2>
      <div className="row">
        <label className="field"><span className="lbl">Date paid</span>
          <input type="date" data-testid="exp-date" max={today} value={f.expense_date} onChange={(e) => set({ expense_date: e.target.value })} /></label>
        <label className="field"><span className="lbl">Head</span>
          <select data-testid="exp-head" value={f.category} onChange={(e) => set({ category: e.target.value })}>
            {heads.map((h) => <option key={h.code} value={h.code}>{h.label}{h.in_profit ? '' : ' (not in profit)'}</option>)}
          </select></label>
        <label className="field"><span className="lbl">Amount (₹, incl. any GST)</span>
          <input type="number" min={1} step="0.01" style={{ width: 140 }} data-testid="exp-amount" value={f.amount} onChange={(e) => set({ amount: e.target.value })} /></label>
        <label className="field"><span className="lbl">Paid by</span>
          <select data-testid="exp-mode" value={f.payment_mode} onChange={(e) => set({ payment_mode: e.target.value })}>
            {MODES.map((m) => <option key={m} value={m}>{nice(m)}</option>)}
          </select></label>
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        <label className="field" style={{ flex: 1 }}><span className="lbl">Paid to (optional)</span>
          <input data-testid="exp-paid-to" value={f.paid_to} onChange={(e) => set({ paid_to: e.target.value })} placeholder="TNEB, plumber, staff name…" /></label>
        <label className="field"><span className="lbl">Bill / receipt no. (optional)</span>
          <input data-testid="exp-bill" value={f.bill_reference} onChange={(e) => set({ bill_reference: e.target.value })} /></label>
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        <label className="field" style={{ flex: 1 }}><span className="lbl">Note{head?.needs_note ? ' (say what it was)' : ' (optional)'}</span>
          <input data-testid="exp-note" value={f.note} onChange={(e) => set({ note: e.target.value })} /></label>
        <button data-testid="exp-save" style={{ marginTop: 18 }} disabled={!head || !f.amount || Number(f.amount) <= 0 || (!!head?.needs_note && !f.note.trim())} onClick={add}>Save expense</button>
      </div>
    </div>
  )
}

function IncomeForm({ today, heads, onSaved, onError }: FormProps) {
  const blank = { income_date: today, category: heads[0]?.code ?? '', amount: '', received_from: '', payment_mode: 'CASH', reference: '', note: '' }
  const [f, setF] = useState(blank)
  const set = (p: Partial<typeof blank>) => setF({ ...f, ...p })
  const head = heads.find((h) => h.code === f.category)
  if (heads.length === 0) return null
  const add = async () => {
    try {
      const r = await send<IncomeEntry>('POST', '/api/finance/accounts/incomes', f)
      setF({ ...blank, category: f.category, income_date: f.income_date, payment_mode: f.payment_mode })
      onSaved(r.income_date, `Saved: ${r.category_label} ${inr(r.amount)} received on ${fmtDate(r.income_date)}.`)
    } catch (e) { onError((e as ApiError).message) }
  }
  return (
    <div className="panel" data-testid="acc-add-income">
      <h2>Add other income</h2>
      <p className="subtitle" style={{ marginTop: -6 }}>Money not from guests' bookings (those are counted automatically).</p>
      <div className="row">
        <label className="field"><span className="lbl">Date received</span>
          <input type="date" data-testid="inc-date" max={today} value={f.income_date} onChange={(e) => set({ income_date: e.target.value })} /></label>
        <label className="field"><span className="lbl">Head</span>
          <select data-testid="inc-head" value={f.category} onChange={(e) => set({ category: e.target.value })}>
            {heads.map((h) => <option key={h.code} value={h.code}>{h.label}</option>)}
          </select></label>
        <label className="field"><span className="lbl">Amount (₹)</span>
          <input type="number" min={1} step="0.01" style={{ width: 140 }} data-testid="inc-amount" value={f.amount} onChange={(e) => set({ amount: e.target.value })} /></label>
        <label className="field"><span className="lbl">Received by</span>
          <select data-testid="inc-mode" value={f.payment_mode} onChange={(e) => set({ payment_mode: e.target.value })}>
            {MODES.map((m) => <option key={m} value={m}>{nice(m)}</option>)}
          </select></label>
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        <label className="field" style={{ flex: 1 }}><span className="lbl">Received from (optional)</span>
          <input data-testid="inc-from" value={f.received_from} onChange={(e) => set({ received_from: e.target.value })} /></label>
        <label className="field"><span className="lbl">Reference (optional)</span>
          <input data-testid="inc-ref" value={f.reference} onChange={(e) => set({ reference: e.target.value })} placeholder="UPI ref., receipt no." /></label>
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        <label className="field" style={{ flex: 1 }}><span className="lbl">Note{head?.needs_note ? ' (say what it was)' : ' (optional)'}</span>
          <input data-testid="inc-note" value={f.note} onChange={(e) => set({ note: e.target.value })} /></label>
        <button data-testid="inc-save" style={{ marginTop: 18 }} disabled={!head || !f.amount || Number(f.amount) <= 0 || (!!head?.needs_note && !f.note.trim())} onClick={add}>Save income</button>
      </div>
    </div>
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
  const years = Array.from({ length: 10 }, (_, i) => current - i)
  const rows = data ? [...data.months, { month: 'Total', ...data.total }] : []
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
            <div className="card"><div className="k">Other income</div><div className="v" data-testid="acc-fy-other">{inr(data.total.income.other_income)}</div></div>
            <div className="card"><div className="k">Expenses</div><div className="v" data-testid="acc-fy-expenses">{inr(data.total.total_expenses)}</div></div>
            <div className="card"><div className="k">Net profit / loss for the year</div><div className="v"><PL v={data.total.profit} id="acc-fy-profit" /></div></div>
          </div>
          <div className="panel" style={{ overflowX: 'auto' }}>
            <h2>Month by month</h2>
            <table data-testid="acc-year">
              <thead><tr><th>Month</th><th className="num">Received</th><th className="num">Refunds</th><th className="num">GST (est.)</th>
                <th className="num">Deposits kept</th><th className="num">Turnover</th><th className="num">Other income</th><th className="num">Total income</th>
                <th className="num">Expenses</th><th className="num">Profit / loss</th></tr></thead>
              <tbody>
                {rows.map((m) => (
                  <tr key={m.month} className={m.month === 'Total' ? 'total' : undefined} data-testid={`acc-year-${m.month}`}>
                    <td>{m.month === 'Total' ? <strong>Total</strong> : short(m.month)}</td>
                    <td className="num">{inr(m.income.received)}</td><td className="num">{inr(m.income.refunds)}</td>
                    <td className="num">{inr(m.income.gst)}</td><td className="num">{inr(m.income.deposit_deductions)}</td>
                    <td className="num">{inr(m.income.turnover)}</td><td className="num">{inr(m.income.other_income)}</td>
                    <td className="num">{inr(m.income.total_income)}</td><td className="num">{inr(m.total_expenses)}</td>
                    <td className="num"><PL v={m.profit} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {Object.keys(data.income_categories).length > 0 && (
            <div className="panel" style={{ overflowX: 'auto' }}>
              <h2>Other income by head</h2>
              <table data-testid="acc-year-income-heads">
                <thead><tr><th>Month</th>{Object.values(data.income_categories).map((c) => <th key={c} className="num">{c}</th>)}<th className="num">Total</th></tr></thead>
                <tbody>
                  {rows.map((m) => (
                    <tr key={m.month} className={m.month === 'Total' ? 'total' : undefined}>
                      <td>{m.month === 'Total' ? <strong>Total</strong> : short(m.month)}</td>
                      {Object.keys(data.income_categories).map((c) => <td key={c} className="num">{inr(m.other_income[c])}</td>)}
                      <td className="num">{inr(m.income.other_income)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="panel" style={{ overflowX: 'auto' }}>
            <h2>Expenses by head</h2>
            <table data-testid="acc-year-heads">
              <thead><tr><th>Month</th>{Object.values(data.categories).map((c) => <th key={c} className="num">{c}</th>)}<th className="num">Total</th>
                {Object.values(data.capital_categories).map((c) => <th key={c} className="num">{c} (not in profit)</th>)}</tr></thead>
              <tbody>
                {rows.map((m) => (
                  <tr key={m.month} className={m.month === 'Total' ? 'total' : undefined}>
                    <td>{m.month === 'Total' ? <strong>Total</strong> : short(m.month)}</td>
                    {Object.keys(data.categories).map((c) => <td key={c} className="num">{inr(m.expenses[c])}</td>)}
                    <td className="num">{inr(m.total_expenses)}</td>
                    {Object.keys(data.capital_categories).map((c) => <td key={c} className="num">{inr(m.capital[c])}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="subtitle" style={{ marginTop: 10 }}>Cash basis, India dates. GST collected is estimated from each booking; file GST returns from Reports › GST summary. Expense amounts include any GST paid. Heads marked "not in profit" (such as asset purchases) are shown for depreciation and are not taken off profit. The heads are set under Resort configuration › Account categories.</p>
          </div>
        </>
      )}
    </>
  )
}
