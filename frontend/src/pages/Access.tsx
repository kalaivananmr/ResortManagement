import { ErrorPanel, Page, fmtDateTime, useApi } from '../ui'

type Resp = {
  roles: { id: number; code: string; name: string }[]
  permissions: { id: number; code: string; description: string }[]
  grants: { role_id: number; permission_id: number }[]
  users: { id: number; display_name: string; email: string | null; is_active: boolean; created_at: string; roles: string[] }[]
  identity_provider: string
}

export default function Access() {
  const { data, error } = useApi<Resp>('/api/admin/access')
  if (error) return <Page title="Users, roles & permissions"><ErrorPanel error={error} /></Page>
  if (!data) return null
  const has = (r: number, p: number) => data.grants.some((g) => g.role_id === r && g.permission_id === p)
  return (
    <Page title="Users, roles & permissions" subtitle={`Identity provider: ${data.identity_provider}. Permissions follow spec A2.1.`}>
      <div className="panel">
        <h2>Users (provisioned on first sign-in)</h2>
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
        <h2>Permission matrix</h2>
        <table className="matrix" data-testid="permission-matrix">
          <thead><tr><th>Permission</th>{data.roles.map((r) => <th key={r.id} style={{ textAlign: 'center' }}>{r.code}</th>)}</tr></thead>
          <tbody>
            {data.permissions.map((p) => (
              <tr key={p.id}>
                <td><span className="mono">{p.code}</span><br /><small style={{ color: '#5f6b6a' }}>{p.description}</small></td>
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
