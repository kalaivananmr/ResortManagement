// Shared booking UI: stay form (dates, rooms, guests) and the itemised price breakdown (A9.2).
import { useEffect, useState } from 'react'
import { get } from './api'
import { inr, useBranding } from './ui'

export type Room = { id: number; code: string; name: string; max_guests: number; standard_guest_count: number | null
  room_type?: string | null; size_sqft?: number | null }
export type Stay = {
  check_in: string
  check_out: string
  room_ids: number[]
  whole_resort: boolean
  adults: number
  child_ages: number[]
}
type Line = {
  service_date: string
  line_type: string
  description: string
  quantity: number
  unit_amount: number
  line_total: number
  tax_amount: number
  discount_amount?: number
}
export type Quote = {
  check_in: string
  check_out: string
  nights: number
  whole_resort: boolean
  rooms: { id: number; name: string }[]
  guests: { adults: number; children: number; free_children: number; total: number }
  occupancy: { standard_guest_count: number; extra_adults: number; extra_children: number }
  lines: Line[]
  subtotal: number
  discount_total?: number
  discount?: { source: string; code: string | null; name: string; amount: number; percent_of_stay: number
    mobile_bound?: boolean; mobile_checked?: boolean; expires_on?: string | null } | null
  stay_value_before_discount?: number
  tax_total: number
  total_before_rounding: number
  rounding_adjustment: number
  total: number
  tax_summary: { tax_name: string; rate: number; amount: number }[]
  payment_options: Record<'ADVANCE' | 'FULL', { pay_now: number; balance: number; non_refundable: number }>
  non_refundable_amount: number
  balance_note: string | null
  valid_until: string
  available?: boolean
  unavailable_room_ids?: number[]
}

const addDays = (iso: string, n: number) => {
  const d = new Date(iso + 'T00:00:00')
  d.setDate(d.getDate() + n)
  return d.toLocaleDateString('en-CA')
}
export const todayIST = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
export const defaultStay = (): Stay => {
  const ci = addDays(todayIST(), 14)
  return { check_in: ci, check_out: addDays(ci, 1), room_ids: [], whole_resort: false, adults: 2, child_ages: [] }
}
export const fmtDate = (iso: string) =>
  new Date(iso + 'T00:00:00').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })

export function useRooms() {
  const [rooms, setRooms] = useState<Room[]>([])
  useEffect(() => {
    get<Room[]>('/api/rooms').then(setRooms).catch(() => setRooms([]))
  }, [])
  return rooms
}

export function StayForm({ value, onChange, rooms }: { value: Stay; onChange: (s: Stay) => void; rooms: Room[] }) {
  const brand = useBranding()
  const [ages, setAges] = useState(value.child_ages.join(', '))
  const set = (p: Partial<Stay>) => onChange({ ...value, ...p })
  const toggle = (id: number) =>
    set({ whole_resort: false, room_ids: value.room_ids.includes(id) ? value.room_ids.filter((x) => x !== id) : [...value.room_ids, id] })
  return (
    <div className="stay-form">
      <div className="row">
        <label className="field">
          <span className="lbl">Check-in</span>
          <input type="date" data-testid="check-in" value={value.check_in}
            onChange={(e) => set({ check_in: e.target.value, check_out: value.check_out <= e.target.value ? addDays(e.target.value, 1) : value.check_out })} />
        </label>
        <label className="field">
          <span className="lbl">Check-out</span>
          <input type="date" data-testid="check-out" value={value.check_out} onChange={(e) => set({ check_out: e.target.value })} />
        </label>
        <label className="field">
          <span className="lbl">Adults</span>
          <input type="number" min={1} data-testid="adults" value={value.adults} style={{ width: 90 }}
            onChange={(e) => set({ adults: Number(e.target.value) })} />
        </label>
        <label className="field" style={{ flex: 1 }}>
          <span className="lbl">Children's ages</span>
          <input data-testid="child-ages" placeholder="e.g. 8, 4" value={ages}
            onChange={(e) => {
              setAges(e.target.value)
              set({ child_ages: e.target.value.split(/[\s,]+/).filter(Boolean).map(Number) })
            }} />
        </label>
      </div>
      <div className="room-picker" data-testid="room-picker">
        <button type="button" data-testid="pick-whole" className={`room-chip ${value.whole_resort ? 'on' : ''}`}
          onClick={() => set({ whole_resort: !value.whole_resort, room_ids: [] })}>
          <strong data-testid="whole-label">Whole {(brand?.property_type ?? 'Resort').toLowerCase()}</strong>
          <small>all {rooms.length} rooms · up to {brand?.whole_property_capacity ?? rooms.reduce((a, r) => a + r.max_guests, 0)} guests</small>
        </button>
        {rooms.map((r) => (
          <button type="button" key={r.id} data-testid={`pick-room-${r.code}`}
            className={`room-chip ${value.room_ids.includes(r.id) ? 'on' : ''}`} onClick={() => toggle(r.id)}>
            <strong>{r.name}</strong>
            {r.room_type && <small data-testid={`room-type-label-${r.code}`}>{r.room_type}{r.size_sqft ? ` · ${r.size_sqft} sq ft` : ''}</small>}
            <small>up to {r.max_guests} guests · {r.standard_guest_count ?? r.max_guests} included</small>
          </button>
        ))}
      </div>
    </div>
  )
}

export function QuoteView({ q }: { q: Quote }) {
  return (
    <div data-testid="quote">
      <div className="quote-head">
        <div>
          <strong>{q.whole_resort ? 'Whole resort' : q.rooms.map((r) => r.name).join(' + ')}</strong> · {fmtDate(q.check_in)} → {fmtDate(q.check_out)} ·{' '}
          {q.nights} night{q.nights > 1 ? 's' : ''} · {q.guests.adults} adult{q.guests.adults !== 1 ? 's' : ''}
          {q.guests.children ? `, ${q.guests.children} child${q.guests.children > 1 ? 'ren' : ''}` : ''}
        </div>
        {q.available === false && <span className="badge bad" data-testid="quote-unavailable">Not available for these dates</span>}
        {q.available === true && <span className="badge ok" data-testid="quote-available">Available</span>}
      </div>
      <table className="quote-table" data-testid="quote-lines">
        <thead><tr><th>Night</th><th>Item</th><th className="num">Qty</th><th className="num">Rate</th><th className="num">Amount</th><th className="num">Tax</th></tr></thead>
        <tbody>
          {q.lines.map((l, i) => (
            <tr key={i}>
              <td>{fmtDate(l.service_date)}</td><td>{l.description}</td>
              <td className="num">{l.quantity}</td><td className="num">{inr(l.unit_amount)}{Number(l.discount_amount) > 0 ? <small> −{inr(l.discount_amount)}</small> : null}</td>
              <td className="num">{inr(l.line_total)}</td><td className="num">{inr(l.tax_amount)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          {q.discount && (
            <tr data-testid="q-discount"><td colSpan={4}>Discount: {q.discount.name}{q.discount.code ? ` (${q.discount.code})` : ''}, {Number(q.discount.percent_of_stay)}% of the stay; already taken off the room amounts above
              {q.discount.mobile_bound && !q.discount.mobile_checked && <small data-testid="q-discount-mobile"><br />This code is for one mobile number; it is checked against the guest's verified number when the dates are held.</small>}
              {q.discount.expires_on && <small data-testid="q-discount-expiry"><br />Code valid until {fmtDate(q.discount.expires_on)}.</small>}</td><td className="num">−{inr(q.discount.amount)}</td><td /></tr>
          )}
          <tr><td colSpan={4}>Subtotal</td><td className="num" data-testid="q-subtotal">{inr(q.subtotal)}</td><td /></tr>
          {q.tax_summary.map((t) => (
            <tr key={`${t.tax_name}${t.rate}`}><td colSpan={4}>{t.tax_name} @ {Number(t.rate)}% (added to price)</td><td className="num">{inr(t.amount)}</td><td /></tr>
          ))}
          <tr><td colSpan={4}>Rounding to nearest ₹10</td><td className="num" data-testid="q-rounding">{inr(q.rounding_adjustment)}</td><td /></tr>
          <tr className="total"><td colSpan={4}>Total payable</td><td className="num" data-testid="q-total">{inr(q.total)}</td><td /></tr>
        </tfoot>
      </table>
      <div className="cards" style={{ marginTop: 14 }}>
        <div className="card"><div className="k">Pay now (advance)</div><div className="v" data-testid="q-advance">{inr(q.payment_options.ADVANCE.pay_now)}</div></div>
        <div className="card"><div className="k">Non-refundable</div><div className="v">{inr(q.non_refundable_amount)}</div></div>
        <div className="card"><div className="k">Balance</div><div className="v">{inr(q.payment_options.ADVANCE.balance)}</div></div>
        <div className="card"><div className="k">Or pay in full</div><div className="v">{inr(q.payment_options.FULL.pay_now)}</div></div>
      </div>
      <p className="subtitle">
        Standard occupancy {q.occupancy.standard_guest_count}; extra adults {q.occupancy.extra_adults}, extra children {q.occupancy.extra_children}
        {q.guests.free_children ? ` (${q.guests.free_children} young child${q.guests.free_children > 1 ? 'ren' : ''} free)` : ''}.{' '}
        {q.balance_note ? `${q.balance_note}.` : ''} Price valid until {new Date(q.valid_until).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', timeStyle: 'short' })}.
      </p>
    </div>
  )
}

export function Countdown({ until }: { until: string }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const s = Math.max(0, Math.floor((new Date(until).getTime() - now) / 1000))
  return <span data-testid="countdown">{Math.floor(s / 60)}:{String(s % 60).padStart(2, '0')}</span>
}
