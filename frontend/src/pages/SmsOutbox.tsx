// SMS messages "sent" by the system. Until an SMS provider is configured the dummy sender is used:
// messages are recorded here but never reach a phone. OTP codes are never stored.
import { ErrorPanel, Page, fmtDateTime, useApi } from '../ui'

type Item = { id: number; event_code: string; status: string; provider_message_id: string; payload: Record<string, unknown>; sent_at: string }

export default function SmsOutbox() {
  const { data, error } = useApi<{ provider: string; items: Item[] }>('/api/admin/sms-outbox')
  return (
    <Page title="SMS outbox" subtitle="Text messages sent by the system, newest first.">
      {error && <ErrorPanel error={error} />}
      {data && (
        <>
          <div className={`banner ${data.provider === 'dummy' ? 'warn' : 'info'}`} data-testid="sms-provider">
            SMS provider: <strong>{data.provider}</strong>
            {data.provider === 'dummy' && ' — no SMS provider is configured yet, so messages are recorded but not delivered to phones.'}
          </div>
          <div className="panel">
            <table data-testid="sms-table">
              <thead><tr><th>#</th><th>Sent</th><th>Message</th><th>To</th><th>Provider</th><th>Message id</th><th>Status</th><th>Delivered to phone</th></tr></thead>
              <tbody>{data.items.map((m) => (
                <tr key={m.id}><td>{m.id}</td><td>{fmtDateTime(m.sent_at)}</td><td>{m.event_code}</td><td>{String(m.payload.to)}</td>
                  <td>{String(m.payload.provider)}</td><td className="mono">{m.provider_message_id}</td><td>{m.status}</td>
                  <td>{m.payload.delivered_to_phone ? 'Yes' : 'No (dummy)'}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </>
      )}
    </Page>
  )
}
