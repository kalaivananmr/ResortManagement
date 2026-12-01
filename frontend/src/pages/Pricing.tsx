// Administrator: rooms, price list (with history "as of"), special dates, extra-guest charges and taxes
// (A9, A9.3, A10, decisions of 28 Nov 2026). Rates are never edited in place: a change closes the old
// row and adds a new one, so the price list on any past date can be reproduced.
import { useState } from 'react'
import { ApiError, api, send } from '../api'
import { fmtDate, todayIST } from '../booking'
import { ErrorPanel, Page, fmtDateTime, inr, refreshBranding, useApi, useScrollIntoView } from '../ui'

type AdminRoom = { id: number; room_code: string; room_name: string; max_guests: number; standard_guest_count: number | null; sort_order: number; is_active: boolean
  room_type_id: number | null; size_sqft: number | null }
type Rule = { id: number; rule_name: string; rule_type: string; priority: number; valid_from: string; valid_to: string | null; day_of_week: number | null
  nightly_rate: number; special_date_id: number | null; min_nights: number | null; room_id: number | null; applies_to: string; day_name: string | null; recorded_at: string; supersedes_id: number | null }
type Special = { id: number; date_type: string; label: string; start_date: string; end_date: string }
type GuestCharge = { id: number; rule_name: string; guest_type: string; included_guest_count: number; charge_per_guest: number; valid_from: string; valid_to: string | null }
type PriceList = {
  rooms: { id: number; name: string }[]
  nights: { date: string; day: string; rooms: Record<string, { rate: number; rule: string; min_nights: number | null } | null>; whole_resort: { rate: number; rule: string } | null; extra_adult: number | null; extra_child: number | null }[]
  rules: Rule[]; special_dates: Special[]; guest_charges: GuestCharge[]
}
type Tax = { id: number; tax_name: string; tax_rate: number; applies_to: string; valid_from: string; valid_to: string | null; taxable_value_min: number | null; taxable_value_max: number | null; sac_code: string | null; is_active: boolean }

const RULE_KEYS = ['rule_name', 'rule_type', 'priority', 'valid_from', 'valid_to', 'day_of_week', 'nightly_rate', 'special_date_id', 'min_nights', 'room_id'] as const
const ruleBody = (r: Rule, change: Partial<Rule>) => Object.fromEntries(RULE_KEYS.map((k) => [k, (change as Record<string, unknown>)[k] ?? r[k]]))

export default function Pricing() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const msgRef = useScrollIntoView<HTMLDivElement>(msg?.text)
  const [start, setStart] = useState(todayIST())
  const [asOf, setAsOf] = useState('')
  const pl = useApi<PriceList>(`/api/admin/price-list?start=${start}&days=14${asOf ? `&as_of=${encodeURIComponent(new Date(asOf).toISOString())}` : ''}`, [start, asOf])
  const taxes = useApi<Tax[]>('/api/admin/tax-rules')
  const rooms = useApi<AdminRoom[]>('/api/admin/rooms')
  const [rates, setRates] = useState<Record<number, string>>({})
  const [newRule, setNewRule] = useState({ rule_name: '', rule_type: 'DATE_OVERRIDE', priority: '90', room_id: '', valid_from: todayIST(), valid_to: '', day_of_week: '', nightly_rate: '', special_date_id: '', min_nights: '' })
  const [newSpecial, setNewSpecial] = useState({ date_type: 'FESTIVAL', label: '', start_date: todayIST(), end_date: todayIST() })
  const [newTax, setNewTax] = useState({ tax_name: '', tax_rate: '', applies_to: 'ALL', valid_from: todayIST(), taxable_value_min: '', taxable_value_max: '', sac_code: '996311' })

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null)
    try {
      await fn()
      setMsg({ ok: true, text: ok })
      pl.reload(); taxes.reload(); rooms.reload()
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
    }
  }
  const nul = (s: string) => (s === '' ? null : s)
  const viewingPast = Boolean(asOf)

  return (
    <Page title="Rooms & pricing" subtitle="Rooms can be let separately or together. Tax is added on top of the price; totals are rounded to the nearest ₹10.">
      {msg && <div ref={msgRef} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="pricing-message">{msg.text}</div>}

      <RoomsSection run={run} />

      <div className="panel">
        <h2>Price list</h2>
        <div className="row" style={{ marginBottom: 10 }}>
          <label className="field"><span className="lbl">From</span><input type="date" data-testid="pl-start" value={start} onChange={(e) => setStart(e.target.value)} /></label>
          <label className="field"><span className="lbl">As it stood at (blank = now)</span>
            <input type="datetime-local" data-testid="pl-asof" value={asOf} onChange={(e) => setAsOf(e.target.value)} /></label>
          {viewingPast && <span className="badge brand" data-testid="pl-history-badge">Historical view</span>}
        </div>
        {pl.error && <ErrorPanel error={pl.error} />}
        {pl.data && (
          <div style={{ overflowX: 'auto' }}>
            <table className="avail" data-testid="price-grid">
              <thead><tr><th>Rate per night</th>{pl.data.nights.map((n) => <th key={n.date}>{n.day.slice(0, 3)}<br />{fmtDate(n.date).split(',')[1]}</th>)}</tr></thead>
              <tbody>
                {pl.data.rooms.map((r) => (
                  <tr key={r.id}><td><strong>{r.name}</strong></td>
                    {pl.data!.nights.map((n) => { const c = n.rooms[String(r.id)]; return <td key={n.date} title={c?.rule} data-testid={`rate-${r.id}-${n.date}`}>{c ? inr(c.rate) : '—'}{c?.min_nights ? <small><br />min {c.min_nights}</small> : null}</td> })}</tr>
                ))}
                <tr><td><strong>Whole resort</strong></td>{pl.data.nights.map((n) => <td key={n.date} title={n.whole_resort?.rule}>{n.whole_resort ? inr(n.whole_resort.rate) : 'sum'}</td>)}</tr>
                <tr><td>Extra adult / child</td>{pl.data.nights.map((n) => <td key={n.date}><small>{inr(n.extra_adult)} / {inr(n.extra_child)}</small></td>)}</tr>
              </tbody>
            </table>
          </div>
        )}
      </div>

      {pl.data && (
        <div className="panel">
          <h2>Rate rules {viewingPast ? '(as of the chosen time)' : 'in force'}</h2>
          <p className="subtitle">For each night the matching rule with the highest priority wins. Two rules with the same priority cannot apply to the same night. Weekend = Friday and Saturday nights.</p>
          <table className="compact" data-testid="rules-table">
            <thead><tr><th>#</th><th>Applies to</th><th>Rule</th><th>Type</th><th>Priority</th><th>Valid</th><th>Min nights</th><th className="num">Rate</th>{!viewingPast && <th>Change rate</th>}</tr></thead>
            <tbody>{pl.data.rules.map((r) => (
              <tr key={r.id}><td>{r.id}{r.supersedes_id ? <small><br />replaces #{r.supersedes_id}</small> : null}</td><td>{r.applies_to}</td><td>{r.rule_name}</td>
                <td>{r.rule_type}{r.day_name ? ` (${r.day_name})` : ''}</td><td>{r.priority}</td><td>{r.valid_from} → {r.valid_to ?? 'open'}</td><td>{r.min_nights ?? ''}</td>
                <td className="num">{inr(r.nightly_rate)}</td>
                {!viewingPast && <td><div className="row nowrap">
                  <input style={{ width: 84 }} data-testid={`rate-input-${r.id}`} value={rates[r.id] ?? ''} placeholder={String(r.nightly_rate)}
                    onChange={(e) => setRates({ ...rates, [r.id]: e.target.value })} />
                  <button className="secondary" data-testid={`rate-save-${r.id}`} disabled={!rates[r.id]}
                    onClick={() => run(() => send('PUT', `/api/admin/pricing-rules/${r.id}`, ruleBody(r, { nightly_rate: rates[r.id] as unknown as number })), `Rate changed. Rule #${r.id} kept in history.`)}>Save</button>
                  <button className="secondary" onClick={() => run(() => api(`/api/admin/pricing-rules/${r.id}`, { method: 'DELETE' }), `Rule #${r.id} retired.`)}>Retire</button>
                </div></td>}
              </tr>
            ))}</tbody>
          </table>
          {!viewingPast && (
            <>
              <h3>Add a rule</h3>
              <div className="grid">
                <label className="field"><span className="lbl">Name</span><input data-testid="nr-name" value={newRule.rule_name} onChange={(e) => setNewRule({ ...newRule, rule_name: e.target.value })} /></label>
                <label className="field"><span className="lbl">Type</span>
                  <select data-testid="nr-type" value={newRule.rule_type} onChange={(e) => setNewRule({ ...newRule, rule_type: e.target.value })}>
                    {['BASE', 'WEEKDAY', 'WEEKEND', 'SPECIAL_DATE', 'SEASON', 'DATE_OVERRIDE'].map((t) => <option key={t}>{t}</option>)}
                  </select></label>
                <label className="field"><span className="lbl">Applies to</span>
                  <select data-testid="nr-room" value={newRule.room_id} onChange={(e) => setNewRule({ ...newRule, room_id: e.target.value })}>
                    <option value="">Whole resort (package)</option>
                    {rooms.data?.map((r) => <option key={r.id} value={r.id}>{r.room_name}</option>)}
                  </select></label>
                <label className="field"><span className="lbl">Priority</span><input data-testid="nr-priority" type="number" value={newRule.priority} onChange={(e) => setNewRule({ ...newRule, priority: e.target.value })} /></label>
                <label className="field"><span className="lbl">Valid from</span><input data-testid="nr-from" type="date" value={newRule.valid_from} onChange={(e) => setNewRule({ ...newRule, valid_from: e.target.value })} /></label>
                <label className="field"><span className="lbl">Valid to</span><input data-testid="nr-to" type="date" value={newRule.valid_to} onChange={(e) => setNewRule({ ...newRule, valid_to: e.target.value })} /></label>
                <label className="field"><span className="lbl">Nightly rate (₹)</span><input data-testid="nr-rate" type="number" value={newRule.nightly_rate} onChange={(e) => setNewRule({ ...newRule, nightly_rate: e.target.value })} /></label>
                <label className="field"><span className="lbl">Special date</span>
                  <select value={newRule.special_date_id} onChange={(e) => setNewRule({ ...newRule, special_date_id: e.target.value })}>
                    <option value="">—</option>{pl.data.special_dates.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
                  </select></label>
                <label className="field"><span className="lbl">Minimum nights</span><input type="number" value={newRule.min_nights} onChange={(e) => setNewRule({ ...newRule, min_nights: e.target.value })} /></label>
              </div>
              <button data-testid="nr-save" style={{ marginTop: 12 }} onClick={() => run(() => send('POST', '/api/admin/pricing-rules', {
                ...newRule, priority: Number(newRule.priority), room_id: newRule.room_id ? Number(newRule.room_id) : null, valid_to: nul(newRule.valid_to),
                day_of_week: newRule.day_of_week ? Number(newRule.day_of_week) : null, special_date_id: newRule.special_date_id ? Number(newRule.special_date_id) : null,
                min_nights: newRule.min_nights ? Number(newRule.min_nights) : null }), 'Rule added.')}>Add rule</button>
            </>
          )}
        </div>
      )}

      {pl.data && !viewingPast && (
        <div className="panel">
          <h2>Special dates</h2>
          <table><thead><tr><th>#</th><th>Type</th><th>Label</th><th>Dates</th></tr></thead>
            <tbody>{pl.data.special_dates.map((s) => <tr key={s.id}><td>{s.id}</td><td>{s.date_type}</td><td>{s.label}</td><td>{fmtDate(s.start_date)} – {fmtDate(s.end_date)}</td></tr>)}</tbody></table>
          <div className="row" style={{ marginTop: 10 }}>
            <select value={newSpecial.date_type} onChange={(e) => setNewSpecial({ ...newSpecial, date_type: e.target.value })}>
              {['FESTIVAL', 'LONG_WEEKEND', 'SEASON', 'PEAK', 'OVERRIDE'].map((t) => <option key={t}>{t}</option>)}</select>
            <input placeholder="Label" value={newSpecial.label} onChange={(e) => setNewSpecial({ ...newSpecial, label: e.target.value })} />
            <input type="date" value={newSpecial.start_date} onChange={(e) => setNewSpecial({ ...newSpecial, start_date: e.target.value })} />
            <input type="date" value={newSpecial.end_date} onChange={(e) => setNewSpecial({ ...newSpecial, end_date: e.target.value })} />
            <button className="secondary" onClick={() => run(() => send('POST', '/api/admin/special-dates', newSpecial), 'Special date added.')}>Add special date</button>
          </div>

          <h2 style={{ marginTop: 22 }}>Extra-guest charges (per guest per night, above standard occupancy)</h2>
          <table data-testid="guest-charges"><thead><tr><th>#</th><th>Guest type</th><th>Name</th><th>From</th><th className="num">Charge</th><th>Change</th></tr></thead>
            <tbody>{pl.data.guest_charges.map((g) => (
              <tr key={g.id}><td>{g.id}</td><td>{g.guest_type}</td><td>{g.rule_name}</td><td>{g.valid_from}</td><td className="num">{inr(g.charge_per_guest)}</td>
                <td><div className="row"><input style={{ width: 90 }} data-testid={`gc-input-${g.guest_type}`} value={rates[-g.id] ?? ''} placeholder={String(g.charge_per_guest)} onChange={(e) => setRates({ ...rates, [-g.id]: e.target.value })} />
                  <button className="secondary" data-testid={`gc-save-${g.guest_type}`} disabled={!rates[-g.id]} onClick={() => run(() => send('PUT', `/api/admin/guest-charges/${g.id}`, {
                    rule_name: g.rule_name, guest_type: g.guest_type, included_guest_count: g.included_guest_count, valid_from: g.valid_from, valid_to: g.valid_to, charge_per_guest: rates[-g.id] }), 'Extra-guest charge changed.')}>Save</button></div></td></tr>
            ))}</tbody></table>
        </div>
      )}

      <div className="panel">
        <h2>Taxes (added on top of the price)</h2>
        <p className="subtitle">The band is chosen on the value per room per night. To change a rate, end the old rule and add a new one from the change date. Rates to be confirmed by the accountant (open item 8).</p>
        {taxes.error && <ErrorPanel error={taxes.error} />}
        <table data-testid="tax-table"><thead><tr><th>#</th><th>Tax</th><th>Rate</th><th>Applies to</th><th>Band (per room-night)</th><th>Valid</th><th>SAC</th><th>Status</th></tr></thead>
          <tbody>{taxes.data?.map((t) => (
            <tr key={t.id}><td>{t.id}</td><td>{t.tax_name}</td><td>{Number(t.tax_rate)}%</td><td>{t.applies_to}</td>
              <td>{t.taxable_value_min !== null ? inr(t.taxable_value_min) : '0'} – {t.taxable_value_max !== null ? inr(t.taxable_value_max) : 'no limit'}</td>
              <td>{t.valid_from} → {t.valid_to ?? 'open'}</td><td>{t.sac_code}</td><td>{t.is_active ? 'Active' : 'Inactive'}</td></tr>
          ))}</tbody></table>
        <div className="row" style={{ marginTop: 10 }}>
          <input placeholder="Tax name" value={newTax.tax_name} onChange={(e) => setNewTax({ ...newTax, tax_name: e.target.value })} />
          <input placeholder="Rate %" style={{ width: 80 }} value={newTax.tax_rate} onChange={(e) => setNewTax({ ...newTax, tax_rate: e.target.value })} />
          <select value={newTax.applies_to} onChange={(e) => setNewTax({ ...newTax, applies_to: e.target.value })}>{['ALL', 'ACCOMMODATION', 'GUEST_CHARGE', 'FOOD', 'SERVICE'].map((a) => <option key={a}>{a}</option>)}</select>
          <input type="date" value={newTax.valid_from} onChange={(e) => setNewTax({ ...newTax, valid_from: e.target.value })} />
          <input placeholder="Band min" style={{ width: 90 }} value={newTax.taxable_value_min} onChange={(e) => setNewTax({ ...newTax, taxable_value_min: e.target.value })} />
          <input placeholder="Band max" style={{ width: 90 }} value={newTax.taxable_value_max} onChange={(e) => setNewTax({ ...newTax, taxable_value_max: e.target.value })} />
          <button className="secondary" onClick={() => run(() => send('POST', '/api/admin/tax-rules', { ...newTax, calculation_mode: 'EXCLUSIVE', taxable_value_min: nul(newTax.taxable_value_min), taxable_value_max: nul(newTax.taxable_value_max) }), 'Tax rule added.')}>Add tax rule</button>
        </div>
        <p className="subtitle" style={{ marginTop: 8 }}>Last refreshed {fmtDateTime(new Date().toISOString())}.</p>
      </div>
    </Page>
  )
}

type RoomType = { id: number; type_name: string; description: string | null; size_sqft: number | null; max_guests: number
  standard_guest_count: number | null; is_active: boolean; room_count: number; active_room_count: number }
type Whole = { property_type: string; whole_property_capacity: number | null; rooms_capacity: number; room_count: number }
const PROPERTY_TYPES = ['Resort', 'Villa', 'Farm house', 'Homestay', 'Cottage', 'Bungalow', 'Guest house']
const num = (s: string) => (s === '' ? null : Number(s))

/** CR-1 (1 Dec 2026): room types (size, persons per room, number of rooms), rooms, and the whole property. */
function RoomsSection({ run }: { run: (fn: () => Promise<unknown>, ok: string) => Promise<void> }) {
  const rooms = useApi<AdminRoom[]>('/api/admin/rooms')
  const types = useApi<RoomType[]>('/api/admin/room-types')
  const whole = useApi<Whole>('/api/admin/whole-property')
  const blankType = { type_name: '', description: '', size_sqft: '', max_guests: '', standard_guest_count: '', room_count: '1' }
  const [nt, setNt] = useState(blankType)
  const [addCount, setAddCount] = useState<Record<number, string>>({})
  const [wp, setWp] = useState<{ property_type: string; whole_property_capacity: string } | null>(null)
  const reloadAll = () => { rooms.reload(); types.reload(); whole.reload() }
  const go = async (fn: () => Promise<unknown>, ok: string) => { await run(fn, ok); reloadAll() }
  const w = wp ?? (whole.data ? { property_type: whole.data.property_type, whole_property_capacity: whole.data.whole_property_capacity?.toString() ?? '' } : null)

  return (
    <>
      <div className="panel" data-testid="room-types">
        <h2>Room types</h2>
        <p className="subtitle">A room type gives its size and the persons per room to each room added with it. Changing a type later does not change rooms already added; each room can be set on its own below.</p>
        {types.error && <ErrorPanel error={types.error} />}
        <table data-testid="room-types-table">
          <thead><tr><th>Room type</th><th>Size (sq ft)</th><th>Persons per room</th><th>Standard occupancy</th><th>Number of rooms</th><th>Active</th><th /><th>Add rooms</th></tr></thead>
          <tbody>{types.data?.map((t) => <TypeRow key={`${t.id}-${t.room_count}`} t={t}
            onSave={(b) => go(() => send('PUT', `/api/admin/room-types/${t.id}`, b), `Room type ${b.type_name} saved.`)}
            count={addCount[t.id] ?? '1'} setCount={(v) => setAddCount({ ...addCount, [t.id]: v })}
            onAdd={(n) => go(() => send('POST', `/api/admin/room-types/${t.id}/rooms`, { count: n }), `${n} room(s) of type ${t.type_name} added.`)} />)}</tbody>
        </table>
        <h3>New room type</h3>
        <div className="grid">
          <label className="field"><span className="lbl">Room type name</span><input data-testid="rt-name" placeholder="e.g. Deluxe Cottage" value={nt.type_name} onChange={(e) => setNt({ ...nt, type_name: e.target.value })} /></label>
          <label className="field"><span className="lbl">Size (sq ft)</span><input type="number" data-testid="rt-size" value={nt.size_sqft} onChange={(e) => setNt({ ...nt, size_sqft: e.target.value })} /></label>
          <label className="field"><span className="lbl">Persons per room</span><input type="number" data-testid="rt-persons" value={nt.max_guests} onChange={(e) => setNt({ ...nt, max_guests: e.target.value })} /></label>
          <label className="field"><span className="lbl">Standard occupancy (included in the rate)</span><input type="number" data-testid="rt-std" value={nt.standard_guest_count} onChange={(e) => setNt({ ...nt, standard_guest_count: e.target.value })} /></label>
          <label className="field"><span className="lbl">Number of rooms to add now</span><input type="number" min={0} max={50} data-testid="rt-count" value={nt.room_count} onChange={(e) => setNt({ ...nt, room_count: e.target.value })} /></label>
          <label className="field"><span className="lbl">Description (optional)</span><input data-testid="rt-desc" value={nt.description} onChange={(e) => setNt({ ...nt, description: e.target.value })} /></label>
        </div>
        <button style={{ marginTop: 12 }} data-testid="rt-add" onClick={() => go(async () => {
          await send('POST', '/api/admin/room-types', { type_name: nt.type_name, description: nt.description || null, size_sqft: num(nt.size_sqft),
            max_guests: num(nt.max_guests), standard_guest_count: num(nt.standard_guest_count), room_count: Number(nt.room_count || 0) })
          setNt(blankType)
        }, `Room type ${nt.type_name} added with ${Number(nt.room_count || 0)} room(s). Set their rates under Rate rules before they are booked.`)}>Add room type</button>
      </div>

      <div className="panel">
        <h2>Rooms</h2>
        {rooms.error && <ErrorPanel error={rooms.error} />}
        <table data-testid="rooms-table">
          <thead><tr><th>Code</th><th>Name</th><th>Room type</th><th>Size (sq ft)</th><th>Max guests</th><th>Standard occupancy (included in rate)</th><th>Active</th><th /></tr></thead>
          <tbody>{rooms.data?.map((r) => <RoomRow key={`${r.id}-${r.room_type_id}-${r.max_guests}`} room={r} types={types.data ?? []}
            onSave={(b) => go(() => send('PUT', `/api/admin/rooms/${r.id}`, b), `${b.room_name} saved.`)} />)}</tbody>
        </table>
      </div>

      {w && whole.data && (
        <div className="panel" data-testid="whole-property">
          <h2>Whole-property booking</h2>
          <p className="subtitle">When every room is booked together, guests book the whole property under this name. Capacity left empty = the rooms' total ({whole.data.rooms_capacity} guests in {whole.data.room_count} rooms).</p>
          <div className="row">
            <label className="field"><span className="lbl">Property type</span>
              <input list="property-types" data-testid="wp-type" value={w.property_type} onChange={(e) => setWp({ ...w, property_type: e.target.value })} />
              <datalist id="property-types">{PROPERTY_TYPES.map((p) => <option key={p} value={p} />)}</datalist></label>
            <label className="field"><span className="lbl">Guests when booked as a whole</span>
              <input type="number" min={1} data-testid="wp-capacity" placeholder={String(whole.data.rooms_capacity)} value={w.whole_property_capacity} onChange={(e) => setWp({ ...w, whole_property_capacity: e.target.value })} /></label>
            <button data-testid="wp-save" style={{ marginTop: 18 }} onClick={() => go(async () => {
              await send('PUT', '/api/admin/whole-property', { property_type: w.property_type, whole_property_capacity: num(w.whole_property_capacity) })
              setWp(null); refreshBranding()
            }, `Whole ${w.property_type.toLowerCase()} saved.`)}>Save</button>
          </div>
        </div>
      )}
    </>
  )
}

function TypeRow({ t, onSave, count, setCount, onAdd }: { t: RoomType; onSave: (b: Record<string, unknown>) => void; count: string
  setCount: (v: string) => void; onAdd: (n: number) => void }) {
  const [x, setX] = useState(t)
  const slug = t.type_name.replace(/\W+/g, '-')
  return (
    <tr data-testid={`rt-row-${slug}`}>
      <td><input value={x.type_name} onChange={(e) => setX({ ...x, type_name: e.target.value })} />{x.description && <><br /><small>{x.description}</small></>}</td>
      <td><input type="number" style={{ width: 90 }} value={x.size_sqft ?? ''} onChange={(e) => setX({ ...x, size_sqft: num(e.target.value) })} /></td>
      <td><input type="number" style={{ width: 70 }} value={x.max_guests} onChange={(e) => setX({ ...x, max_guests: Number(e.target.value) })} /></td>
      <td><input type="number" style={{ width: 70 }} value={x.standard_guest_count ?? ''} onChange={(e) => setX({ ...x, standard_guest_count: num(e.target.value) })} /></td>
      <td data-testid={`rt-count-${slug}`}>{t.room_count}{t.active_room_count !== t.room_count ? <small> ({t.active_room_count} active)</small> : null}</td>
      <td><input type="checkbox" checked={x.is_active} onChange={(e) => setX({ ...x, is_active: e.target.checked })} /></td>
      <td><button className="secondary" onClick={() => onSave({ type_name: x.type_name, description: x.description, size_sqft: x.size_sqft,
        max_guests: x.max_guests, standard_guest_count: x.standard_guest_count, is_active: x.is_active })}>Save</button></td>
      <td><div className="row nowrap"><input type="number" min={1} max={50} style={{ width: 60 }} data-testid={`rt-add-count-${slug}`} value={count} onChange={(e) => setCount(e.target.value)} />
        <button className="secondary" data-testid={`rt-add-rooms-${slug}`} onClick={() => onAdd(Number(count || 1))}>Add</button></div></td>
    </tr>
  )
}

function RoomRow({ room, types, onSave }: { room: AdminRoom; types: RoomType[]; onSave: (b: Omit<AdminRoom, 'id'>) => void }) {
  const [r, setR] = useState(room)
  return (
    <tr>
      <td>{r.room_code}</td>
      <td><input data-testid={`room-name-${r.room_code}`} value={r.room_name} onChange={(e) => setR({ ...r, room_name: e.target.value })} /></td>
      <td><select data-testid={`room-type-${r.room_code}`} value={r.room_type_id ?? ''} onChange={(e) => setR({ ...r, room_type_id: num(e.target.value) })}>
        <option value="">—</option>{types.map((t) => <option key={t.id} value={t.id}>{t.type_name}</option>)}</select></td>
      <td><input type="number" style={{ width: 90 }} data-testid={`room-size-${r.room_code}`} value={r.size_sqft ?? ''} onChange={(e) => setR({ ...r, size_sqft: num(e.target.value) })} /></td>
      <td><input type="number" style={{ width: 80 }} data-testid={`room-max-${r.room_code}`} value={r.max_guests} onChange={(e) => setR({ ...r, max_guests: Number(e.target.value) })} /></td>
      <td><input type="number" style={{ width: 80 }} data-testid={`room-std-${r.room_code}`} value={r.standard_guest_count ?? ''} onChange={(e) => setR({ ...r, standard_guest_count: e.target.value ? Number(e.target.value) : null })} /></td>
      <td><input type="checkbox" data-testid={`room-active-${r.room_code}`} checked={r.is_active} onChange={(e) => setR({ ...r, is_active: e.target.checked })} /></td>
      <td><button className="secondary" data-testid={`room-save-${r.room_code}`} onClick={() => { const { id: _id, ...body } = r; onSave(body) }}>Save</button></td>
    </tr>
  )
}
