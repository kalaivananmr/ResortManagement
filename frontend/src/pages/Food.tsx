// Phase 6 food (A8): guest meal picker per date, staff meal changes (late changes need an Administrator and a
// reason), the kitchen meal sheet, and menu/price administration (up to nine options per meal, A16-11).
import { useEffect, useState } from 'react'
import { ApiError, api, get, send } from '../api'
import { fmtDate } from '../booking'
import { ErrorPanel, Page, can, fmtDateTime, inr, useApi, useMe, useScrollIntoView } from '../ui'

export type FoodSel = { service_date: string; meal_type: string; menu_option_id: number; persons: number; special_instructions?: string | null }
type Opt = { id: number; number: number; name: string; description: string | null; pricing_type: string; amount: number }
type MealDay = { date: string; day_type: string; meals: { meal_type: string; display_name: string; options: Opt[]; selection?: FoodSel | null }[] }
type Menu = { days: MealDay[]; deadline: string }

const priceLabel = (o: Opt) =>
  o.pricing_type === 'COMPLIMENTARY' ? 'complimentary' : o.pricing_type === 'FIXED_PACKAGE' ? `${inr(o.amount)} package` : `${inr(o.amount)} per person`
const dayLabel: Record<string, string> = { ARRIVAL: 'arrival day', STAY: '', DEPARTURE: 'departure day' }
const key = (d: string, m: string) => `${d}|${m}`

/** Choice grid: one row per date and meal served that day (D-31). No choice = no food service (D-32). */
export function MealGrid({ days, guests, value, onChange, disabled }: {
  days: MealDay[]; guests: number; value: FoodSel[]; onChange: (v: FoodSel[]) => void; disabled?: boolean
}) {
  const map = new Map(value.map((s) => [key(s.service_date, s.meal_type), s]))
  const put = (d: string, m: string, patch: Partial<FoodSel> | null) => {
    const next = new Map(map)
    const k = key(d, m)
    if (patch === null) next.delete(k)
    else next.set(k, { service_date: d, meal_type: m, menu_option_id: 0, persons: guests, ...(map.get(k) ?? {}), ...patch })
    onChange([...next.values()])
  }
  return (
    <table data-testid="meal-grid">
      <thead><tr><th>Date</th><th>Meal</th><th>Choice</th><th className="num">Persons</th><th>Dietary notes</th></tr></thead>
      <tbody>
        {days.flatMap((d) => d.meals.map((m) => {
          const s = map.get(key(d.date, m.meal_type))
          const id = `${d.date}-${m.meal_type}`
          return (
            <tr key={id}>
              <td>{fmtDate(d.date)}{dayLabel[d.day_type] ? <small> · {dayLabel[d.day_type]}</small> : null}</td>
              <td>{m.display_name}</td>
              <td>
                <select data-testid={`meal-${id}`} disabled={disabled} value={s?.menu_option_id ?? ''}
                  onChange={(e) => put(d.date, m.meal_type, e.target.value ? { menu_option_id: Number(e.target.value) } : null)}>
                  <option value="">No food</option>
                  {m.options.map((o) => <option key={o.id} value={o.id}>{o.number}. {o.name} — {priceLabel(o)}</option>)}
                </select>
              </td>
              <td className="num">
                <input type="number" min={1} max={guests} style={{ width: 70 }} data-testid={`persons-${id}`} disabled={disabled || !s}
                  value={s?.persons ?? ''} onChange={(e) => put(d.date, m.meal_type, { persons: Number(e.target.value) })} />
              </td>
              <td>
                <input data-testid={`notes-${id}`} disabled={disabled || !s} placeholder="e.g. no onion" value={s?.special_instructions ?? ''}
                  onChange={(e) => put(d.date, m.meal_type, { special_instructions: e.target.value || null })} />
              </td>
            </tr>
          )
        }))}
      </tbody>
    </table>
  )
}

/** Guest booking step: meals for each date of the stay, chosen with the first booking (A8.3). */
export function MealPicker({ checkIn, checkOut, guests, value, onChange }: {
  checkIn: string; checkOut: string; guests: number; value: FoodSel[]; onChange: (v: FoodSel[]) => void
}) {
  const [menu, setMenu] = useState<Menu | null>(null)
  useEffect(() => {
    get<Menu>(`/api/menu?check_in=${checkIn}&check_out=${checkOut}`).then(setMenu).catch(() => setMenu(null))
  }, [checkIn, checkOut])
  if (!menu) return null
  const closed = new Date(menu.deadline).getTime() < Date.now()
  return (
    <div data-testid="meal-picker">
      <p className="subtitle">
        Choose one option for each meal you want (meals are priced per person). Choices close {fmtDateTime(menu.deadline)}; no choice means no food
        service for that meal.
      </p>
      {closed ? <div className="banner warn" data-testid="food-closed">Food choices for these dates have closed. Please ask the resort.</div>
        : <MealGrid days={menu.days} guests={guests} value={value} onChange={onChange} />}
    </div>
  )
}

/** Staff panel on the booking detail. */
export function MealsPanel({ reference, status, guests, reload }: { reference: string; status: string; guests: number; reload: () => void }) {
  const me = useMe()
  const m = useApi<Menu & { open: boolean; no_choice_rule: string }>(`/api/staff/bookings/${reference}/meals`, [reference])
  const [sel, setSel] = useState<FoodSel[] | null>(null)
  const [reason, setReason] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const current = m.data ? m.data.days.flatMap((d) => d.meals.flatMap((x) => (x.selection ? [x.selection] : []))) : []
  if (!m.data || !['CONFIRMED', 'CHECKED_IN', 'PENDING_PAYMENT'].includes(status)) return null
  const editable = can(me, 'booking.amend') && status !== 'PENDING_PAYMENT'
  const late = !m.data.open
  const save = async () => {
    setMsg(null)
    try {
      const r = await send<{ changed: number; difference: number; amount_due: number; late: boolean }>('PUT', `/api/staff/bookings/${reference}/meals`,
        { meals: (sel ?? current).map((s) => ({ ...s, persons: s.persons || guests })), late_change_reason: reason || null })
      setMsg({ ok: true, text: r.changed ? `Meals saved${r.late ? ' (late change approved)' : ''}. Difference ${inr(r.difference)}; amount due ${inr(r.amount_due)}.` : 'No change.' })
      setSel(null)
      m.reload()
      reload()
    } catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  return (
    <div className="panel" data-testid="meals-panel">
      <h2>Meals</h2>
      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="meals-message">{msg.text}</div>}
      <p className="subtitle">
        Deadline {fmtDateTime(m.data.deadline)} — {late ? <strong data-testid="meals-late">passed: changes need an Administrator and a reason</strong> : 'open'}. {m.data.no_choice_rule}.
      </p>
      <MealGrid days={m.data.days} guests={guests} value={sel ?? current} onChange={setSel} disabled={!editable} />
      {editable && (
        <div className="row" style={{ marginTop: 10 }}>
          {late && <label className="field" style={{ flex: 1 }}><span className="lbl">Reason for the late change</span>
            <input data-testid="meals-reason" value={reason} onChange={(e) => setReason(e.target.value)} /></label>}
          <button data-testid="meals-save" disabled={!sel} onClick={save} style={{ marginTop: 18 }}>Save meals</button>
        </div>
      )}
    </div>
  )
}

type Sheet = { lines: { date: string; meal: string; meal_type: string; option: string; persons: number
  bookings: { reference: string; guest: string; rooms: string; persons: number; instructions: string | null }[] }[] }

export function KitchenSheet() {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
  const [range, setRange] = useState({ start: today, end: today })
  const s = useApi<Sheet>(`/api/staff/kitchen-sheet?start=${range.start}&end=${range.end}`, [range.start, range.end])
  return (
    <Page title="Kitchen meal sheet" subtitle="Confirmed and in-house bookings only. Dietary notes are shown with each booking (A21).">
      <div className="row" style={{ marginBottom: 12 }}>
        <input type="date" data-testid="ks-start" value={range.start} onChange={(e) => setRange({ ...range, start: e.target.value })} />
        <input type="date" data-testid="ks-end" value={range.end} onChange={(e) => setRange({ ...range, end: e.target.value })} />
      </div>
      {s.error && <ErrorPanel error={s.error} />}
      {s.data && (
        <div className="panel">
          <table data-testid="ks-table">
            <thead><tr><th>Date</th><th>Meal</th><th>Option</th><th className="num">Persons</th><th>Bookings</th></tr></thead>
            <tbody>{s.data.lines.map((l, i) => (
              <tr key={i}><td>{fmtDate(l.date)}</td><td>{l.meal}</td><td>{l.option}</td><td className="num"><strong>{l.persons}</strong></td>
                <td>{l.bookings.map((b) => <div key={b.reference}>{b.reference} {b.guest} · {b.persons} · {b.rooms}{b.instructions ? <> · <em>{b.instructions}</em></> : null}</div>)}</td></tr>
            ))}</tbody>
          </table>
          {s.data.lines.length === 0 && <p className="subtitle">No meals for these dates.</p>}
        </div>
      )}
    </Page>
  )
}

type AdminOpt = { id: number; option_number: number; option_name: string; description: string | null; is_active: boolean
  price: { pricing_type: string; amount: number; valid_from: string } | null }
type AdminMeal = { id: number; meal_type: string; display_name: string; is_active: boolean; available_on_arrival_day: boolean
  available_on_departure_day: boolean; options: AdminOpt[] }
type AdminFood = { meals: AdminMeal[]; deadline_hours: number; late_change_allowed: boolean }

export function FoodAdmin() {
  const d = useApi<AdminFood>('/api/admin/food')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null)
    try { await fn(); setMsg({ ok: true, text: ok }); d.reload() }
    catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
  }
  if (d.error) return <ErrorPanel error={d.error} />
  if (!d.data) return null
  return (
    <Page title="Food menu" subtitle={`Up to nine options per meal (A16-11). Prices keep their history; bookings keep the price they were made at. Deadline ${d.data.deadline_hours} h before check-in; late changes ${d.data.late_change_allowed ? 'allowed with Administrator approval' : 'not allowed'} (Resort configuration).`}>
      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="food-message">{msg.text}</div>}
      {d.data.meals.map((m) => <MealAdmin key={m.id} m={m} run={run} />)}
    </Page>
  )
}

function MealAdmin({ m, run }: { m: AdminMeal; run: (fn: () => Promise<unknown>, ok: string) => Promise<void> }) {
  const used = new Set(m.options.map((o) => o.option_number))
  const free = [1, 2, 3, 4, 5, 6, 7, 8, 9].find((n) => !used.has(n))
  const [nw, setNw] = useState({ name: '', amount: '', type: 'PER_PERSON' })
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
  const flags = (p: Partial<AdminMeal>) => run(() => send('PUT', `/api/admin/food/meals/${m.id}`, {
    display_name: m.display_name, is_active: m.is_active, available_on_arrival_day: m.available_on_arrival_day,
    available_on_departure_day: m.available_on_departure_day, ...p }), `${m.display_name} updated.`)
  const add = () => run(async () => {
    const o = await send<{ id: number }>('POST', '/api/admin/food/options', { meal_id: m.id, option_number: free, option_name: nw.name })
    await send('POST', '/api/admin/food/prices', { menu_option_id: o.id, pricing_type: nw.type, amount: nw.amount || '0', valid_from: today })
    setNw({ name: '', amount: '', type: 'PER_PERSON' })
  }, `Option added to ${m.display_name}.`)
  return (
    <div className="panel" data-testid={`food-meal-${m.meal_type}`}>
      <h2>{m.display_name}</h2>
      <div className="row" style={{ marginBottom: 8 }}>
        <label className="row"><input type="checkbox" data-testid={`arrival-${m.meal_type}`} checked={m.available_on_arrival_day}
          onChange={(e) => flags({ available_on_arrival_day: e.target.checked })} /> Served on the arrival day</label>
        <label className="row"><input type="checkbox" data-testid={`departure-${m.meal_type}`} checked={m.available_on_departure_day}
          onChange={(e) => flags({ available_on_departure_day: e.target.checked })} /> Served on the departure day</label>
        <label className="row"><input type="checkbox" checked={m.is_active} onChange={(e) => flags({ is_active: e.target.checked })} /> Offered</label>
      </div>
      <table>
        <thead><tr><th>#</th><th>Option</th><th>Price</th><th>From</th><th>New price</th></tr></thead>
        <tbody>{m.options.map((o) => <OptionRow key={o.id} m={m} o={o} run={run} />)}</tbody>
      </table>
      {free ? (
        <div className="row" style={{ marginTop: 10 }}>
          <span>Option {free}:</span>
          <input data-testid={`new-name-${m.meal_type}`} placeholder="Option name" value={nw.name} onChange={(e) => setNw({ ...nw, name: e.target.value })} />
          <select value={nw.type} data-testid={`new-type-${m.meal_type}`} onChange={(e) => setNw({ ...nw, type: e.target.value })}>
            <option value="PER_PERSON">Per person</option><option value="FIXED_PACKAGE">Fixed package</option><option value="COMPLIMENTARY">Complimentary</option>
          </select>
          <input data-testid={`new-amount-${m.meal_type}`} placeholder="₹" style={{ width: 90 }} value={nw.amount} onChange={(e) => setNw({ ...nw, amount: e.target.value })} />
          <button data-testid={`add-option-${m.meal_type}`} disabled={nw.name.trim().length < 2} onClick={add}>Add option</button>
        </div>
      ) : <p className="subtitle" data-testid={`full-${m.meal_type}`}>Nine options: the most a meal can have.</p>}
    </div>
  )
}

function OptionRow({ m, o, run }: { m: AdminMeal; o: AdminOpt; run: (fn: () => Promise<unknown>, ok: string) => Promise<void> }) {
  const [amount, setAmount] = useState('')
  const [from, setFrom] = useState(new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date()))
  const p = o.price
  return (
    <tr data-testid={`opt-${m.meal_type}-${o.option_number}`}>
      <td>{o.option_number}</td><td>{o.option_name}{o.is_active ? '' : ' (not offered)'}</td>
      <td>{p ? (p.pricing_type === 'COMPLIMENTARY' ? 'Complimentary' : `${inr(p.amount)}${p.pricing_type === 'PER_PERSON' ? ' per person' : ' package'}`) : '—'}</td>
      <td>{p ? fmtDate(p.valid_from) : '—'}</td>
      <td>
        <div className="row">
          <input style={{ width: 80 }} placeholder="₹" data-testid={`price-${m.meal_type}-${o.option_number}`} value={amount} onChange={(e) => setAmount(e.target.value)} />
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          <button className="secondary" data-testid={`set-price-${m.meal_type}-${o.option_number}`} disabled={!amount}
            onClick={() => run(() => send('POST', '/api/admin/food/prices', { menu_option_id: o.id, pricing_type: p?.pricing_type ?? 'PER_PERSON', amount, valid_from: from }),
              `${o.option_name}: ${inr(amount)} from ${fmtDate(from)}.`)}>Set</button>
        </div>
      </td>
    </tr>
  )
}

/** Guest view (after booking): the meals chosen, read-only. */
export function GuestMeals({ reference, token }: { reference: string; token: string }) {
  const [m, setM] = useState<Menu & { open: boolean } | null>(null)
  useEffect(() => {
    api<Menu & { open: boolean }>(`/api/bookings/${reference}/meals`, { headers: { 'X-Guest-Token': token } }).then(setM).catch(() => null)
  }, [reference, token])
  const chosen = m?.days.flatMap((d) => d.meals.flatMap((x) => (x.selection ? [{ d, x, s: x.selection }] : []))) ?? []
  if (!m) return null
  return (
    <div data-testid="guest-meals">
      <h3>Your meals</h3>
      {chosen.length === 0 ? <p className="subtitle">No meals chosen (no food service).</p> : (
        <ul>{chosen.map(({ d, x, s }) => (
          <li key={`${d.date}${x.meal_type}`}>{fmtDate(d.date)} {x.display_name}: {x.options.find((o) => o.id === s.menu_option_id)?.name} × {s.persons}
            {s.special_instructions ? ` (${s.special_instructions})` : ''}</li>
        ))}</ul>
      )}
    </div>
  )
}
