// Change requests of 4 Dec 2026: the whole villa's capacity and rent per night on Resort configuration.
// 9 Dec 2026: the villa is let only as a whole, so the room list and the room-split setting were removed from here. Rents are pricing rules for the
// whole property (room_id empty); a change closes the old rule and adds a new one, so history is kept (A9.3).
import { useState } from 'react'
import { ApiError, send } from '../api'
import { fmtDate, todayIST } from '../booking'
import { ErrorPanel, inr, refreshBranding, useApi } from '../ui'

type Rule = { id: number; rule_name: string; rule_type: string; priority: number; valid_from: string; valid_to: string | null
  day_of_week: number | null; nightly_rate: number; special_date_id: number | null; min_nights: number | null; room_id: number | null }
type PriceList = {
  nights: { date: string; rooms: Record<string, { rate: number } | null>; whole_resort: { rate: number; rule: string } | null }[]
  rules: Rule[]; special_dates: { id: number; label: string; start_date: string; end_date: string }[]
}
type Whole = { property_type: string; whole_property_capacity: number | null; rooms_capacity: number; room_count: number }

const RULE_KEYS = ['rule_name', 'rule_type', 'priority', 'valid_from', 'valid_to', 'day_of_week', 'nightly_rate', 'special_date_id', 'min_nights', 'room_id'] as const
const ruleBody = (r: Rule, change: Partial<Rule>) => Object.fromEntries(RULE_KEYS.map((k) => [k, (change as Record<string, unknown>)[k] ?? r[k]]))
const num = (s: string) => (s === '' ? null : Number(s))

export default function RoomsVilla() {
  const today = todayIST()
  const whole = useApi<Whole>('/api/admin/whole-property')
  const pl = useApi<PriceList>(`/api/admin/price-list?start=${today}&days=1`)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [capacity, setCapacity] = useState<string | null>(null)
  const [rents, setRents] = useState<Record<number, string>>({})
  const [firstRent, setFirstRent] = useState({ weekday: '', weekend: '' })

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null)
    try {
      await fn()
      setMsg({ ok: true, text: ok })
      whole.reload(); pl.reload(); refreshBranding()
    } catch (e) {
      setMsg({ ok: false, text: (e as ApiError).message })
    }
  }

  const property = (whole.data?.property_type ?? 'Villa').toLowerCase()
  const packageRules = (pl.data?.rules ?? []).filter((r) => r.room_id === null)
  const specialLabel = (id: number | null) => pl.data?.special_dates.find((s) => s.id === id)?.label
  const tonight = pl.data?.nights[0]
  const roomsTonight = tonight ? Object.values(tonight.rooms).reduce((a, r) => a + (r ? Number(r.rate) : 0), 0) : null
  const appliesTo = (r: Rule) => r.rule_type === 'WEEKDAY' ? 'Sunday to Thursday nights'
    : r.rule_type === 'WEEKEND' ? 'Friday and Saturday nights'
    : r.rule_type === 'BASE' ? 'Every night'
    : (r.rule_type === 'SPECIAL_DATE' || r.rule_type === 'SEASON') ? `${specialLabel(r.special_date_id) ?? 'Special dates'}`
    : r.rule_name
  const cap = capacity ?? (whole.data?.whole_property_capacity?.toString() ?? '')

  return (
    <div className="panel" data-testid="rooms-villa">
      <h2>Whole {property}</h2>
      <p className="subtitle" data-testid="rooms-villa-mode">Guests and staff book the whole {property} only.</p>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="rooms-villa-message">{msg.text}</div>}
      {(whole.error || pl.error) && <ErrorPanel error={(whole.error || pl.error)!} />}

      {whole.data && (
        <>
          <h3>Whole {property}: capacity</h3>
          <div className="row">
            <label className="field">
              <span className="lbl">Guests when booked as a whole</span>
              <input type="number" min={1} style={{ width: 160 }} data-testid="cfg-whole-capacity" placeholder={String(whole.data.rooms_capacity)}
                value={cap} onChange={(e) => setCapacity(e.target.value)} />
              <small>Empty = {whole.data.rooms_capacity} guests (the total of its rooms)</small>
            </label>
            <button className="secondary" data-testid="cfg-whole-capacity-save" onClick={() => run(async () => {
              await send('PUT', '/api/admin/whole-property', { property_type: whole.data!.property_type, whole_property_capacity: num(cap) })
              setCapacity(null)
            }, `Whole ${property} capacity saved.`)}>Save capacity</button>
          </div>
        </>
      )}

      <h3>Whole {property}: total rent per night</h3>
      {tonight && (
        <p data-testid="cfg-rent-tonight">
          Tonight ({fmtDate(tonight.date)}): <strong>{tonight.whole_resort ? inr(tonight.whole_resort.rate) : `${inr(roomsTonight ?? 0)} (no villa rent set)`}</strong>
          {tonight.whole_resort ? ` · ${tonight.whole_resort.rule}` : ''}. Tax, extra guests and meals are added to the rent in the quote.
        </p>
      )}
      {packageRules.length > 0 ? (
        <table className="middle" data-testid="cfg-rent-table">
          <thead><tr><th>Rent</th><th>Applies to</th><th>From</th><th className="num">Rent per night</th><th /></tr></thead>
          <tbody>{packageRules.map((r) => (
            <tr key={r.id} data-testid={`cfg-rent-${r.rule_type}`}>
              <td>{r.rule_name}</td><td>{appliesTo(r)}{r.min_nights ? ` · min ${r.min_nights} nights` : ''}</td>
              <td>{fmtDate(r.valid_from)}{r.valid_to ? ` – ${fmtDate(r.valid_to)}` : ''}</td>
              <td className="num"><input type="number" min={0} style={{ width: 120 }} data-testid={`cfg-rent-rate-${r.id}`}
                value={rents[r.id] ?? String(Number(r.nightly_rate))} onChange={(e) => setRents({ ...rents, [r.id]: e.target.value })} /></td>
              <td><button className="secondary" data-testid={`cfg-rent-save-${r.id}`}
                disabled={rents[r.id] === undefined || Number(rents[r.id]) === Number(r.nightly_rate)}
                onClick={() => run(async () => {
                  await send('PUT', `/api/admin/pricing-rules/${r.id}`, ruleBody(r, { nightly_rate: rents[r.id] as unknown as number }))
                  setRents((x) => { const { [r.id]: _drop, ...rest } = x; return rest })
                }, `${r.rule_name} changed to ${inr(Number(rents[r.id]))} per night. The old rent is kept in the price history.`)}>Save</button></td>
            </tr>
          ))}</tbody>
        </table>
      ) : (
        <>
          <p className="subtitle" data-testid="cfg-rent-not-set">No rent is set for the whole {property} yet. Set it here:</p>
          <div className="row">
            <label className="field"><span className="lbl">Sunday to Thursday nights (₹)</span>
              <input type="number" min={0} data-testid="cfg-rent-new-weekday" value={firstRent.weekday} onChange={(e) => setFirstRent({ ...firstRent, weekday: e.target.value })} /></label>
            <label className="field"><span className="lbl">Friday and Saturday nights (₹)</span>
              <input type="number" min={0} data-testid="cfg-rent-new-weekend" value={firstRent.weekend} onChange={(e) => setFirstRent({ ...firstRent, weekend: e.target.value })} /></label>
            <button data-testid="cfg-rent-new-save" disabled={!firstRent.weekday || !firstRent.weekend} onClick={() => run(async () => {
              const base = { valid_from: today, valid_to: null, day_of_week: null, special_date_id: null, min_nights: null, room_id: null }
              await send('POST', '/api/admin/pricing-rules', { ...base, rule_name: `Whole ${property} weekday`, rule_type: 'WEEKDAY', priority: 10, nightly_rate: firstRent.weekday })
              await send('POST', '/api/admin/pricing-rules', { ...base, rule_name: `Whole ${property} weekend`, rule_type: 'WEEKEND', priority: 20, nightly_rate: firstRent.weekend })
              setFirstRent({ weekday: '', weekend: '' })
            }, `Whole ${property} rent set.`)}>Set rent</button>
          </div>
        </>
      )}
      <p className="subtitle" style={{ marginTop: 8 }}>Festival and season rents are under Villa &amp; pricing &gt; Rate rules.</p>
    </div>
  )
}
