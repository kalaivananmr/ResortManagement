import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError, get } from './api'

export type Me = {
  user_id: number
  username: string
  display_name: string
  email: string | null
  roles: string[]
  permissions: string[]
  is_employee: boolean
}

export const MeContext = createContext<Me | null>(null)
export const useMe = () => useContext(MeContext)!
export const can = (me: Me, perm: string) => me.permissions.includes(perm)

export function useApi<T>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!path) return
    let live = true
    setLoading(true)
    get<T>(path)
      .then((d) => live && (setData(d), setError(null)))
      .catch((e) => live && setError(e))
      .finally(() => live && setLoading(false))
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, tick, ...deps])
  return { data, error, loading, reload: () => setTick((t) => t + 1) }
}

export function ErrorPanel({ error }: { error: ApiError }) {
  if (error.status === 403)
    return (
      <div className="banner bad" data-testid="access-denied">
        <strong>Access denied (HTTP 403).</strong> {error.message}
      </div>
    )
  return (
    <div className="banner bad" data-testid="error-banner">
      <strong>Error {error.status}.</strong> {error.message}
    </div>
  )
}

export function Page({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <div>
      <h1>{title}</h1>
      {subtitle && <p className="subtitle">{subtitle}</p>}
      {children}
    </div>
  )
}

export const fmtTime = (t: string | null | undefined) => {
  if (!t) return '—'
  const [h, m] = t.split(':').map(Number)
  const ap = h >= 12 ? 'PM' : 'AM'
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, '0')} ${ap}`
}
export const fmtDateTime = (s: string) =>
  new Date(s).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short' })
export const inr = (n: number | string | null | undefined) =>
  n === null || n === undefined || n === ''
    ? '—'
    : `₹${Number(n).toLocaleString('en-IN', Number.isInteger(Number(n)) ? {} : { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

/** Scroll a message banner into view when its text changes (errors appear at the top of long pages). */
export function useScrollIntoView<T extends HTMLElement>(dep: unknown) {
  const ref = useRef<T>(null)
  useEffect(() => {
    if (dep) ref.current?.scrollIntoView({ block: 'center', behavior: 'instant' as ScrollBehavior })
  }, [dep])
  return ref
}
