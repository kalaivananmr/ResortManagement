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
  /** 12 Dec 2026: signed in with the application's own password (not the administrator's Keycloak sign-in). */
  local_sign_in?: boolean
  /** CR-2: menus this user can open (registry order) and the pages of the menus they cannot. */
  menus: MenuItem[]
  denied_paths: string[]
}
export type MenuItem = { code: string; label: string; group: string; path: string }

/** CR-1 / CR-3: property name, type, whole-property capacity and UPI IDs (public, no sign-in). */
export type Branding = {
  brand_color: string; property_name: string; property_type: string; whole_property_capacity: number
  /** CR-6: false = rooms are not let separately; every booking is for the whole property. */
  rooms_bookable_separately: boolean
  address: string | null; gstin: string | null; upi_ids: { upi_id: string; label: string | null }[]
  /** CR-8: the corporate package (day outing) when the administrator offers it, else null. */
  corporate: { rate_per_person: number; min_persons: number; max_persons: number; start: string; end: string
    alcohol_policy: 'OUTSIDE_ALLOWED' | 'NOT_PERMITTED' } | null
}
let brandingPromise: Promise<Branding> | null = null
export function useBranding(): Branding | null {
  const [b, setB] = useState<Branding | null>(null)
  useEffect(() => {
    brandingPromise ??= get<Branding>('/api/branding')
    brandingPromise.then((x) => { setB(x); if (x?.property_name) document.title = x.property_name }).catch(() => { brandingPromise = null })
  }, [])
  return b
}
export const refreshBranding = () => { brandingPromise = null }

export const MeContext = createContext<Me | null>(null)
export const useMe = () => useContext(MeContext)!
export const can = (me: Me, perm: string) => me.permissions.includes(perm)
export const hasMenu = (me: Me, code: string) => me.menus.some((m) => m.code === code)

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
