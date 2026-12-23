import { Link } from 'react-router-dom'
import { ErrorPanel, Page, fmtTime, inr, useApi, useBranding, useMe } from '../ui'

type Overview = {
  resort: { name: string; code: string; timezone: string }
  today: string
  configuration: {
    id: number
    effective_from: string
    effective_to: string | null
    max_total_guests: number
    child_max_age: number
    check_in_time: string
    check_out_time: string
    advance_amount: number
    hold_duration_minutes: number
  }
  rooms: { id: number; name: string; max_guests: number; standard_guest_count: number | null; tonight: string }[]
  house_rules: { version_label: string; publishable: boolean; missing: string[] }
  settings_pending_decision: string[]
}

const RANK: Record<string, number> = { BOOKED: 3, HELD: 2, BLOCKED: 1, FREE: 0 }

export default function Dashboard() {
  const brand = useBranding()
  const me = useMe()
  const { data, error } = useApi<Overview>(me.is_employee ? '/api/staff/overview' : null)

  if (!me.is_employee)
    return (
      <Page title={`Welcome, ${me.display_name}`} subtitle="Guest account">
        <div className="banner info" data-testid="guest-welcome">
          Guests can make their first booking on the website or app. Every other change is handled by resort staff.
        </div>
        <div className="panel">
          <p>
            Read the <Link to="/house-rules">house rules</Link> or check how your group is counted on the{' '}
            <Link to="/occupancy">occupancy page</Link>.
          </p>
        </div>
      </Page>
    )
  if (error) return <ErrorPanel error={error} />
  if (!data) return null
  const c = data.configuration
  return (
    <Page title="Dashboard" subtitle={`${data.resort.name} · ${data.resort.timezone} · ${data.today}`}>
      <div className="cards" data-testid="overview-cards">
        <div className="card"><div className="k">Maximum guests</div><div className="v" data-testid="card-max-guests">{c.max_total_guests}</div></div>
        <div className="card"><div className="k">Child age limit</div><div className="v">≤ {c.child_max_age} yrs</div></div>
        <div className="card"><div className="k">Check-in / check-out</div><div className="v">{fmtTime(c.check_in_time)} / {fmtTime(c.check_out_time)}</div></div>
        <div className="card"><div className="k">Advance (non-refundable)</div><div className="v">{inr(c.advance_amount)}</div></div>
        <div className="card"><div className="k">Hold duration</div><div className="v">{c.hold_duration_minutes} min</div></div>
        <div className="card">
          <div className="k">House rules {data.house_rules.version_label}</div>
          <div className="v">
            {data.house_rules.publishable ? <span className="badge ok">Publishable</span> : <span className="badge bad">Missing values</span>}
          </div>
        </div>
      </div>
      <div className="panel">
        <h2>Whole villa tonight</h2>
        <div className="cards" data-testid="rooms-tonight">
          {(() => {   // 9 Dec 2026: the villa is let only as a whole, so one status for the whole villa
            const tonight = data.rooms.map((r) => r.tonight).sort((a, b) => (RANK[b] ?? 0) - (RANK[a] ?? 0))[0] ?? 'FREE'
            const cap = brand?.whole_property_capacity ?? data.rooms.reduce((a, r) => a + r.max_guests, 0)
            return (
              <div className="card">
                <div className="k">Whole {(brand?.property_type ?? 'villa').toLowerCase()} · up to {cap} guests</div>
                <div className="v"><span className={'cell ' + tonight} style={{ padding: '2px 10px', borderRadius: 6 }}>{tonight}</span></div>
              </div>
            )
          })()}
        </div>
      </div>
      <div className="panel">
        <h2>Settings waiting for a business decision</h2>
        <p className="subtitle">These features stay switched off until the administrator sets a value (spec B13, C1).</p>
        <ul data-testid="pending-decisions">
          {data.settings_pending_decision.map((s) => <li key={s}>{s}</li>)}
        </ul>
      </div>
      <div className="panel">
        <h2>Configuration in effect</h2>
        <p>
          Version #{c.id}, effective from {c.effective_from} {c.effective_to ? `to ${c.effective_to}` : '(open-ended)'}.
        </p>
      </div>
    </Page>
  )
}
