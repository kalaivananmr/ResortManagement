// Administrator: the whole villa, price list (with history "as of"), special dates, extra-guest charges and taxes
// (A9, A9.3, A10, decisions of 28 Nov 2026). Rates are never edited in place: a change closes the old
// row and adds a new one, so the price list on any past date can be reproduced.
import { useState } from 'react'
import { ApiError, api, send } from '../api'
import { fmtDate, todayIST } from '../booking'
import { ErrorPanel, Page, fmtDateTime, inr, refreshBranding, useApi, useBranding, useScrollIntoView } from '../ui'

type Rule = { id: number; rule_name: string; rule_type: string; priority: number; valid_from: string; valid_to: string | null; day_of_week: number | null
  nightly_rate: number; special_date_id: number | null; min_nights: number | null; room_id: number | null; applies_to: string; day_name: string | null; recorded_at: string; supersedes_id: number | null }
type Special = { id: number; date_type: string; label: string; start_date: string; end_date: string }
type GuestCharge = { id: number; rule_name: string; guest_type: string; included_guest_count: number; charge_per_guest: number; valid_from: string; valid_to: string | null }
type PriceList = {
  rooms: { id: number; name: string }[]
  nights: { date: string; day: string; rooms: Record<string, { rate: number; rule: string; min_nights: number | null } | null>; whole_resort: { rate: number; rule: string } | null; extra_adult: number | null; extra_child: number | null }[]
  rules: Rule[]; special_dates: Special[]; guest_charges: GuestCharge[]
}
type Band = { id: number; age_from: number; age_to: number; charge_per_night: number; label: string | null; free: boolean }
type Bands = { child_max_age: number; free_child_max_age: number | null; bands: Band[] }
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
  const cfgs = useApi<{ current_id: number; versions: { id: number; gst_enabled: boolean }[] }>('/api/admin/configuration')
  const gstOff = cfgs.data?.versions.find((v) => v.id === cfgs.data!.current_id)?.gst_enabled === false
  const bands = useApi<Bands>('/api/admin/child-age-charges')
  const [newBand, setNewBand] = useState({ age_from: '', age_to: '', charge_per_night: '', label: '' })
  // 9 Dec 2026: the villa is let only as a whole; rooms and room rates are no longer shown.
  const brand = useBranding()
  const villa = `Whole ${(brand?.property_type ?? 'villa').toLowerCase()}`
  const [rates, setRates] = useState<Record<number, string>>({})
  const [newRule, setNewRule] = useState({ rule_name: '', rule_type: 'DATE_OVERRIDE', priority: '90', room_id: '', valid_from: todayIST(), valid_to: '', day_of_week: '', nightly_rate: '', special_date_id: '', min_nights: '' })
  const [newSpecial, setNewSpecial] = useState({ date_type: 'FESTIVAL', label: '', start_date: todayIST(), end_date: todayIST() })
  const [newTax, setNewTax] = useState({ tax_name: '', tax_rate: '', applies_to: 'ALL', valid_from: todayIST(), taxable_value_min: '', taxable_value_max: '', sac_code: '996311' })

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null)
    try {
      await fn()
      setMsg({ ok: true, text: ok })
      pl.reload(); taxes.reload(); bands.reload(); cfgs.reload()
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
    }
  }
  const nul = (s: string) => (s === '' ? null : s)
  const viewingPast = Boolean(asOf)

  return (
    <Page title="Villa & pricing" subtitle="The villa is booked as a whole. Tax is added on top of the price; totals are rounded to the nearest ₹10.">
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
                <tr><td><strong>{villa}</strong></td>{pl.data.nights.map((n) => <td key={n.date} title={n.whole_resort?.rule}>{n.whole_resort ? inr(n.whole_resort.rate) : '—'}</td>)}</tr>
                <tr><td>Extra bed adult / child</td>{pl.data.nights.map((n) => <td key={n.date}><small>{inr(n.extra_adult)} / {inr(n.extra_child)}</small></td>)}</tr>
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
            <tbody>{pl.data.rules.filter((r) => r.room_id === null).map((r) => (
              <tr key={r.id}><td>{r.id}{r.supersedes_id ? <small><br />replaces #{r.supersedes_id}</small> : null}</td><td>{villa}</td><td>{r.rule_name}</td>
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

          <h2 style={{ marginTop: 22 }}>Extra bed charges (per guest per night, above standard occupancy)</h2>
          <p className="subtitle">Guests above the standard occupancy (Resort configuration) need an extra bed: each adult pays the ADULT charge, each child of a chargeable age pays the charge of their age band below (or the CHILD charge when no band covers the age).</p>
          <table data-testid="guest-charges"><thead><tr><th>#</th><th>Guest type</th><th>Name</th><th>From</th><th className="num">Charge</th><th>Change</th></tr></thead>
            <tbody>{pl.data.guest_charges.map((g) => (
              <tr key={g.id}><td>{g.id}</td><td>{g.guest_type}</td><td>{g.rule_name}</td><td>{g.valid_from}</td><td className="num">{inr(g.charge_per_guest)}</td>
                <td><div className="row"><input style={{ width: 90 }} data-testid={`gc-input-${g.guest_type}`} value={rates[-g.id] ?? ''} placeholder={String(g.charge_per_guest)} onChange={(e) => setRates({ ...rates, [-g.id]: e.target.value })} />
                  <button className="secondary" data-testid={`gc-save-${g.guest_type}`} disabled={!rates[-g.id]} onClick={() => run(() => send('PUT', `/api/admin/guest-charges/${g.id}`, {
                    rule_name: g.rule_name, guest_type: g.guest_type, included_guest_count: g.included_guest_count, valid_from: g.valid_from, valid_to: g.valid_to, charge_per_guest: rates[-g.id] }), 'Extra-guest charge changed.')}>Save</button></div></td></tr>
            ))}</tbody></table>

          <h2 style={{ marginTop: 22 }}>Child charges by age</h2>
          <p className="subtitle">What a child pays per night for an extra bed, by age. Charge 0 = free (a free child never counts as an extra guest). Guests older than {bands.data?.child_max_age ?? '…'} are adults (Resort configuration &gt; Child maximum age).{bands.data && bands.data.bands.length === 0 ? ` No bands yet: children are free up to age ${bands.data.free_child_max_age ?? '—'} and pay the CHILD charge above it.` : ''}</p>
          {bands.error && <ErrorPanel error={bands.error} />}
          <table data-testid="child-bands"><thead><tr><th>Ages</th><th>Label</th><th className="num">Per night</th><th>Change</th><th /></tr></thead>
            <tbody>{bands.data?.bands.map((b) => (
              <tr key={b.id} data-testid={`band-${b.age_from}-${b.age_to}`}><td>{b.age_from === b.age_to ? b.age_from : `${b.age_from} – ${b.age_to}`} years</td><td>{b.label ?? '—'}</td>
                <td className="num">{b.free ? <span className="badge ok">Free</span> : inr(b.charge_per_night)}</td>
                <td><div className="row"><input style={{ width: 90 }} data-testid={`band-input-${b.id}`} value={rates[-100000 - b.id] ?? ''} placeholder={String(b.charge_per_night)} onChange={(e) => setRates({ ...rates, [-100000 - b.id]: e.target.value })} />
                  <button className="secondary" data-testid={`band-save-${b.id}`} disabled={!rates[-100000 - b.id]} onClick={() => run(() => send('PUT', `/api/admin/child-age-charges/${b.id}`, {
                    age_from: b.age_from, age_to: b.age_to, label: b.label, charge_per_night: rates[-100000 - b.id] }), 'Child charge changed.')}>Save</button></div></td>
                <td><button className="secondary" data-testid={`band-remove-${b.id}`} onClick={() => run(() => send('DELETE', `/api/admin/child-age-charges/${b.id}`, undefined), 'Age band removed (kept in the history).')}>Remove</button></td></tr>
            ))}</tbody></table>
          <div className="row" style={{ marginTop: 10 }}>
            <input data-testid="band-from" placeholder="Age from" style={{ width: 90 }} value={newBand.age_from} onChange={(e) => setNewBand({ ...newBand, age_from: e.target.value })} />
            <input data-testid="band-to" placeholder="Age to" style={{ width: 90 }} value={newBand.age_to} onChange={(e) => setNewBand({ ...newBand, age_to: e.target.value })} />
            <input data-testid="band-charge" placeholder="₹ per night (0 = free)" style={{ width: 170 }} value={newBand.charge_per_night} onChange={(e) => setNewBand({ ...newBand, charge_per_night: e.target.value })} />
            <input data-testid="band-label" placeholder="Label (optional)" value={newBand.label} onChange={(e) => setNewBand({ ...newBand, label: e.target.value })} />
            <button className="secondary" data-testid="band-add" disabled={newBand.age_from === '' || newBand.age_to === '' || newBand.charge_per_night === ''}
              onClick={async () => { await run(() => send('POST', '/api/admin/child-age-charges', { age_from: Number(newBand.age_from), age_to: Number(newBand.age_to), charge_per_night: newBand.charge_per_night, label: newBand.label || null }), 'Age band added.'); setNewBand({ age_from: '', age_to: '', charge_per_night: '', label: '' }) }}>Add age band</button>
          </div>
        </div>
      )}

      <div className="panel">
        <h2>Taxes (added on top of the price)</h2>
        <div className="row" style={{ margin: '6px 0 10px', alignItems: 'center' }} data-testid="gst-switch">
          <strong>GST on new quotes and bookings:</strong>
          <span className={`badge ${gstOff ? 'bad' : 'ok'}`} data-testid="gst-state">{cfgs.data ? (gstOff ? 'Removed (no GST)' : 'Added') : '…'}</span>
          {cfgs.data && (gstOff
            ? <button data-testid="gst-add" onClick={() => run(() => send('PUT', '/api/admin/gst', { gst_enabled: true }), 'GST added: new quotes and bookings include GST.')}>Add GST</button>
            : <button className="secondary" data-testid="gst-remove" onClick={() => {
                if (window.confirm('Remove GST from new quotes and bookings? Bookings already made keep their GST. The tax rules below stay for when GST is added again.'))
                  run(() => send('PUT', '/api/admin/gst', { gst_enabled: false }), 'GST removed: new quotes and bookings have no GST.')
              }}>Remove GST</button>)}
        </div>
        {gstOff && <div className="banner warn" data-testid="gst-off">GST is switched off (also under Resort configuration &gt; Charge GST): no tax is added to new quotes and bookings.</div>}
        <p className="subtitle">The band is chosen on the value per night. To change a rate, end the old rule and add a new one from the change date. Rates to be confirmed by the accountant (open item 8).</p>
        {taxes.error && <ErrorPanel error={taxes.error} />}
        <table data-testid="tax-table"><thead><tr><th>#</th><th>Tax</th><th>Rate</th><th>Applies to</th><th>Band (per night)</th><th>Valid</th><th>SAC</th><th>Status</th><th /></tr></thead>
          <tbody>{taxes.data?.map((t) => (
            <tr key={t.id}><td>{t.id}</td><td>{t.tax_name}</td><td>{Number(t.tax_rate)}%</td><td>{t.applies_to}</td>
              <td>{t.taxable_value_min !== null ? inr(t.taxable_value_min) : '0'} – {t.taxable_value_max !== null ? inr(t.taxable_value_max) : 'no limit'}</td>
              <td>{t.valid_from} → {t.valid_to ?? 'open'}</td><td>{t.sac_code}</td><td>{t.is_active ? 'Active' : 'Inactive'}</td>
              <td>{t.is_active && <button className="secondary" data-testid={`tax-remove-${t.id}`} onClick={() => {
                if (window.confirm(`Remove ${t.tax_name} (${Number(t.tax_rate)}%)? It stops applying to new quotes and bookings; bookings already made keep it.`))
                  run(() => send('POST', `/api/admin/tax-rules/${t.id}/end`, { deactivate: true }), `${t.tax_name} removed. It is kept in the history.`)
              }}>Remove</button>}</td></tr>
          ))}</tbody></table>
        <div className="row" style={{ marginTop: 10 }}>
          <input placeholder="Tax name" value={newTax.tax_name} onChange={(e) => setNewTax({ ...newTax, tax_name: e.target.value })} />
          <input placeholder="Rate %" style={{ width: 80 }} value={newTax.tax_rate} onChange={(e) => setNewTax({ ...newTax, tax_rate: e.target.value })} />
          <select value={newTax.applies_to} onChange={(e) => setNewTax({ ...newTax, applies_to: e.target.value })}>{['ALL', 'ACCOMMODATION', 'GUEST_CHARGE', 'FOOD', 'SERVICE', 'CORPORATE'].map((a) => <option key={a} value={a}>{a === 'CORPORATE' ? 'CORPORATE (corporate package)' : a}</option>)}</select>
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

type Whole = { property_type: string; whole_property_capacity: number | null; rooms_capacity: number; room_count: number }
const PROPERTY_TYPES = ['Resort', 'Villa', 'Farm house', 'Homestay', 'Cottage', 'Bungalow', 'Guest house']
const num = (s: string) => (s === '' ? null : Number(s))

/** CR-1 (1 Dec 2026) the whole property; 9 Dec 2026: room types and rooms are no longer shown (whole villa only). */
function RoomsSection({ run }: { run: (fn: () => Promise<unknown>, ok: string) => Promise<void> }) {
  const whole = useApi<Whole>('/api/admin/whole-property')
  const [wp, setWp] = useState<{ property_type: string; whole_property_capacity: string } | null>(null)
  const reloadAll = () => { whole.reload() }
  const go = async (fn: () => Promise<unknown>, ok: string) => { await run(fn, ok); reloadAll() }
  const w = wp ?? (whole.data ? { property_type: whole.data.property_type, whole_property_capacity: whole.data.whole_property_capacity?.toString() ?? '' } : null)

  return (
    <>
      {w && whole.data && (
        <div className="panel" data-testid="whole-property">
          <h2>Whole-property booking</h2>
          <p className="subtitle">Guests book the whole property under this name. Capacity left empty = {whole.data.rooms_capacity} guests.</p>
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
