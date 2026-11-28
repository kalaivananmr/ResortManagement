// Date blocks (A5.7, B8.6): close rooms for maintenance, private use or an owner stay.
import { useState } from 'react'
import { ApiError, api, send } from '../api'
import { fmtDate, todayIST, useRooms } from '../booking'
import { ErrorPanel, Page, fmtDateTime, useApi } from '../ui'

type Block = { id: number; start_date: string; end_date: string; block_reason: string; status: string; rooms: string[]; created_by: string; created_at: string }

export default function DateBlocks() {
  const rooms = useRooms()
  const { data, error, reload } = useApi<Block[]>('/api/staff/date-blocks')
  const [form, setForm] = useState({ start_date: todayIST(), end_date: todayIST(), reason: '' })
  const [picked, setPicked] = useState<number[]>([])
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  const create = async () => {
    setMsg(null)
    try {
      await send('POST', '/api/staff/date-blocks', { ...form, room_ids: picked })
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
            <input type="date" data-testid="block-start" value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} /></label>
          <label className="field"><span className="lbl">Last night</span>
            <input type="date" data-testid="block-end" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} /></label>
          <label className="field" style={{ flex: 1 }}><span className="lbl">Reason</span>
            <input data-testid="block-reason" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="Maintenance, private use, owner stay…" /></label>
        </div>
        <div className="row" style={{ margin: '12px 0' }}>
          <span>Rooms:</span>
          {rooms.map((r) => (
            <label key={r.id} className="row">
              <input type="checkbox" data-testid={`block-room-${r.code}`} checked={picked.includes(r.id)}
                onChange={(e) => setPicked(e.target.checked ? [...picked, r.id] : picked.filter((x) => x !== r.id))} />
              {r.name}
            </label>
          ))}
          <small>(none ticked = whole resort)</small>
        </div>
        <button data-testid="create-block" onClick={create}>Block</button>
      </div>
      {error && <ErrorPanel error={error} />}
      <div className="panel">
        <h2>Active blocks</h2>
        <table data-testid="block-table">
          <thead><tr><th>#</th><th>Nights</th><th>Rooms</th><th>Reason</th><th>By</th><th /></tr></thead>
          <tbody>{data?.map((b) => (
            <tr key={b.id}><td>{b.id}</td><td>{fmtDate(b.start_date)} – {fmtDate(b.end_date)}</td><td>{b.rooms.join(', ')}</td>
              <td>{b.block_reason}</td><td>{b.created_by}<br /><small>{fmtDateTime(b.created_at)}</small></td>
              <td><button className="secondary" data-testid={`release-${b.id}`} onClick={() => release(b.id)}>Release</button></td></tr>
          ))}</tbody>
        </table>
      </div>
    </Page>
  )
}
