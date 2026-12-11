import { currentUser } from './auth'

export const BASE = import.meta.env.VITE_API_URL ?? 'http://localhost:8010'

// 10 Dec 2026: the owner and front desk Android apps show this portal and give it their app key instead of a
// sign-in (the server decides what each app may do). Absent in a normal browser.
type AppBridge = { key(): string; appType(): string; version(): string; print?(title: string): void
  saveFile?(name: string, mime: string, base64: string): void }
const bridge = (): AppBridge | undefined => (window as unknown as { LakshmiApp?: AppBridge }).LakshmiApp
export const appKey = (): string => { try { return bridge()?.key() ?? '' } catch { return '' } }
export const appType = (): string => { try { return bridge()?.appType() ?? '' } catch { return '' } }
export const isApp = (): boolean => appKey() !== ''

/** The headers that say who is asking: the app key in the apps, else the signed-in user's token. */
export async function authHeaders(): Promise<Record<string, string>> {
  const key = appKey()
  if (key) return { 'X-App-Key': key }
  const user = await currentUser()
  return user ? { Authorization: `Bearer ${user.access_token}` } : {}
}

/** Print the page; in the apps, Android's print screen (which also saves a PDF to send on WhatsApp). */
export function printPage(title: string) {
  const b = bridge()
  if (b?.print) b.print(title)
  else window.print()
}

/** Save a downloaded file: a browser download, or Downloads on the phone in the apps. */
export async function saveBlob(blob: Blob, name: string) {
  const b = bridge()
  if (b?.saveFile) {
    const buf = new Uint8Array(await blob.arrayBuffer())
    let bin = ''
    for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000))
    b.saveFile(name, blob.type || 'application/octet-stream', btoa(bin))
    return
  }
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, detail: unknown) {
    super(describe(detail))
    this.status = status
    this.detail = detail
  }
}

function describe(detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = (d.loc ?? []).filter((p) => p !== 'body' && p !== 'values').join('.')
        return field ? `${field}: ${d.msg}` : d.msg
      })
      .join('; ')
  }
  if (detail && typeof detail === 'object') {
    const o = detail as { message?: string; missing?: string[]; unknown?: string[] }
    let s = o.message ?? JSON.stringify(detail)
    if (o.missing?.length) s += ` — missing values: ${o.missing.join(', ')}`
    if (o.unknown?.length) s += ` — unknown placeholders: ${o.unknown.join(', ')}`
    return s
  }
  return 'Request failed'
}

export async function api<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const auth = await authHeaders()
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...auth,
        ...(init.headers ?? {}),
      },
    })
  } catch {
    // No response at all: the server is down, or it failed before it could answer.
    throw new ApiError(0, 'The server could not complete this request. Please try again; if it keeps happening, tell the administrator.')
  }
  const body = res.headers.get('content-type')?.includes('json') ? await res.json() : await res.text()
  if (!res.ok) throw new ApiError(res.status, (body as { detail?: unknown })?.detail ?? body)
  return body as T
}

export const get = <T,>(p: string) => api<T>(p)
export const send = <T,>(method: string, p: string, data: unknown) =>
  api<T>(p, { method, body: JSON.stringify(data) })
