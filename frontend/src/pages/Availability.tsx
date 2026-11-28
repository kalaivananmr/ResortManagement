// Staff availability calendar per room (A5.2, A5.7): free, held, booked or blocked.
import { useState } from 'react'
import { todayIST } from '../booking'
import { ErrorPanel, Page, useApi } from '../ui'

type Cell = { status: 'FREE' | 'HELD' | 'BOOKED' | 'BLOCKED'; reference?: string | null; reason?: string | null }
type Cal = {
  rooms: { id: number; code: string; name: string; max_guests: number }[]
  calendar: { date: string; rooms: Record<string, Cell>; whole_resort_free: boolean }[]
}

export default function Availability() {
  const [start, setStart] = useState(todayIST())
  const { data, error } = useApi<Cal>(`/api/staff/availability?start=${start}&days=21`, [start])
  return (
    <Page title="Availability" subtitle="Each room can be let separately; the whole resort is free only when every room is free. Holds expire automatically.">
      <div className="row" style={{ marginBottom: 14 }}>
        <label className="field"><span className="lbl">From</span>
          <input type="date" data-testid="avail-start" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <div className="legend">
          <span className="cell FREE">Free</span><span className="cell HELD">Held</span>
          <span className="cell BOOKED">Booked</span><span className="cell BLOCKED">Blocked</span>
        </div>
      </div>
      {error && <ErrorPanel error={error} />}
      {data && (
        <div className="panel" style={{ overflowX: 'auto' }}>
          <table className="avail" data-testid="availability-grid">
            <thead>
              <tr><th>Room</th>{data.calendar.map((d) => {
                const dt = new Date(d.date + 'T00:00:00')
                return <th key={d.date}>{dt.toLocaleDateString('en-IN', { weekday: 'short' })}<br />{dt.getDate()}/{dt.getMonth() + 1}</th>
              })}</tr>
            </thead>
            <tbody>
              {data.rooms.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.name}</strong><br /><small>{r.max_guests} guests</small></td>
                  {data.calendar.map((d) => {
                    const c = d.rooms[String(r.id)]
                    return (
                      <td key={d.date} className={`cell ${c.status}`} data-testid={`cell-${r.code}-${d.date}`}
                        title={c.reference ?? c.reason ?? c.status}>
                        {c.status === 'FREE' ? '' : c.status === 'BLOCKED' ? 'Block' : c.reference?.slice(3)}
                      </td>
                    )
                  })}
                </tr>
              ))}
              <tr>
                <td><strong>Whole resort</strong></td>
                {data.calendar.map((d) => (
                  <td key={d.date} className={`cell ${d.whole_resort_free ? 'FREE' : 'PARTIAL'}`}>{d.whole_resort_free ? '✓' : ''}</td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </Page>
  )
}
