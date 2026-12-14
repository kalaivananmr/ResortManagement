// CR-2 (1 Dec 2026): User access configuration. The administrator gives or takes away each menu for each user.
// The menus come from the server's menu registry, so menus added in later versions appear here automatically.
import { Fragment, useEffect, useState } from 'react'
import { ApiError, send } from '../api'
import { ErrorPanel, Page, fmtDateTime, useApi, useMe, useScrollIntoView } from '../ui'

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
  users: { id: number; display_name: string; email: string | null; roles: string[]; menus: Record<string, Cell>
    username: string | null; local_sign_in: boolean }[]
  guests_hidden: number
  can_create_staff: boolean
  staff_roles: string[]
  default_password: string
}

export default function Access() {
  const { data, error, reload } = useApi<Resp>('/api/admin/access')
  const ua = useApi<UA>('/api/admin/user-access')
  const me = useMe()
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
  const resetPassword = async (userId: number, name: string) => {
    if (!window.confirm(`Set the password of ${name} back to the default (${ua.data!.default_password})?`)) return
    setMsg(null)
    try {
      const r = await send<{ username: string; password: string }>('POST', `/api/admin/staff-users/${userId}/reset-password`, {})
      setMsg({ ok: true, text: `${name} can now sign in as ${r.username} with the password ${r.password}.` })
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
    }
  }
  const deleteUser = async (userId: number, name: string) => {
    if (!window.confirm(`Delete ${name}? They can no longer sign in. Bookings and payments they handled keep their name.`)) return
    setMsg(null)
    setBusy(`${userId}`)
    try {
      await send('DELETE', `/api/admin/staff-users/${userId}`, {})
      setMsg({ ok: true, text: `${name} deleted. The change is in the audit log.` })
      ua.reload()
      reload()
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
    } finally {
      setBusy('')
    }
  }
  const groups = ua.data.menus.reduce<string[]>((a, m) => (a.includes(m.group) ? a : [...a, m.group]), [])

  return (
    <Page title="User access configuration"
      subtitle="Tick a box to give a user that menu; untick it to take the menu away. Each user starts with the menus of their role; a changed box is marked. Every menu, including menus added in later versions, is listed here.">
      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="ua-message">{msg.text}</div>}
      <AddStaff enabled={ua.data.can_create_staff} roles={ua.data.staff_roles} defaultPassword={ua.data.default_password} onCreated={() => { ua.reload(); reload() }} />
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
                    {u.local_sign_in && <><br /><small className="mono">{u.username}</small><br />
                      <button className="link" data-testid={`ua-reset-pw-${u.id}`} onClick={() => resetPassword(u.id, u.display_name)}>
                        Reset password</button></>}
                    {u.id !== me.user_id && <><br />
                      <button className="link" style={{ color: 'var(--bad, #b00020)' }} data-testid={`ua-delete-${u.id}`} disabled={busy !== ''}
                        onClick={() => deleteUser(u.id, u.display_name)}>Delete user</button></>}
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
          Staff added above appear here at once; staff added with the server tools appear after their first sign-in. {ua.data.guests_hidden ? `${ua.data.guests_hidden} guest account(s) are not listed: guests use the guest pages, not these menus. ` : ''}
          User access configuration itself stays with administrators. Giving an Administration menu opens only that page's
          functions, not the rest of Administration.
        </p>
      </div>

      <div className="panel">
        <h2>Users</h2>
        <p className="subtitle">Identity provider: {data.identity_provider}.</p>
        <table data-testid="users-table">
          <thead><tr><th>Name</th><th>Email</th><th>Roles</th><th>Added</th><th>Active</th></tr></thead>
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
      <MobileApps />
    </Page>
  )
}

const ROLE_LABEL: Record<string, string> = { RESERVATIONS: 'Reservations', FRONT_DESK: 'Front desk', ACCOUNTS: 'Accounts', ADMIN: 'Administrator' }

/** CR-11 (8 Dec 2026), changed 12 Dec 2026: the administrator adds a staff member. Staff sign in with the default
 *  password (no authenticator app) and can change it; a new administrator still gets a Keycloak account with a
 *  temporary password and the authenticator app. */
function AddStaff({ enabled, roles, defaultPassword, onCreated }: { enabled: boolean; roles: string[]; defaultPassword: string; onCreated: () => void }) {
  const blank = { username: '', first_name: '', last_name: '', email: '', role: 'FRONT_DESK' }
  const [f, setF] = useState(blank)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<{ username: string; name: string; password: string; local: boolean } | null>(null)
  const [err, setErr] = useState('')
  const valid = /^[A-Za-z0-9._-]{3,40}$/.test(f.username) && f.first_name.trim() !== ''
  const create = async () => {
    setBusy(true); setErr(''); setDone(null)
    try {
      const r = await send<{ username: string; temporary_password: string; local_sign_in: boolean; user: { display_name: string } }>('POST', '/api/admin/staff-users', { ...f, email: f.email.trim() || null })
      setDone({ username: r.username, name: r.user.display_name, password: r.temporary_password, local: r.local_sign_in })
      setF(blank)
      onCreated()
    } catch (e) {
      setErr(`${(e as ApiError).status}: ${(e as ApiError).message}`)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="panel" data-testid="add-staff">
      <h2>Add a staff member</h2>
      {!enabled ? (
        <p className="banner warn" data-testid="add-staff-off">Adding staff from this page is not set up on this server yet. On the server run
          {' '}<span className="mono">sudo lakshmi sync-signin</span> (Linux) or Start.cmd (Windows); until then use <span className="mono">sudo lakshmi add-staff</span>.</p>
      ) : (
        <>
          {err && <div className="banner bad" data-testid="add-staff-error">{err}</div>}
          {done && (done.local ? (
            <div className="banner ok" data-testid="add-staff-done">
              {done.name} can now sign in as <strong>{done.username}</strong> with the password{' '}
              <strong className="mono" data-testid="add-staff-password">{done.password}</strong>. They can change it with
              Change password at the top of the page.
            </div>
          ) : (
            <div className="banner ok" data-testid="add-staff-done">
              {done.name} can now use Administrator sign-in as <strong>{done.username}</strong> with the temporary password{' '}
              <strong className="mono" data-testid="add-staff-password">{done.password}</strong>. Give it in person; it is shown only now.
              At the first sign-in they choose their own password and scan a QR code with an authenticator app.
            </div>
          ))}
          <div className="row" style={{ alignItems: 'flex-end' }}>
            <label className="field"><span className="lbl">User name</span>
              <input data-testid="as-username" value={f.username} placeholder="e.g. meena.r" autoComplete="off" onChange={(e) => setF({ ...f, username: e.target.value.trim() })} /></label>
            <label className="field"><span className="lbl">First name</span>
              <input data-testid="as-first" value={f.first_name} onChange={(e) => setF({ ...f, first_name: e.target.value })} /></label>
            <label className="field"><span className="lbl">Last name</span>
              <input data-testid="as-last" value={f.last_name} onChange={(e) => setF({ ...f, last_name: e.target.value })} /></label>
            <label className="field"><span className="lbl">E-mail (optional)</span>
              <input data-testid="as-email" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></label>
            <label className="field"><span className="lbl">Role</span>
              <select data-testid="as-role" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>
                {roles.map((r) => <option key={r} value={r}>{ROLE_LABEL[r] ?? r}</option>)}</select></label>
            <button data-testid="as-create" disabled={!valid || busy} onClick={create}>Add staff member</button>
          </div>
          <small>User name: letters, digits, dot or dash, no spaces. Staff sign in with the password{' '}
            <span className="mono">{defaultPassword}</span> (no authenticator app); administrators use Administrator sign-in.
            The menus of the role apply; change them below.</small>
        </>
      )}
    </div>
  )
}

type AppKey = { app: string; name: string; active: boolean; hint: string | null; issued_at: string | null
  last_used_at: string | null; access: string }

/** 10 Dec 2026: the owner and front desk Android apps open without a sign-in, with a key built into each app.
 *  A new key is shown once: build the app with it (mobile/build-apks.ps1). A lost phone: switch its key off. */
function MobileApps() {
  const { data, error, reload } = useApi<AppKey[]>('/api/admin/access/mobile-apps')
  const [shown, setShown] = useState<{ app: string; key: string } | null>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const act = async (a: AppKey, what: 'issue' | 'revoke') => {
    const q = what === 'issue'
      ? `Make a new key for ${a.name}? ${a.active ? 'The app now in use stops working until it is built again with the new key.' : ''}`
      : `Switch off ${a.name}? It stops working at once (for a lost or stolen phone).`
    if (!window.confirm(q)) return
    setMsg(null)
    try {
      const r = await send<{ key?: string }>('POST', `/api/admin/access/mobile-apps/${a.app}/${what}`, {})
      if (r.key) setShown({ app: a.name, key: r.key })
      setMsg({ ok: true, text: what === 'issue' ? `New key made for ${a.name}.` : `${a.name} switched off.` })
      reload()
    } catch (e) { setMsg({ ok: false, text: (e as ApiError).message }) }
  }
  return (
    <div className="panel" data-testid="mobile-apps">
      <h2>Mobile apps</h2>
      <p className="subtitle">The Android apps open without a sign-in: each carries its own key. Build them
        with <span className="mono">mobile\build-apks.ps1</span>. Switch an app off here if a phone is lost.</p>
      {error && <ErrorPanel error={error} />}
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="mobile-apps-message">{msg.text}</div>}
      {shown && (
        <div className="banner warn" data-testid="mobile-apps-key">
          Key for {shown.app} (shown only now; use it to build the app):<br />
          <span className="mono" style={{ wordBreak: 'break-all' }} data-testid="mobile-apps-key-value">{shown.key}</span>{' '}
          <button className="secondary" onClick={() => setShown(null)}>Done</button>
        </div>
      )}
      {data && (
        <table>
          <thead><tr><th>App</th><th>Can use</th><th>Key</th><th>Last used</th><th /></tr></thead>
          <tbody>{data.map((a) => (
            <tr key={a.app} data-testid={`mobile-app-${a.app}`}>
              <td><strong>{a.name}</strong></td><td>{a.access}</td>
              <td>{a.active ? <>in use, ends …{a.hint}<br /><small>made {fmtDateTime(a.issued_at!)}</small></> : <span className="badge bad">switched off</span>}</td>
              <td>{a.last_used_at ? fmtDateTime(a.last_used_at) : '—'}</td>
              <td className="row nowrap">
                <button className="secondary" data-testid={`mobile-issue-${a.app}`} onClick={() => act(a, 'issue')}>{a.active ? 'New key' : 'Make key'}</button>
                {a.active && <button className="secondary" data-testid={`mobile-revoke-${a.app}`} onClick={() => act(a, 'revoke')}>Switch off</button>}
              </td>
            </tr>))}</tbody>
        </table>
      )}
    </div>
  )
}
