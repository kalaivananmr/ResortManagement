// Staff availability (A5.2, A5.7), CR-5 (1 Dec 2026): one page, a monthly calendar with the week from Monday to
// Sunday. Each day shows every room (free, held, booked or blocked) and whether the whole property is free.
// Clicking a day opens the booking page for that date; clicking a free room also picks that room.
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
/** The Monday on or before the 1st; the calendar always shows 6 weeks (42 days). */
const gridStart = (first: string) => {
  const d = new Date(first + 'T00:00:00')
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return iso(d)
}
const STATUS_TEXT = { FREE: 'Free', HELD: 'Held', BOOKED: 'Booked', BLOCKED: 'Blocked' }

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
  const title = new Date(month + 'T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })

  const book = (date: string, roomId?: number) => {
    if (!canBook || date < today) return
    navigate(`/new-booking?check_in=${date}${roomId ? `&room=${roomId}` : ''}`)
  }

  return (
    <Page title="Availability" subtitle={`Each room can be let separately; the whole ${whole} is free only when every room is free. Holds expire automatically.${canBook ? ' Click a date to book it, or a free room to book that room.' : ''}`}>
      <div className="row cal-toolbar">
        <button className="secondary" data-testid="cal-prev" onClick={() => setMonth(addMonths(month, -1))} aria-label="Previous month">‹ Prev</button>
        <h2 className="cal-title" data-testid="cal-title">{title}</h2>
        <button className="secondary" data-testid="cal-next" onClick={() => setMonth(addMonths(month, 1))} aria-label="Next month">Next ›</button>
        <button className="secondary" data-testid="cal-today" onClick={() => { setMonth(firstOfMonth(today)); setJump(today) }}>This month</button>
        <label className="field"><span className="lbl">Go to date</span>
          <input type="date" data-testid="avail-start" value={jump}
            onChange={(e) => { setJump(e.target.value); if (e.target.value) setMonth(firstOfMonth(e.target.value)) }} /></label>
        <div className="legend">
          <span className="cell FREE">Free</span><span className="cell HELD">Held</span>
          <span className="cell BOOKED">Booked</span><span className="cell BLOCKED">Blocked</span>
        </div>
      </div>
      {error && <ErrorPanel error={error} />}
      {data && (
        <div className="panel cal" data-testid="availability-grid">
          <div className="cal-grid">
            {WEEKDAYS.map((w) => <div key={w} className="cal-head" data-testid="cal-weekday">{w}</div>)}
            {data.calendar.map((d) => {
              const free = data.rooms.filter((r) => d.rooms[String(r.id)]?.status === 'FREE').length
              const past = d.date < today
              const other = d.date.slice(0, 7) !== month.slice(0, 7)
              const clickable = canBook && !past && free > 0
              return (
                <div key={d.date} data-testid={`day-${d.date}`}
                  className={`cal-day${other ? ' other' : ''}${past ? ' past' : ''}${d.date === today ? ' today' : ''}${clickable ? ' bookable' : ''}${free === 0 ? ' full' : ''}`}
                  onClick={() => clickable && book(d.date)}
                  role={clickable ? 'button' : undefined} tabIndex={clickable ? 0 : undefined}
                  onKeyDown={(e) => { if (clickable && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); book(d.date) } }}
                  aria-label={`${d.date}: ${free} of ${data.rooms.length} rooms free`}>
                  <div className="cal-date">
                    <span className="cal-num">{Number(d.date.slice(8))}</span>
                    <span className={`cal-free ${free === 0 ? 'none' : ''}`} data-testid={`free-${d.date}`}>{free}/{data.rooms.length} free</span>
                  </div>
                  {data.rooms.map((r) => {
                    const c = d.rooms[String(r.id)]
                    const label = c.status === 'FREE' ? '' : c.status === 'BLOCKED' ? 'Block' : c.reference?.slice(3)
                    return (
                      <div key={r.id} className="cal-room" title={`${r.name}: ${STATUS_TEXT[c.status]}${c.reference ? ` (${c.reference})` : ''}${c.reason ? ` – ${c.reason}` : ''}`}>
                        <span className="cal-code">{r.code}</span>
                        <span className={`cell ${c.status}`} data-testid={`cell-${r.code}-${d.date}`}
                          onClick={(e) => {
                            e.stopPropagation()
                            if (c.status === 'FREE') book(d.date, r.id)
                            else if (c.reference) navigate(`/bookings/${c.reference}`)
                          }}>{label}</span>
                      </div>
                    )
                  })}
                  {d.whole_resort_free && <div className="cal-whole" data-testid={`whole-${d.date}`}>Whole {whole} free</div>}
                </div>
              )
            })}
          </div>
        </div>
      )}
    </Page>
  )
}
