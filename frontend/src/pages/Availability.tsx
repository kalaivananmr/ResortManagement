// Staff availability (A5.2, A5.7), CR-5 (1 Dec 2026): one page, a monthly calendar with the week from Monday to
// Sunday. 9 Dec 2026: the villa is let only as a whole, so each day shows one status for the whole villa (free,
// held, booked or blocked). Clicking a free day opens the booking page for that date; a booked day opens the booking.
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { todayIST } from '../booking'
import { ErrorPanel, Page, hasMenu, useApi, useBranding, useMe } from '../ui'

type Cell = { status: 'FREE' | 'HELD' | 'BOOKED' | 'BLOCKED'; reference?: string | null; reason?: string | null }
type Cal = {
  rooms: { id: number; code: string; name: string; max_guests: number }[]
  calendar: { date: string; rooms: Record<string, Cell>; whole_resort_free: boolean }[]
}

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const iso = (d: Date) => d.toLocaleDateString('en-CA')
const firstOfMonth = (s: string) => s.slice(0, 8) + '01'
const addMonths = (first: string, n: number) => {
  const d = new Date(first + 'T00:00:00')
  d.setMonth(d.getMonth() + n)
  return iso(d)
}
const daysInMonth = (first: string) => new Date(Number(first.slice(0, 4)), Number(first.slice(5, 7)), 0).getDate()
const dayDiff = (a: string, b: string) => Math.round((new Date(b + 'T00:00:00').getTime() - new Date(a + 'T00:00:00').getTime()) / 86400000)
/** The Monday on or before the 1st. 42 days are loaded; only the weeks of the month are shown. */
const gridStart = (first: string) => {
  const d = new Date(first + 'T00:00:00')
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return iso(d)
}
// 9 Dec 2026: the whole day is coloured - available green, booked light blue, in progress (held, payment awaited) grey.
const STATUS_TEXT = { FREE: 'Available', HELD: 'In progress', BOOKED: 'Booked', BLOCKED: 'Blocked' }
const RANK = { BOOKED: 3, HELD: 2, BLOCKED: 1, FREE: 0 }
/** The whole villa's status for a day: free only when nothing is held, booked or blocked on it. */
const villaCell = (d: Cal['calendar'][number]): Cell => {
  if (d.whole_resort_free) return { status: 'FREE' }
  return Object.values(d.rooms).filter((c) => c.status !== 'FREE')
    .sort((a, b) => RANK[b.status] - RANK[a.status])[0] ?? { status: 'FREE' }
}

export default function Availability() {
  const me = useMe()
  const brand = useBranding()
  const navigate = useNavigate()
  const today = todayIST()
  // The month shown is kept in the address (?month=YYYY-MM), so Back from the booking page returns to it.
  const [params, setParams] = useSearchParams()
  const m = params.get('month')
  const month = m && /^\d{4}-\d{2}$/.test(m) ? `${m}-01` : firstOfMonth(today)
  const setMonth = (first: string) => setParams({ month: first.slice(0, 7) }, { replace: true })
  const [jump, setJump] = useState(month === firstOfMonth(today) ? today : month)
  const start = gridStart(month)
  const { data, error } = useApi<Cal>(`/api/staff/availability?start=${start}&days=42`, [start])
  const canBook = hasMenu(me, 'new_booking')
  const whole = (brand?.property_type ?? 'Resort').toLowerCase()
  // 9 Dec 2026: as many rows (weeks) as the month needs: 4, 5 or 6.
  const weeks = Math.ceil((dayDiff(start, month) + daysInMonth(month)) / 7)
  const title = new Date(month + 'T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })

  const book = (date: string) => {
    if (!canBook || date < today) return
    navigate(`/new-booking?check_in=${date}`)
  }

  return (
    <Page title="Availability" subtitle={`The whole ${whole} is booked as one. Holds expire automatically.${canBook ? ' Click a free date to book it, or a booked date to open its booking.' : ''}`}>
      <div className="row cal-toolbar">
        <button className="secondary" data-testid="cal-prev" onClick={() => setMonth(addMonths(month, -1))} aria-label="Previous month">‹ Prev</button>
        <h2 className="cal-title" data-testid="cal-title">{title}</h2>
        <button className="secondary" data-testid="cal-next" onClick={() => setMonth(addMonths(month, 1))} aria-label="Next month">Next ›</button>
        <button className="secondary" data-testid="cal-today" onClick={() => { setMonth(firstOfMonth(today)); setJump(today) }}>This month</button>
        <label className="field"><span className="lbl">Go to date</span>
          <input type="date" data-testid="avail-start" value={jump}
            onChange={(e) => { setJump(e.target.value); if (e.target.value) setMonth(firstOfMonth(e.target.value)) }} /></label>
        <div className="legend">
          <span className="day-key st-FREE" data-testid="key-free">Available</span><span className="day-key st-BOOKED" data-testid="key-booked">Booked</span>
          <span className="day-key st-HELD" data-testid="key-held">In progress</span><span className="day-key st-BLOCKED" data-testid="key-blocked">Blocked</span>
        </div>
      </div>
      {error && <ErrorPanel error={error} />}
      {data && (
        <div className="panel cal" data-testid="availability-grid">
          <div className="cal-grid">
            {WEEKDAYS.map((w) => <div key={w} className="cal-head" data-testid="cal-weekday">{w}</div>)}
            {data.calendar.slice(0, weeks * 7).map((d) => {
              const other = d.date.slice(0, 7) !== month.slice(0, 7)
              // 9 Dec 2026: only the month's own dates are shown; the days before the 1st and after the last day
              // of the month are left empty.
              if (other) return <div key={d.date} className="cal-day blank" aria-hidden="true" />
              const c = villaCell(d)
              const free = c.status === 'FREE'
              const past = d.date < today
              const clickable = canBook && !past && free
              // 9 Dec 2026: no status words in the day; the colour shows the status. Only a booking's reference or
              // a block (with its reason) is written in the day.
              const label = c.status === 'BLOCKED' ? `Blocked${c.reason ? `: ${c.reason}` : ''}` : c.reference ?? ''
              return (
                <div key={d.date} data-testid={`day-${d.date}`}
                  className={`cal-day st-${c.status}${past ? ' past' : ''}${d.date === today ? ' today' : ''}${clickable ? ' bookable' : ''}${free ? '' : ' full'}`}
                  onClick={() => clickable && book(d.date)}
                  role={clickable ? 'button' : undefined} tabIndex={clickable ? 0 : undefined}
                  onKeyDown={(e) => { if (clickable && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); book(d.date) } }}
                  aria-label={`${d.date}: whole ${whole} ${STATUS_TEXT[c.status].toLowerCase()}`}>
                  <div className="cal-date">
                    <span className="cal-num">{Number(d.date.slice(8))}</span>
                  </div>
                  {label && (
                    <div className="cal-room" title={`Whole ${whole}: ${STATUS_TEXT[c.status]}${c.reference ? ` (${c.reference})` : ''}${c.reason ? ` – ${c.reason}` : ''}`}>
                      <span className={`cell ${c.status}`} data-testid={`cell-villa-${d.date}`}
                        onClick={(e) => {
                          if (c.reference) { e.stopPropagation(); navigate(`/bookings/${c.reference}`) }
                        }}>{label}</span>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )}
    </Page>
  )
}
