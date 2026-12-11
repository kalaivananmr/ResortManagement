// Date blocks (A5.7, B8.6): close the whole villa for maintenance, private use or an owner stay (9 Dec 2026: no room choice).
import { useState } from 'react'
import { ApiError, api, send } from '../api'
import { fmtDate, todayIST, useRooms } from '../booking'
import { ErrorPanel, Page, fmtDateTime, useApi } from '../ui'

type Block = { id: number; start_date: string; end_date: string; block_reason: string; status: string; rooms: string[]; created_by: string; created_at: string }

export default function DateBlocks() {
  const rooms = useRooms()
  const { data, error, reload } = useApi<Block[]>('/api/staff/date-blocks')
  const [form, setForm] = useState({ start_date: todayIST(), end_date: todayIST(), reason: '' })
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  const create = async () => {
    setMsg(null)
    try {
      await send('POST', '/api/staff/date-blocks', { ...form, room_ids: [] })   // no rooms = the whole villa
      setMsg({ ok: true, text: 'Dates blocked.' })
      reload()
    } catch (e) {
      const ae = e as ApiError
      const d = ae.detail as { conflicts?: string[] }
      setMsg({ ok: false, text: `${ae.status}: ${ae.message}${d?.conflicts?.length ? ` — ${d.conflicts.join(', ')}` : ''}` })
    }
  }
  const release = async (id: number) => {
    await api(`/api/staff/date-blocks/${id}`, { method: 'DELETE' })
    setMsg({ ok: true, text: `Block #${id} released.` })
    reload()
  }
  return (
    <Page title="Date blocks" subtitle="A block cannot overlap a hold or a booking; cancel the booking first (resort-initiated cancellation, Phase 4).">
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="block-message">{msg.text}</div>}
      <div className="panel">
        <h2>Block dates</h2>
        <div className="row">
          <label className="field"><span className="lbl">First night</span>
            <input type="date" data-testid="block-start" value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value, end_date: e.target.value })} /></label>
          <label className="field"><span className="lbl">Last night</span>
            <input type="date" data-testid="block-end" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} /></label>
          <label className="field" style={{ flex: 1 }}><span className="lbl">Reason</span>
            <input data-testid="block-reason" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="Maintenance, private use, owner stay…" /></label>
        </div>
        <p className="subtitle" style={{ margin: '12px 0' }}>The whole villa is blocked for these nights.</p>
        <button data-testid="create-block" onClick={create}>Block</button>
      </div>
      {error && <ErrorPanel error={error} />}
      <div className="panel">
        <h2>Active blocks</h2>
        <table data-testid="block-table">
          <thead><tr><th>#</th><th>Nights</th><th>Blocked</th><th>Reason</th><th>By</th><th /></tr></thead>
          <tbody>{data?.map((b) => (
            <tr key={b.id}><td>{b.id}</td><td>{fmtDate(b.start_date)} – {fmtDate(b.end_date)}</td><td>{b.rooms.length >= rooms.length ? 'Whole villa' : b.rooms.join(', ')}</td>
              <td>{b.block_reason}</td><td>{b.created_by}<br /><small>{fmtDateTime(b.created_at)}</small></td>
              <td><button className="secondary" data-testid={`release-${b.id}`} onClick={() => release(b.id)}>Release</button></td></tr>
          ))}</tbody>
        </table>
      </div>
    </Page>
  )
}
