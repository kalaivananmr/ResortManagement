// SMS messages "sent" by the system. Until an SMS provider is configured the dummy sender is used:
// messages are recorded here but never reach a phone. OTP codes are never stored.
import { useState } from 'react'
import { ErrorPanel, Page, fmtDateTime, useApi } from '../ui'

type Item = { id: number; event_code: string; channel: string; status: string; provider_message_id: string; payload: Record<string, unknown>; sent_at: string }

export default function SmsOutbox() {
  const [channel, setChannel] = useState('SMS')
  const { data, error } = useApi<{ provider: string; items: Item[] }>(`/api/admin/sms-outbox?channel=${channel}`, [channel])
  return (
    <Page title="Message outbox" subtitle="SMS, WhatsApp and email messages sent by the system, newest first. Until providers are configured, dummy senders record the messages without delivering them.">
      <div className="row" style={{ marginBottom: 12 }}><label className="field"><span className="lbl">Channel</span>
        <select data-testid="outbox-channel" value={channel} onChange={(e) => setChannel(e.target.value)}>{['SMS', 'WHATSAPP', 'EMAIL', 'ALL'].map((c) => <option key={c}>{c}</option>)}</select></label></div>
      {error && <ErrorPanel error={error} />}
      {data && (
        <>
          <div className={`banner ${data.provider === 'dummy' ? 'warn' : 'info'}`} data-testid="sms-provider">
            SMS provider: <strong>{data.provider}</strong>
            {data.provider === 'dummy' && ' — no SMS provider is configured yet, so messages are recorded but not delivered to phones.'}
          </div>
          <div className="panel">
            <table data-testid="sms-table">
              <thead><tr><th>#</th><th>Sent</th><th>Channel</th><th>Message</th><th>To</th><th>Provider</th><th>Message id</th><th>Status</th><th>Delivered</th><th>Text</th></tr></thead>
              <tbody>{data.items.map((m) => (
                <tr key={m.id}><td>{m.id}</td><td>{m.sent_at ? fmtDateTime(m.sent_at) : m.status}</td><td>{m.channel}</td><td>{m.event_code}</td><td>{String(m.payload.to)}</td>
                  <td>{String(m.payload.provider ?? 'dummy')}</td><td className="mono">{m.provider_message_id}</td><td>{m.status}</td>
                  <td>{m.payload.delivered_to_phone ? 'Yes' : 'No (dummy)'}</td><td className="msg-body">{String(m.payload.body ?? '')}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </>
      )}
    </Page>
  )
}
