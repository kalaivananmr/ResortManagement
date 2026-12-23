// Shared booking UI: stay form (dates, guests; always the whole villa) and the itemised price breakdown (A9.2).
import { useEffect, useRef, useState } from 'react'
import { get } from './api'
import { AvailabilityPicker } from './availability'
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
  /** CR-8: CORPORATE = corporate day outing (whole property for one day, price per person with food). */
  package?: 'CORPORATE' | null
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
  occupancy: { standard_guest_count: number; extra_adults: number; extra_children: number; extra_beds?: number } | null
  package?: 'CORPORATE' | null
  outing?: { date: string; start: string; end: string; persons: number; rate_per_person: number; min_persons: number; max_persons: number } | null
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
  advance_rule?: { type: 'FLAT' | 'PERCENT'; value: number }
  balance_note: string | null
  valid_until: string
  available?: boolean
  unavailable_room_ids?: number[]
}

export const addDays = (iso: string, n: number) => {
  const d = new Date(iso + 'T00:00:00')
  d.setDate(d.getDate() + n)
  return d.toLocaleDateString('en-CA')
}
export const todayIST = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
export const defaultStay = (): Stay => {
  const ci = addDays(todayIST(), 14)
  return { check_in: ci, check_out: addDays(ci, 1), room_ids: [], whole_resort: false, adults: 2, child_ages: [] }
}
/** "09:00:00" -> "9:00 AM" */
export const fmtTime = (t: string) => {
  const [h, m] = t.split(':').map(Number)
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`
}
export const fmtDate = (iso: string) =>
  new Date(iso + 'T00:00:00').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })
/** 23 Dec 2026: a corporate day outing is one day ("Wed, 23 Dec, 2026 (day outing)"); a stay is "from → to". */
export const stayDates = (checkIn: string, checkOut: string, pkg?: string | null, sep = ' → ') =>
  pkg === 'CORPORATE' ? `${fmtDate(checkIn)} (day outing)` : `${fmtDate(checkIn)}${sep}${fmtDate(checkOut)}`

export function useRooms() {
  const [rooms, setRooms] = useState<Room[]>([])
  useEffect(() => {
    get<Room[]>('/api/rooms').then(setRooms).catch(() => setRooms([]))
  }, [])
  return rooms
}

/** CR-8: one age box per guest, with "add" and "remove" (instead of a comma-separated list). Empty boxes are ignored. */
export function AgeList({ value, onChange, testPrefix, noun, addLabel }: {
  value: number[]; onChange: (ages: number[]) => void; testPrefix: string; noun: string; addLabel: string
}) {
  const [rows, setRows] = useState<string[]>(() => value.map(String))
  // The ages this list last reported. Only a different value from outside (an enquiry or a booking link) resets the
  // boxes; the list's own edits never do, however fast they come.
  const reported = useRef(JSON.stringify(value))
  useEffect(() => {
    const v = JSON.stringify(value)
    if (v !== reported.current) {
      reported.current = v
      setRows(value.map(String))
    }
  }, [value])
  const emit = (next: string[]) => {
    const ages = next.filter((r) => r.trim() !== '').map(Number)
    reported.current = JSON.stringify(ages)
    setRows(next)
    onChange(ages)
  }
  return (
    <div className="age-list" data-testid={`${testPrefix}-list`}>
      {rows.map((r, i) => (
        <span className="age-item" key={i}>
          <span className="age-no">{noun} {i + 1}</span>
          <input type="number" min={0} max={120} inputMode="numeric" placeholder="Age" aria-label={`${noun} ${i + 1} age`}
            data-testid={`${testPrefix}-${i}`} value={r} onChange={(e) => emit(rows.map((x, j) => (j === i ? e.target.value : x)))} />
          <button type="button" className="age-remove" data-testid={`remove-${testPrefix}-${i}`} aria-label={`Remove ${noun.toLowerCase()} ${i + 1}`}
            onClick={() => emit(rows.filter((_, j) => j !== i))}>×</button>
        </span>
      ))}
      <button type="button" className="secondary age-add" data-testid={`add-${testPrefix}`} onClick={() => setRows([...rows, ''])}>{addLabel}</button>
    </div>
  )
}

/** `staff`: staff pages always show the Whole villa / Corporate day outing choice; the corporate button is greyed out
 *  (with the reason) while the package is switched off in the configuration. */
export function StayForm({ value, onChange, rooms, staff = false }: { value: Stay; onChange: (s: Stay) => void; rooms: Room[]; staff?: boolean }) {
  const brand = useBranding()
  const set = (p: Partial<Stay>) => onChange({ ...value, ...p })
  const toggle = (id: number) =>
    set({ whole_resort: false, room_ids: value.room_ids.includes(id) ? value.room_ids.filter((x) => x !== id) : [...value.room_ids, id] })
  // CR-6: when the configuration does not let rooms separately, the stay is always the whole property.
  const wholeOnly = brand ? !brand.rooms_bookable_separately : false
  useEffect(() => {
    if (wholeOnly && (!value.whole_resort || value.room_ids.length)) set({ whole_resort: true, room_ids: [] })
  }, [wholeOnly, value.whole_resort, value.room_ids.length]) // eslint-disable-line react-hooks/exhaustive-deps
  const property = (brand?.property_type ?? 'Resort').toLowerCase()
  const corp = brand?.corporate ?? null
  const isCorp = value.package === 'CORPORATE'
  useEffect(() => {   // the administrator switched the package off: back to an ordinary stay
    if (brand && !corp && isCorp) set({ package: null })
  }, [brand, corp, isCorp]) // eslint-disable-line react-hooks/exhaustive-deps
  const kind = !corp ? (staff && brand ? (
    <div className="row" style={{ marginBottom: 10 }} role="radiogroup" aria-label="Booking type" data-testid="booking-kind">
      <button type="button" className="room-chip on" data-testid="kind-stay" aria-pressed>
        <strong>Whole {property} stay</strong><small>nights at the {property}</small>
      </button>
      <button type="button" className="room-chip" data-testid="kind-corporate" disabled aria-disabled
        title="Switch on &quot;Offer the corporate package&quot; in Resort configuration">
        <strong>Corporate day outing</strong><small>Switched off: Resort configuration &gt; Offer the corporate package</small>
      </button>
    </div>
  ) : null) : (
    <div className="row" style={{ marginBottom: 10 }} role="radiogroup" aria-label="Booking type" data-testid="booking-kind">
      <button type="button" className={`room-chip ${!isCorp ? 'on' : ''}`} data-testid="kind-stay" aria-pressed={!isCorp}
        onClick={() => set({ package: null, check_out: value.check_out <= value.check_in ? addDays(value.check_in, 1) : value.check_out })}>
        <strong>{staff ? `Whole ${property} stay` : 'Stay'}</strong><small>nights at the {property}</small>
      </button>
      <button type="button" className={`room-chip ${isCorp ? 'on' : ''}`} data-testid="kind-corporate" aria-pressed={isCorp}
        onClick={() => set({ package: 'CORPORATE', check_out: addDays(value.check_in, 1), whole_resort: true, room_ids: [], child_ages: [],
          adults: Math.min(Math.max(value.adults, corp.min_persons), corp.max_persons) })}>
        <strong>Corporate day outing</strong>
        <small>{inr(corp.rate_per_person)} per person, food included · {fmtTime(corp.start)}–{fmtTime(corp.end)}</small>
      </button>
    </div>
  )
  if (isCorp && corp) {
    return (
      <div className="stay-form" data-testid="corporate-form">
        {kind}
        <div className="row">
          <label className="field">
            <span className="lbl">From date</span>
            <input type="date" data-testid="outing-date" value={value.check_in}
              onChange={(e) => set({ check_in: e.target.value, check_out: addDays(e.target.value, 1) })} />
          </label>
          <label className="field">
            <span className="lbl">To date</span>
            {/* 9 Dec 2026: a day outing ends the same day; the To date follows the From date */}
            <input type="date" data-testid="outing-to" value={value.check_in} readOnly disabled title="A corporate day outing ends the same day" />
          </label>
          <label className="field">
            <span className="lbl">Number of persons</span>
            <input type="number" min={corp.min_persons} max={corp.max_persons} data-testid="persons" value={value.adults} style={{ width: 110 }}
              onChange={(e) => set({ adults: Number(e.target.value) })} />
          </label>
        </div>
        <AvailabilityPicker single checkIn={value.check_in} checkOut={addDays(value.check_in, 1)} testId="pick"
          onPick={(ci) => set({ check_in: ci, check_out: addDays(ci, 1) })} />
        <p className="subtitle" data-testid="corporate-info">
          The whole {property} for your group from {fmtTime(corp.start)} to {fmtTime(corp.end)} (no overnight stay) ·
          {' '}{corp.min_persons}–{corp.max_persons} persons · {inr(corp.rate_per_person)} per person including food, plus taxes ·
          {' '}{corp.alcohol_policy === 'OUTSIDE_ALLOWED' ? 'outside alcohol allowed' : 'no alcohol'}.
        </p>
      </div>
    )
  }
  return (
    <div className="stay-form">
      {kind}
      <div className="row">
        <label className="field">
          <span className="lbl">Check-in</span>
          <input type="date" data-testid="check-in" value={value.check_in}
            onChange={(e) => set({ check_in: e.target.value, check_out: e.target.value ? addDays(e.target.value, 1) : value.check_out })} />
        </label>
        <label className="field">
          <span className="lbl">Check-out</span>
          <input type="date" data-testid="check-out" value={value.check_out} min={value.check_in ? addDays(value.check_in, 1) : undefined} onChange={(e) => set({ check_out: e.target.value })} />
        </label>
        <label className="field">
          <span className="lbl">Adults</span>
          <input type="number" min={1} data-testid="adults" value={value.adults} style={{ width: 90 }}
            onChange={(e) => set({ adults: Number(e.target.value) })} />
        </label>
        <div className="field" style={{ flex: 1 }}>
          <span className="lbl">Children's ages</span>
          <AgeList value={value.child_ages} onChange={(child_ages) => set({ child_ages })}
            testPrefix="child-age" noun="Child" addLabel="+ Add child" />
        </div>
      </div>
      <AvailabilityPicker checkIn={value.check_in} checkOut={value.check_out} allowPartly={!value.whole_resort} testId="pick"
        onPick={(check_in, check_out) => set({ check_in, check_out })} />
      <div className="room-picker" data-testid="room-picker">
        <button type="button" data-testid="pick-whole" className={`room-chip ${value.whole_resort ? 'on' : ''}`}
          onClick={() => { if (!wholeOnly) set({ whole_resort: !value.whole_resort, room_ids: [] }) }} aria-pressed={value.whole_resort}>
          <strong data-testid="whole-label">Whole {property}</strong>
          <small>up to {brand?.whole_property_capacity ?? rooms.reduce((a, r) => a + r.max_guests, 0)} guests</small>
          {wholeOnly && <small data-testid="whole-only-note">Booked as the whole {property}.</small>}
        </button>
        {!wholeOnly && rooms.map((r) => (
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
  const brand = useBranding()
  const percent = q.advance_rule?.type === 'PERCENT' ? Number(q.advance_rule.value) : null
  const o = q.package === 'CORPORATE' ? q.outing : null
  return (
    <div data-testid="quote">
      <div className="quote-head">
        {o ? (
          <div data-testid="quote-outing">
            <strong>Corporate day outing</strong> · {fmtDate(o.date)} · {fmtTime(o.start)}–{fmtTime(o.end)} · {o.persons} persons · whole {(brand?.property_type ?? 'resort').toLowerCase()}
          </div>
        ) : <div>
          <strong>{q.whole_resort ? `Whole ${(brand?.property_type ?? 'resort').toLowerCase()}` : q.rooms.map((r) => r.name).join(' + ')}</strong> · {fmtDate(q.check_in)} → {fmtDate(q.check_out)} ·{' '}
          {q.nights} night{q.nights > 1 ? 's' : ''} · {q.guests.adults} adult{q.guests.adults !== 1 ? 's' : ''}
          {q.guests.children ? `, ${q.guests.children} child${q.guests.children > 1 ? 'ren' : ''}` : ''}
        </div>}
        {q.available === false && <span className="badge bad" data-testid="quote-unavailable">Not available for these dates</span>}
        {q.available === true && <span className="badge ok" data-testid="quote-available">Available</span>}
      </div>
      <table className="quote-table" data-testid="quote-lines">
        <thead><tr><th>Date</th><th>Item</th><th className="num">Qty</th><th className="num">Rate</th><th className="num">Amount</th><th className="num">Tax</th></tr></thead>
        <tbody>
          {q.lines.map((l, i) => (
            <tr key={i}>
              <td>{fmtDate(l.service_date)}</td><td>{l.description}</td>
              {/* 23 Dec 2026: the original amount; the discount is its own row below, then the subtotal */}
              <td className="num">{l.quantity}</td><td className="num">{inr(l.unit_amount)}</td>
              <td className="num">{inr(Number(l.line_total) + Number(l.discount_amount ?? 0))}</td><td className="num">{inr(l.tax_amount)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          {q.discount && (
            <tr data-testid="q-discount"><td colSpan={4}>Discount: {q.discount.name}{q.discount.code ? ` (${q.discount.code})` : ''}, {Number(q.discount.percent_of_stay)}% of the stay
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
        <div className="card"><div className="k" data-testid="q-advance-label">Pay now (advance{percent !== null ? ` ${percent}%` : ''})</div><div className="v" data-testid="q-advance">{inr(q.payment_options.ADVANCE.pay_now)}</div></div>
        <div className="card"><div className="k">Non-refundable</div><div className="v">{inr(q.non_refundable_amount)}</div></div>
        <div className="card"><div className="k">Balance</div><div className="v">{inr(q.payment_options.ADVANCE.balance)}</div></div>
        <div className="card"><div className="k">Or pay in full</div><div className="v">{inr(q.payment_options.FULL.pay_now)}</div></div>
      </div>
      <p className="subtitle">
        {q.occupancy && <>Standard occupancy {q.occupancy.standard_guest_count}; extra beds {q.occupancy.extra_beds ?? q.occupancy.extra_adults + q.occupancy.extra_children} (adults {q.occupancy.extra_adults}, children {q.occupancy.extra_children})
        {q.guests.free_children ? ` (${q.guests.free_children} child${q.guests.free_children > 1 ? 'ren' : ''} free by age)` : ''}.{' '}</>}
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
