// 13 Dec 2026: the booking calendar. Wherever dates are picked for a booking (new phone booking, walk-in, the
// guest's booking page, the WhatsApp booking form in the simulator), the month shows each day in the colours of
// the Availability page: available green, booked light blue, in progress (held, payment awaited) grey, blocked
// hatched. Click the check-in day, then the check-out day; nights that are taken cannot be picked.
import { useState } from 'react'
import { addDays, todayIST } from './booking'
import { useApi } from './ui'

export type DayStatus = 'FREE' | 'PARTLY' | 'HELD' | 'BOOKED' | 'BLOCKED'
type PublicCal = { calendar: { date: string; day_status: DayStatus }[] }

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const STATUS_TEXT: Record<DayStatus, string> = {
  FREE: 'Available', PARTLY: 'Some rooms free', BOOKED: 'Booked', HELD: 'In progress', BLOCKED: 'Blocked',
}
const iso = (d: Date) => d.toLocaleDateString('en-CA')
const firstOfMonth = (s: string) => s.slice(0, 8) + '01'
const addMonths = (first: string, n: number) => {
  const d = new Date(first + 'T00:00:00')
  d.setMonth(d.getMonth() + n)
  return iso(d)
}
/** The Monday on or before the 1st; six weeks are loaded. */
const gridStart = (first: string) => {
  const d = new Date(first + 'T00:00:00')
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return iso(d)
}

export function AvailabilityPicker({ checkIn, checkOut, onPick, single = false, allowPartly = false, min, max, testId = 'pick' }: {
  checkIn: string; checkOut: string
  onPick: (checkIn: string, checkOut: string) => void
  /** a corporate day outing: one day */
  single?: boolean
  /** rooms booked separately: a day with some rooms free can be picked */
  allowPartly?: boolean
  min?: string; max?: string; testId?: string
}) {
  const today = todayIST()
  const first = min && min > today ? min : today
  const [month, setMonth] = useState(firstOfMonth(checkIn && checkIn >= first ? checkIn : first))
  const [pickingOut, setPickingOut] = useState(false)
  const [note, setNote] = useState('')
  const start = gridStart(month)
  const { data } = useApi<PublicCal>(`/api/availability?start=${start}&days=42`, [start])
  const status = new Map((data?.calendar ?? []).map((d) => [d.date, d.day_status]))
  const free = (s: DayStatus | undefined) => s === 'FREE' || (allowPartly && s === 'PARTLY')
  const open = (d: string) => d >= first && (!max || d <= max)

  const pick = (d: string) => {
    setNote('')
    if (!single && pickingOut && checkIn && d > checkIn) {
      // every night from check-in to the night before check-out must be free (check-out day may be taken)
      for (let n = checkIn; n < d; n = addDays(n, 1)) {
        if (status.has(n) && !free(status.get(n))) {
          setNote(`${new Date(n + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })} is not available: pick an earlier check-out, or other dates.`)
          return
        }
      }
      onPick(checkIn, d)
      setPickingOut(false)
      return
    }
    if (!free(status.get(d))) return
    onPick(d, addDays(d, 1))
    setPickingOut(!single)
  }

  const days = Array.from({ length: 42 }, (_, i) => addDays(start, i))
  const title = new Date(month + 'T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
  const shown = new Set(days.filter((d) => d.slice(0, 7) === month.slice(0, 7)).map((d) => status.get(d)))
  return (
    <div className="pick-cal" data-testid={testId}>
      <div className="pick-head">
        <button type="button" className="secondary" data-testid={`${testId}-prev`} aria-label="Previous month"
          disabled={month <= firstOfMonth(first)} onClick={() => setMonth(addMonths(month, -1))}>‹</button>
        <strong data-testid={`${testId}-title`}>{title}</strong>
        <button type="button" className="secondary" data-testid={`${testId}-next`} aria-label="Next month"
          disabled={!!max && addMonths(month, 1) > max} onClick={() => setMonth(addMonths(month, 1))}>›</button>
      </div>
      <div className="pick-grid">
        {WEEKDAYS.map((w) => <div key={w} className="pick-wd">{w}</div>)}
        {days.map((d) => {
          if (d.slice(0, 7) !== month.slice(0, 7)) return <div key={d} className="pick-day blank" aria-hidden="true" />
          const s = status.get(d)
          const usable = open(d) && s !== undefined
          const canIn = usable && free(s)
          const canOut = !single && pickingOut && !!checkIn && d > checkIn && open(d)
          const inStay = !!checkIn && !!checkOut && d >= checkIn && d < checkOut
          const isOut = !single && d === checkOut
          const clickable = canIn || canOut
          return (
            <button type="button" key={d} data-testid={`${testId}-day-${d}`} data-status={usable ? s : 'PAST'}
              className={`pick-day ${usable ? `st-${s}` : 'past'}${inStay ? ' sel' : ''}${isOut ? ' sel-out' : ''}${d === today ? ' today' : ''}`}
              disabled={!clickable} onClick={() => pick(d)}
              title={usable ? `${STATUS_TEXT[s!]}${inStay ? ' · your stay' : isOut ? ' · check-out' : ''}` : 'Not bookable'}
              aria-label={`${d}: ${usable ? STATUS_TEXT[s!] : 'not bookable'}`}>
              {Number(d.slice(8))}
            </button>
          )
        })}
      </div>
      <div className="pick-foot">
        <small data-testid={`${testId}-hint`}>
          {single ? 'Click a green day.' : pickingOut ? 'Now click the check-out day.' : 'Click the check-in day, then the check-out day.'}
        </small>
        <div className="legend">
          <span className="day-key st-FREE">Available</span>
          {shown.has('PARTLY') && <span className="day-key st-PARTLY">Some rooms free</span>}
          <span className="day-key st-BOOKED">Booked</span><span className="day-key st-HELD">In progress</span>
          <span className="day-key st-BLOCKED">Blocked</span><span className="day-key sel">{single ? 'Your date' : 'Your stay'}</span>
        </div>
      </div>
      {note && <div className="banner bad" data-testid={`${testId}-note`}>{note}</div>}
    </div>
  )
}
