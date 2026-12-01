import { currentUser } from './auth'

const BASE = import.meta.env.VITE_API_URL ?? 'http://localhost:8010'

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
  const user = await currentUser()
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(user ? { Authorization: `Bearer ${user.access_token}` } : {}),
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
