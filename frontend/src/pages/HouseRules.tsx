import { marked } from 'marked'
import { ErrorPanel, Page, fmtDateTime, useApi } from '../ui'

type Doc = { version_label: string; effective_from: string; rendered: string }

export default function HouseRules() {
  const { data, error } = useApi<Doc>('/api/terms/current/HOUSE_RULES')
  return (
    <Page title="House rules" subtitle="As shown to guests, with values filled from the resort configuration.">
      {error && <ErrorPanel error={error} />}
      {data && (
        <>
          <p className="subtitle" data-testid="house-rules-version">
            Version {data.version_label} · effective {fmtDateTime(data.effective_from)}
          </p>
          <div className="doc" data-testid="house-rules" dangerouslySetInnerHTML={{ __html: marked.parse(data.rendered) as string }} />
        </>
      )}
    </Page>
  )
}
