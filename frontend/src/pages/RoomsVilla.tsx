// Change requests of 4 Dec 2026: rooms and their capacity, and the whole villa's capacity and rent per night,
// next to the "Rooms can be booked separately" setting on Resort configuration. Rents are pricing rules for the
// whole property (room_id empty); a change closes the old rule and adds a new one, so history is kept (A9.3).
import { useState } from 'react'
import { ApiError, send } from '../api'
import { fmtDate, todayIST } from '../booking'
import { ErrorPanel, inr, refreshBranding, useApi } from '../ui'

type AdminRoom = { id: number; room_code: string; room_name: string; max_guests: number; standard_guest_count: number | null
  sort_order: number; is_active: boolean; room_type_id: number | null; size_sqft: number | null }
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
const nextCode = (rooms: AdminRoom[]) => {
  const used = new Set(rooms.map((r) => r.room_code))
  let i = rooms.length + 1
  while (used.has(`R${i}`)) i++
  return `R${i}`
}

export default function RoomsVilla({ separately }: { separately: boolean }) {
  const today = todayIST()
  const rooms = useApi<AdminRoom[]>('/api/admin/rooms')
  const whole = useApi<Whole>('/api/admin/whole-property')
  const pl = useApi<PriceList>(`/api/admin/price-list?start=${today}&days=1`)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [newRoom, setNewRoom] = useState({ room_name: '', max_guests: '', standard_guest_count: '' })
  const [capacity, setCapacity] = useState<string | null>(null)
  const [rents, setRents] = useState<Record<number, string>>({})
  const [firstRent, setFirstRent] = useState({ weekday: '', weekend: '' })

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null)
    try {
      await fn()
      setMsg({ ok: true, text: ok })
      rooms.reload(); whole.reload(); pl.reload(); refreshBranding()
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
      <h2>Rooms and whole {property}</h2>
      <p className="subtitle" data-testid="rooms-villa-mode">
        {separately
          ? `Rooms can be booked separately: each active room below can be booked on its own, or all together as the whole ${property}.`
          : `Rooms are not booked separately: guests book the whole ${property}. The rooms below make up its capacity.`}
      </p>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="rooms-villa-message">{msg.text}</div>}
      {(rooms.error || whole.error || pl.error) && <ErrorPanel error={(rooms.error || whole.error || pl.error)!} />}

      <h3>Rooms</h3>
      <table className="middle" data-testid="cfg-rooms-table">
        <thead><tr><th>Code</th><th>Room name</th><th>Capacity (guests)</th><th>Included in the rate</th><th>Active</th><th /></tr></thead>
        <tbody>
          {rooms.data?.map((r) => <RoomLine key={`${r.id}-${r.max_guests}-${r.is_active}`} room={r}
            onSave={(b) => run(() => send('PUT', `/api/admin/rooms/${r.id}`, b), `${b.room_name} saved.`)} />)}
          <tr data-testid="cfg-room-new">
            <td>{rooms.data ? nextCode(rooms.data) : ''}</td>
            <td><input placeholder="e.g. Garden room" data-testid="cfg-room-new-name" value={newRoom.room_name}
              onChange={(e) => setNewRoom({ ...newRoom, room_name: e.target.value })} /></td>
            <td><input type="number" min={1} style={{ width: 90 }} placeholder="Guests" data-testid="cfg-room-new-max" value={newRoom.max_guests}
              onChange={(e) => setNewRoom({ ...newRoom, max_guests: e.target.value })} /></td>
            <td><input type="number" min={1} style={{ width: 90 }} placeholder="Optional" data-testid="cfg-room-new-std" value={newRoom.standard_guest_count}
              onChange={(e) => setNewRoom({ ...newRoom, standard_guest_count: e.target.value })} /></td>
            <td />
            <td><button data-testid="cfg-room-add" disabled={!newRoom.room_name.trim() || !newRoom.max_guests || !rooms.data}
              onClick={() => run(async () => {
                await send('POST', '/api/admin/rooms', { room_code: nextCode(rooms.data!), room_name: newRoom.room_name.trim(),
                  max_guests: Number(newRoom.max_guests), standard_guest_count: num(newRoom.standard_guest_count),
                  sort_order: rooms.data!.length + 1 })
                setNewRoom({ room_name: '', max_guests: '', standard_guest_count: '' })
              }, `Room ${newRoom.room_name.trim()} added. Give it a nightly rate under Rooms & pricing before it is booked on its own.`)}>Add room</button></td>
          </tr>
        </tbody>
      </table>

      {whole.data && (
        <>
          <h3>Whole {property}: capacity</h3>
          <div className="row">
            <label className="field">
              <span className="lbl">Guests when booked as a whole</span>
              <input type="number" min={1} style={{ width: 160 }} data-testid="cfg-whole-capacity" placeholder={String(whole.data.rooms_capacity)}
                value={cap} onChange={(e) => setCapacity(e.target.value)} />
              <small>Empty = the rooms' total ({whole.data.rooms_capacity} guests in {whole.data.room_count} rooms)</small>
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
          Tonight ({fmtDate(tonight.date)}): <strong>{tonight.whole_resort ? inr(tonight.whole_resort.rate) : `${inr(roomsTonight ?? 0)} (sum of the room rates)`}</strong>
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
          <p className="subtitle" data-testid="cfg-rent-not-set">No total rent is set for the whole {property}: its price is the sum of the room rates. Set it here:</p>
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
      <p className="subtitle" style={{ marginTop: 8 }}>Festival and season rents, and room rates, are under Rooms &amp; pricing &gt; Rate rules.</p>
    </div>
  )
}

function RoomLine({ room, onSave }: { room: AdminRoom; onSave: (b: Omit<AdminRoom, 'id'>) => void }) {
  const [r, setR] = useState(room)
  return (
    <tr data-testid={`cfg-room-${r.room_code}`}>
      <td>{r.room_code}</td>
      <td><input data-testid={`cfg-room-name-${r.room_code}`} value={r.room_name} onChange={(e) => setR({ ...r, room_name: e.target.value })} /></td>
      <td><input type="number" min={1} style={{ width: 90 }} data-testid={`cfg-room-max-${r.room_code}`} value={r.max_guests}
        onChange={(e) => setR({ ...r, max_guests: Number(e.target.value) })} /></td>
      <td><input type="number" min={1} style={{ width: 90 }} data-testid={`cfg-room-std-${r.room_code}`} value={r.standard_guest_count ?? ''}
        onChange={(e) => setR({ ...r, standard_guest_count: e.target.value ? Number(e.target.value) : null })} /></td>
      <td><input type="checkbox" data-testid={`cfg-room-active-${r.room_code}`} checked={r.is_active} onChange={(e) => setR({ ...r, is_active: e.target.checked })} /></td>
      <td><button className="secondary" data-testid={`cfg-room-save-${r.room_code}`} onClick={() => { const { id: _id, ...body } = r; onSave(body) }}>Save</button></td>
    </tr>
  )
}
