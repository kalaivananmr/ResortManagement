// 18 Dec 2026: the administrator's list of booking sources (phone call, WhatsApp, walk-in, ECR Villa, Booking.com,
// Airbnb, ...). The staff booking page lists the active ones as "Mode of booking".
import { useEffect, useState } from 'react'
import { ApiError, api, send } from '../api'

type Source = { id: number; source_name: string; channel: string; sends_payment_link: boolean; sort_order: number; is_active: boolean }
const CHANNELS: Record<string, string> = { VOICE: 'Phone / agent', WHATSAPP: 'WhatsApp', WALK_IN: 'Walk-in' }
const blank = { source_name: '', channel: 'VOICE', sends_payment_link: false, sort_order: 100, is_active: true }

export default function BookingSources() {
  const [rows, setRows] = useState<Source[]>([])
  const [add, setAdd] = useState(blank)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const load = () => api<Source[]>('/api/admin/booking-sources').then(setRows).catch(() => setRows([]))
  useEffect(() => { load() }, [])
  const save = async (body: Omit<Source, 'id'>, id?: number, done = 'Saved.') => {
    setMsg(null)
    try {
      await send(id ? 'PUT' : 'POST', `/api/admin/booking-sources${id ? `/${id}` : ''}`, body)
      setMsg({ ok: true, text: done })
      await load()
      return true
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
      return false
    }
  }
  const edit = (r: Source, patch: Partial<Source>) => setRows(rows.map((x) => (x.id === r.id ? { ...x, ...patch } : x)))
  return (
    <div className="panel" data-testid="booking-sources">
      <h2>Mode of booking (booking sources)</h2>
      <p className="subtitle">Listed on the staff booking page. Without a payment link (walk-in, an agent or a booking site that takes the money), staff record the payment on the booking.</p>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="bs-msg">{msg.text}</div>}
      <table>
        <thead><tr><th>Name</th><th>Counts as</th><th>Send payment link</th><th>Order</th><th>In use</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} data-testid={`bs-row-${r.id}`}>
              <td><input value={r.source_name} onChange={(e) => edit(r, { source_name: e.target.value })} /></td>
              <td><select value={r.channel} onChange={(e) => edit(r, { channel: e.target.value })}>{Object.entries(CHANNELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></td>
              <td><input type="checkbox" checked={r.sends_payment_link} onChange={(e) => edit(r, { sends_payment_link: e.target.checked })} /></td>
              <td><input style={{ width: 60 }} value={r.sort_order} onChange={(e) => edit(r, { sort_order: Number(e.target.value) || 0 })} /></td>
              <td><input type="checkbox" checked={r.is_active} onChange={(e) => edit(r, { is_active: e.target.checked })} /></td>
              <td><button className="secondary" onClick={() => { const { id, ...body } = r; save(body, id) }}>Save</button></td>
            </tr>
          ))}
          <tr>
            <td><input data-testid="bs-new-name" placeholder="e.g. MakeMyTrip" value={add.source_name} onChange={(e) => setAdd({ ...add, source_name: e.target.value })} /></td>
            <td><select data-testid="bs-new-channel" value={add.channel} onChange={(e) => setAdd({ ...add, channel: e.target.value })}>{Object.entries(CHANNELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></td>
            <td><input type="checkbox" data-testid="bs-new-link" checked={add.sends_payment_link} onChange={(e) => setAdd({ ...add, sends_payment_link: e.target.checked })} /></td>
            <td><input style={{ width: 60 }} value={add.sort_order} onChange={(e) => setAdd({ ...add, sort_order: Number(e.target.value) || 0 })} /></td>
            <td />
            <td><button data-testid="bs-add" disabled={add.source_name.trim().length < 2} onClick={async () => { if (await save(add, undefined, 'Booking source added.')) setAdd(blank) }}>Add</button></td>
          </tr>
        </tbody>
      </table>
    </div>
  )
}
