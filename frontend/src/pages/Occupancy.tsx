import { useState } from 'react'
import { ApiError, send } from '../api'
import { Page } from '../ui'

type Result = {
  child_max_age: number
  limits: { max_total_guests: number; max_adults: number | null; max_children: number | null; min_total_guests: number | null }
  guests: { age: number; guest_type: 'ADULT' | 'CHILD' }[]
  adult_count: number
  child_count: number
  guest_count: number
  valid: boolean
  violations: string[]
}

export default function Occupancy() {
  const [ages, setAges] = useState('35, 33, 13, 12, 6')
  const [stayDate, setStayDate] = useState('')
  const [res, setRes] = useState<Result | null>(null)
  const [err, setErr] = useState('')

  const check = async () => {
    setErr('')
    try {
      const guest_ages = ages.split(/[\s,]+/).filter(Boolean).map(Number)
      setRes(await send<Result>('POST', '/api/occupancy/check', { guest_ages, stay_date: stayDate || null }))
    } catch (e) {
      setRes(null)
      setErr((e as ApiError).message)
    }
  }

  return (
    <Page title="Occupancy & guest ages" subtitle="Classifies each guest as adult or child and checks the configured occupancy limits (A4). No limit is hard-coded.">
      <div className="panel">
        <div className="row">
          <label className="field" style={{ flex: 1 }}>
            <span className="lbl">Guest ages (comma-separated)</span>
            <input data-testid="ages" value={ages} onChange={(e) => setAges(e.target.value)} />
          </label>
          <label className="field">
            <span className="lbl">Stay date (optional)</span>
            <input type="date" data-testid="stay-date" value={stayDate} onChange={(e) => setStayDate(e.target.value)} />
          </label>
          <button data-testid="check-occupancy" onClick={check} style={{ marginTop: 18 }}>Check</button>
        </div>
      </div>
      {err && <div className="banner bad">{err}</div>}
      {res && (
        <div className="panel" data-testid="occupancy-result">
          <div className={`banner ${res.valid ? 'ok' : 'bad'}`} data-testid="occupancy-verdict">
            {res.valid ? 'Within the configured occupancy limits.' : res.violations.join(' · ')}
          </div>
          <div className="cards">
            <div className="card"><div className="k">Adults</div><div className="v" data-testid="adult-count">{res.adult_count}</div></div>
            <div className="card"><div className="k">Children</div><div className="v" data-testid="child-count">{res.child_count}</div></div>
            <div className="card"><div className="k">Total / maximum</div><div className="v">{res.guest_count} / {res.limits.max_total_guests}</div></div>
            <div className="card"><div className="k">Child if age ≤</div><div className="v" data-testid="child-max-age">{res.child_max_age}</div></div>
          </div>
          <table data-testid="guest-table">
            <thead><tr><th>#</th><th>Age</th><th>Classified as</th></tr></thead>
            <tbody>
              {res.guests.map((g, i) => (
                <tr key={i}><td>{i + 1}</td><td>{g.age}</td>
                  <td><span className={`badge ${g.guest_type === 'ADULT' ? 'adult' : 'child'}`}>{g.guest_type}</span></td></tr>
              ))}
            </tbody>
          </table>
          <p className="subtitle" style={{ marginTop: 12 }}>
            Limits: max total {res.limits.max_total_guests}, max adults {res.limits.max_adults ?? 'no limit'}, max children {res.limits.max_children ?? 'no limit'}, minimum {res.limits.min_total_guests ?? 'none'}.
          </p>
        </div>
      )}
    </Page>
  )
}
