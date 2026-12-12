import { marked } from 'marked'
import { useEffect, useState } from 'react'
import { ApiError, send } from '../api'
import { ErrorPanel, Page, fmtDateTime, useApi } from '../ui'

type Version = { id: number; document_type: string; version_label: string; effective_from: string; created_at: string; content: string }
type Resp = { current: Record<string, number | null>; versions: Version[] }
type Preview = { rendered: string; placeholders: string[]; missing: string[]; unknown: string[]; publishable: boolean }
const TYPES = ['HOUSE_RULES', 'TERMS', 'PRIVACY_NOTICE', 'CORPORATE_TERMS']   // CORPORATE_TERMS: corporate package (8 Dec 2026)

export default function Terms() {
  const [docType, setDocType] = useState('HOUSE_RULES')
  const { data, error, reload } = useApi<Resp>(`/api/admin/terms?document_type=${docType}`)
  const [content, setContent] = useState('')
  const [label, setLabel] = useState('')
  const [from, setFrom] = useState(() => {
    const d = new Date()
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16) // local time
  })
  const [preview, setPreview] = useState<Preview | null>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const current = data?.versions.find((v) => v.id === data.current[docType])

  useEffect(() => {
    if (current) {
      setContent(current.content)
      setLabel(`v${data!.versions.length + 1}`)
      setPreview(null)
    }
  }, [current?.id, docType]) // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <Page title="Terms & house rules"><ErrorPanel error={error} /></Page>

  const doPreview = async () => setPreview(await send<Preview>('POST', '/api/admin/terms/preview', { content }))
  const publish = async () => {
    setMsg(null)
    try {
      const v = await send<Version>('POST', '/api/admin/terms', {
        document_type: docType, version_label: label, content, effective_from: new Date(from).toISOString(),
      })
      setMsg({ ok: true, text: `Published ${docType} ${v.version_label}.` })
      reload()
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
      await doPreview()
    }
  }

  return (
    <Page title="Terms & house rules" subtitle="Versioned documents (A5.11). Placeholders in {{double braces}} are filled from resort configuration (A5.12).">
      <div className="row" style={{ marginBottom: 16 }}>
        {TYPES.map((t) => (
          <button key={t} className={t === docType ? '' : 'secondary'} data-testid={`doctype-${t}`} onClick={() => setDocType(t)}>
            {t.replace('_', ' ')}
          </button>
        ))}
      </div>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="terms-message">{msg.text}</div>}
      <div className="panel">
        <h2>Versions</h2>
        <table data-testid="terms-versions">
          <thead><tr><th>Version</th><th>Effective from</th><th>Created</th><th>Status</th></tr></thead>
          <tbody>
            {data?.versions.map((v) => (
              <tr key={v.id} className={v.id === data.current[docType] ? 'current' : ''}>
                <td>{v.version_label}</td><td>{fmtDateTime(v.effective_from)}</td><td>{fmtDateTime(v.created_at)}</td>
                <td>{v.id === data.current[docType] ? <span className="badge brand">Current</span> : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="panel">
        <h2>New version</h2>
        <div className="row" style={{ marginBottom: 10 }}>
          <label className="field"><span className="lbl">Version label</span>
            <input data-testid="terms-label" value={label} onChange={(e) => setLabel(e.target.value)} /></label>
          <label className="field"><span className="lbl">Effective from</span>
            <input type="datetime-local" data-testid="terms-from" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        </div>
        <textarea data-testid="terms-content" value={content} onChange={(e) => setContent(e.target.value)} />
        <div className="row" style={{ marginTop: 12 }}>
          <button className="secondary" data-testid="terms-preview" onClick={doPreview}>Preview with current values</button>
          <button data-testid="terms-publish" onClick={publish}>Publish version</button>
        </div>
      </div>
      {preview && (
        <div className="panel" data-testid="terms-preview-panel">
          <h2>Preview {preview.publishable ? <span className="badge ok">All placeholders filled</span> : <span className="badge bad">Cannot publish</span>}</h2>
          <div className="chips" style={{ marginBottom: 12 }}>
            {preview.placeholders.map((p) => (
              <span key={p} className={`badge ${preview.missing.includes(p) || preview.unknown.includes(p) ? 'bad' : 'ok'}`}>
                {p}{preview.missing.includes(p) ? ' (no value)' : preview.unknown.includes(p) ? ' (unknown)' : ''}
              </span>
            ))}
          </div>
          <div className="doc" dangerouslySetInnerHTML={{ __html: marked.parse(preview.rendered) as string }} />
        </div>
      )}
    </Page>
  )
}
