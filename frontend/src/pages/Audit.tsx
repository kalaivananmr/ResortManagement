import { useState } from 'react'
import { ErrorPanel, Page, fmtDateTime, useApi } from '../ui'

type Item = {
  id: number; created_at: string; actor: string; entity_name: string; entity_id: string; action: string
  before: Record<string, unknown> | null; after: Record<string, unknown> | null; correlation_id: string | null
}
const show = (v: unknown) => (v === null || v === undefined ? '∅' : typeof v === 'object' ? JSON.stringify(v) : String(v))

function Changes({ before, after }: { before: Item['before']; after: Item['after'] }) {
  const keys = Object.keys(after ?? before ?? {})
  if (!keys.length) return <span>—</span>
  return (
    <div className="diff">
      {keys.slice(0, 12).map((k) => (
        <div key={k}>
          {k}: {before && k in before && <><span className="old">{show(before[k])}</span> → </>}
          <span className="new">{show(after?.[k])}</span>
        </div>
      ))}
      {keys.length > 12 && <div>… {keys.length - 12} more</div>}
    </div>
  )
}

export default function Audit() {
  const [entity, setEntity] = useState('')
  const { data, error } = useApi<{ total: number; items: Item[] }>(
    `/api/admin/audit-logs${entity ? `?entity_name=${entity}` : ''}`,
  )
  if (error) return <Page title="Audit log"><ErrorPanel error={error} /></Page>
  return (
    <Page title="Audit log" subtitle="Append-only: the application's database role cannot edit or delete entries (A19, B6.12.12).">
      <div className="row" style={{ marginBottom: 12 }}>
        <select data-testid="audit-entity" value={entity} onChange={(e) => setEntity(e.target.value)}>
          <option value="">All entities</option>
          <option value="resort_configuration">resort_configuration</option>
          <option value="terms_versions">terms_versions</option>
          <option value="resorts">resorts</option>
          <option value="system">system</option>
        </select>
        <span className="subtitle" style={{ margin: 0 }}>{data?.total ?? 0} entries</span>
      </div>
      <div className="panel">
        <table data-testid="audit-table" style={{ tableLayout: 'fixed' }}>
          <colgroup><col style={{ width: 150 }} /><col style={{ width: 140 }} /><col style={{ width: 220 }} /><col style={{ width: 110 }} /><col /></colgroup>
          <thead><tr><th>When (IST)</th><th>Who</th><th>Entity</th><th>Action</th><th>Changes (before → after)</th></tr></thead>
          <tbody>
            {data?.items.map((a) => (
              <tr key={a.id}>
                <td>{fmtDateTime(a.created_at)}</td><td>{a.actor}</td>
                <td><span className="mono" style={{ overflowWrap: 'anywhere' }}>{a.entity_name}#{a.entity_id}</span></td>
                <td><span className="badge brand">{a.action}</span></td>
                <td><Changes before={a.before} after={a.after} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Page>
  )
}
