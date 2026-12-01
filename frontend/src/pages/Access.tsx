// CR-2 (1 Dec 2026): User access configuration. The administrator gives or takes away each menu for each user.
// The menus come from the server's menu registry, so menus added in later versions appear here automatically.
import { Fragment, useEffect, useState } from 'react'
import { ApiError, send } from '../api'
import { ErrorPanel, Page, fmtDateTime, useApi, useScrollIntoView } from '../ui'

type Resp = {
  roles: { id: number; code: string; name: string }[]
  permissions: { id: number; code: string; description: string }[]
  grants: { role_id: number; permission_id: number }[]
  users: { id: number; display_name: string; email: string | null; is_active: boolean; created_at: string; roles: string[] }[]
  identity_provider: string
}
type Cell = { default: boolean; override: boolean | null; has: boolean; locked: boolean }
type UA = {
  menus: { code: string; label: string; group: string; path: string; default_text: string; grantable: boolean; removable: boolean }[]
  users: { id: number; display_name: string; email: string | null; roles: string[]; menus: Record<string, Cell> }[]
  guests_hidden: number
}

export default function Access() {
  const { data, error } = useApi<Resp>('/api/admin/access')
  const ua = useApi<UA>('/api/admin/user-access')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const [busy, setBusy] = useState('')
  // The box shows the click at once; the server's answer replaces it when the list reloads.
  const [pending, setPending] = useState<Record<string, boolean>>({})
  useEffect(() => setPending({}), [ua.data])
  if (error) return <Page title="User access configuration"><ErrorPanel error={error} /></Page>
  if (ua.error) return <Page title="User access configuration"><ErrorPanel error={ua.error} /></Page>
  if (!data || !ua.data) return null
  const has = (r: number, p: number) => data.grants.some((g) => g.role_id === r && g.permission_id === p)

  const change = async (userId: number, name: string, menus: Record<string, string>, text: string) => {
    setMsg(null)
    setBusy(`${userId}`)
    try {
      await send('PUT', `/api/admin/user-access/${userId}`, { menus })
      setMsg({ ok: true, text: `${name}: ${text}. The change applies the next time the page is opened and is in the audit log.` })
      ua.reload()
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
      setPending({})
    } finally {
      setBusy('')
    }
  }
  const groups = ua.data.menus.reduce<string[]>((a, m) => (a.includes(m.group) ? a : [...a, m.group]), [])

  return (
    <Page title="User access configuration"
      subtitle="Tick a box to give a user that menu; untick it to take the menu away. Each user starts with the menus of their role; a changed box is marked. Every menu, including menus added in later versions, is listed here.">
      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="ua-message">{msg.text}</div>}
      <div className="panel">
        <h2>Menus per user</h2>
        <div className="legend" style={{ marginBottom: 10 }}>
          <span><input type="checkbox" checked readOnly /> has the menu</span>
          <span className="ua-changed">changed from the role</span>
          <span><input type="checkbox" disabled /> fixed (cannot be changed)</span>
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table className="matrix ua" data-testid="ua-matrix">
            <thead>
              <tr>
                <th>Menu</th><th>By default</th>
                {ua.data.users.map((u) => (
                  <th key={u.id} style={{ textAlign: 'center' }} data-testid={`ua-user-${u.id}`}>
                    {u.display_name}<br /><small>{u.roles.join(', ')}</small>
                    {Object.values(u.menus).some((c) => c.override !== null) && (
                      <><br /><button className="link" data-testid={`ua-reset-${u.id}`} disabled={busy !== ''}
                        onClick={() => change(u.id, u.display_name, Object.fromEntries(Object.entries(u.menus)
                          .filter(([, c]) => c.override !== null).map(([k]) => [k, 'DEFAULT'])), 'back to the role defaults')}>
                        Reset to role</button></>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => (
                <Fragment key={g || 'main'}>
                  <tr className="ua-group"><td colSpan={2 + ua.data!.users.length}>{g || 'Main'}</td></tr>
                  {ua.data!.menus.filter((m) => m.group === g).map((m) => (
                    <tr key={m.code} data-testid={`ua-row-${m.code}`}>
                      <td><strong>{m.label}</strong><br /><small className="mono">{m.path}</small></td>
                      <td><small>{m.default_text}</small></td>
                      {ua.data!.users.map((u) => {
                        const c = u.menus[m.code]
                        return (
                          <td key={u.id} className={`ua-cell ${c.override !== null ? 'ua-changed' : ''}`}
                            title={c.locked ? 'Fixed' : c.override === null ? 'As the role gives' : c.override ? 'Given by the administrator' : 'Taken away by the administrator'}>
                            <input type="checkbox" data-testid={`ua-${m.code}-${u.id}`} checked={pending[`${u.id}:${m.code}`] ?? c.has} disabled={c.locked || busy !== ''}
                              aria-label={`${m.label} for ${u.display_name}`}
                              onChange={(e) => (setPending({ ...pending, [`${u.id}:${m.code}`]: e.target.checked }), change(u.id, u.display_name, { [m.code]: e.target.checked ? 'GRANT' : 'REMOVE' },
                                `${m.label} ${e.target.checked ? 'given' : 'taken away'}`))} />
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
        <p className="subtitle" style={{ marginTop: 10 }}>
          Users appear here after their first sign-in. {ua.data.guests_hidden ? `${ua.data.guests_hidden} guest account(s) are not listed: guests use the guest pages, not these menus. ` : ''}
          User access configuration itself stays with administrators. Giving an Administration menu opens only that page's
          functions, not the rest of Administration.
        </p>
      </div>

      <div className="panel">
        <h2>Users (provisioned on first sign-in)</h2>
        <p className="subtitle">Identity provider: {data.identity_provider}.</p>
        <table data-testid="users-table">
          <thead><tr><th>Name</th><th>Email</th><th>Roles</th><th>First seen</th><th>Active</th></tr></thead>
          <tbody>
            {data.users.map((u) => (
              <tr key={u.id}><td>{u.display_name}</td><td>{u.email}</td>
                <td>{u.roles.map((r) => <span key={r} className="badge brand" style={{ marginRight: 4 }}>{r}</span>)}</td>
                <td>{fmtDateTime(u.created_at)}</td><td>{u.is_active ? 'Yes' : 'No'}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="panel">
        <h2>Role permissions (reference, spec A2.1)</h2>
        <table className="matrix" data-testid="permission-matrix">
          <thead><tr><th>Permission</th>{data.roles.map((r) => <th key={r.id} style={{ textAlign: 'center' }}>{r.code}</th>)}</tr></thead>
          <tbody>
            {data.permissions.map((p) => (
              <tr key={p.id}>
                <td><span className="mono">{p.code}</span><br /><small style={{ color: 'var(--muted)' }}>{p.description}</small></td>
                {data.roles.map((r) => has(r.id, p.id)
                  ? <td key={r.id} className="yes">✓</td>
                  : <td key={r.id} className="no">·</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Page>
  )
}
