import { Fragment, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { ApiError, appType, get, isApp, send } from './api'
import { accessToken, clearSignIn, setLocalSession, signIn, signOut, userManager } from './auth'
import { MeContext, type Me, useApi, useBranding } from './ui'
import Dashboard from './pages/Dashboard'
import Configuration from './pages/Configuration'
import Terms from './pages/Terms'
import HouseRules from './pages/HouseRules'
import Occupancy from './pages/Occupancy'
import Access from './pages/Access'
import Audit from './pages/Audit'
import PublicBooking from './pages/PublicBooking'
import Availability from './pages/Availability'
import NewBooking from './pages/NewBooking'
import { BookingDetail, BookingList } from './pages/Bookings'
import DateBlocks from './pages/DateBlocks'
import Pricing from './pages/Pricing'
import SmsOutbox from './pages/SmsOutbox'
import { PoliciesPage, RequestsPage } from './pages/Changes'
import { CheckIn, Enquiries, FrontDesk, Reports } from './pages/Operations'
import { FoodAdmin, KitchenSheet } from './pages/Food'
import { ChatbotAdmin, WhatsAppInbox, WhatsAppSimulator } from './pages/WhatsApp'
import { DiscountsAdmin, MyBookings, PrivacyAdmin, SystemHealth } from './pages/Phase8'
import Accounts from './pages/Accounts'
import Expenses from './pages/Expenses'
import { DocumentPrint, OfflineQueue, PaymentLinks, ReceiptView, Reconciliation, RefundApprovals } from './pages/StaffPayments'

function Callback() {
  const done = useRef(false)
  useEffect(() => {
    if (done.current) return
    done.current = true
    // Full page load afterwards so the shell starts again with the signed-in user.
    userManager
      .signinRedirectCallback()
      .then((u) => window.location.replace((u.state as { returnTo?: string })?.returnTo || '/'))
      .catch(() => window.location.replace('/'))
  }, [])
  return <div className="center-screen"><div className="login-card">Completing sign-in…</div></div>
}

function Login() {
  const brand = useBranding()
  const [f, setF] = useState({ username: '', password: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  // 12 Dec 2026: staff sign in with the application's own user name and password; administrators use Keycloak.
  const staffSignIn = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true); setErr('')
    try {
      const r = await send<{ access_token: string; expires_in: number }>('POST', '/api/auth/login', f)
      setLocalSession(r.access_token, r.expires_in)
      window.location.reload()
    } catch (x) {
      setErr((x as Error).message)
      setBusy(false)
    }
  }
  return (
    <div className="center-screen">
      <div className="login-card">
        <h1 data-testid="login-name">{brand?.property_name ?? 'Lakshmi Resort'}</h1>
        <p className="subtitle">Staff &amp; Admin Portal</p>
        <form onSubmit={staffSignIn} data-testid="staff-login">
          {err && <div className="banner bad" data-testid="login-error">{err}</div>}
          <label className="field" style={{ display: 'block' }}><span className="lbl">User name</span>
            <input data-testid="login-username" autoComplete="username" value={f.username} style={{ width: '100%' }}
              onChange={(e) => setF({ ...f, username: e.target.value })} /></label>
          <label className="field" style={{ display: 'block' }}><span className="lbl">Password</span>
            <input data-testid="login-password" type="password" autoComplete="current-password" value={f.password} style={{ width: '100%' }}
              onChange={(e) => setF({ ...f, password: e.target.value })} /></label>
          <button data-testid="staff-sign-in" type="submit" disabled={busy || !f.username.trim() || !f.password}
            style={{ width: '100%', marginTop: 12 }}>{busy ? 'Signing in…' : 'Sign in'}</button>
        </form>
        <p style={{ fontSize: '.9rem', color: 'var(--muted)', marginTop: 18 }}>
          Administrator? Sign in with the authenticator app:
        </p>
        <button className="secondary" data-testid="sign-in" onClick={() => signIn()} style={{ width: '100%' }}>
          Administrator sign-in
        </button>
        <p style={{ marginTop: 18, fontSize: '.9rem' }}>
          Guest? <a href="/book" data-testid="book-link">Book the whole {(brand?.property_type ?? 'villa').toLowerCase()}</a> (no account needed).
        </p>
      </div>
    </div>
  )
}

/** 12 Dec 2026: staff signed in with the application's password change it here (it starts as the default). */
function ChangePassword() {
  const [open, setOpen] = useState(false)
  const [f, setF] = useState({ current_password: '', new_password: '', again: '' })
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (f.new_password !== f.again) return setMsg({ ok: false, text: 'The two new passwords are not the same' })
    setBusy(true); setMsg(null)
    try {
      await send('POST', '/api/auth/change-password', { current_password: f.current_password, new_password: f.new_password })
      setMsg({ ok: true, text: 'Password changed. Use the new password next time you sign in.' })
      setF({ current_password: '', new_password: '', again: '' })
    } catch (x) {
      setMsg({ ok: false, text: (x as Error).message })
    } finally {
      setBusy(false)
    }
  }
  if (!open) return <button className="secondary" data-testid="change-password" onClick={() => { setOpen(true); setMsg(null) }}>Change password</button>
  return (
    <div className="menu-backdrop" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 50 }}
      onClick={(e) => { if (e.target === e.currentTarget) setOpen(false) }}>
      <form className="login-card" onSubmit={save} data-testid="change-password-form">
        <h2>Change password</h2>
        {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="change-password-message">{msg.text}</div>}
        {([['current_password', 'Current password', 'current-password'], ['new_password', 'New password (8 or more characters)', 'new-password'],
          ['again', 'New password again', 'new-password']] as const).map(([k, label, ac]) => (
          <label key={k} className="field" style={{ display: 'block' }}><span className="lbl">{label}</span>
            <input type="password" autoComplete={ac} data-testid={`cp-${k}`} value={f[k]} style={{ width: '100%' }}
              onChange={(e) => setF({ ...f, [k]: e.target.value })} /></label>
        ))}
        <div className="row" style={{ marginTop: 12 }}>
          <button type="submit" disabled={busy || !f.current_password || f.new_password.length < 8}>Save</button>
          <button type="button" className="secondary" onClick={() => setOpen(false)}>Close</button>
        </div>
      </form>
    </div>
  )
}

/** Handovers waiting for staff (A12.4: "Handover assigned" shown in the staff app). */
function WaBadge() {
  const { data, reload } = useApi<{ waiting: number }>('/api/staff/whatsapp/summary')
  useEffect(() => { const t = setInterval(reload, 15000); return () => clearInterval(t) }, [reload])
  return data?.waiting ? <span className="badge bad" data-testid="wa-waiting">{data.waiting}</span> : null
}

/** CR-2: a page whose menu the administrator has removed for this user is refused (the API refuses it too). */
function MenuGuard({ me, children }: { me: Me; children: ReactNode }) {
  const { pathname } = useLocation()
  const denied = me.denied_paths.find((p) => p !== '/' && pathname === p)
  if (!denied) return <>{children}</>
  const admin = denied.startsWith('/admin/') && !me.roles.includes('ADMIN')
  return (
    <div className="banner bad" data-testid="access-denied">
      <strong>Access denied (HTTP 403).</strong>{' '}
      {admin ? 'Administrator role required. ' : ''}You do not have access to this page. The administrator can give
      access in User access configuration.
    </div>
  )
}

export default function App() {
  const brand = useBranding()
  const [me, setMe] = useState<Me | null>(null)
  const [state, setState] = useState<'loading' | 'anon' | 'ready' | 'error'>('loading')
  const [err, setErr] = useState('')
  const isCallback = window.location.pathname === '/callback'
  // Public guest booking page only; staff pages such as /bookings must not match.
  const isPublic = window.location.pathname === '/book' || window.location.pathname === '/book/'
  const isSim = window.location.pathname === '/wa-sim'
  const isMy = window.location.pathname === '/my' || window.location.pathname === '/my/'

  const [menuOpen, setMenuOpen] = useState(false)
  const app = isApp()

  useEffect(() => {
    if (isCallback || isPublic || isSim || isMy) return
    if (isApp()) {
      // 10 Dec 2026: the owner / front desk Android app: no sign-in, the app's key says who this is.
      get<Me>('/api/me').then((m) => { setMe(m); setState('ready') }).catch((e) => {
        setErr(e instanceof ApiError && e.status === 401 ? (e as Error).message
          : `${(e as Error).message} Check the internet connection and open the app again.`)
        setState('error')
      })
      return
    }
    accessToken().then(async (t) => {
      if (!t) return setState('anon')
      try {
        setMe(await get<Me>('/api/me'))
        setState('ready')
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          await clearSignIn()
          return setState('anon')
        }
        setErr((e as Error).message)
        setState('error')
      }
    })
  }, [isCallback, isPublic, isSim, isMy])

  if (isPublic) return <PublicBooking />
  if (isSim) return <WhatsAppSimulator />
  if (isMy) return <MyBookings />
  if (isCallback) return <Routes><Route path="/callback" element={<Callback />} /></Routes>
  if (state === 'loading') return <div className="center-screen"><div className="login-card">Loading…</div></div>
  if (state === 'anon') return <Login />
  if (state === 'error' || !me) return <div className="banner bad" data-testid="api-error">{app ? '' : 'Cannot reach the API: '}{err}</div>
  const home = me.menus.some((m) => m.path === '/') ? null : me.menus[0]?.path

  return (
    <MeContext.Provider value={me}>
      <div className="shell">
        {menuOpen && <div className="menu-backdrop" onClick={() => setMenuOpen(false)} />}
        <nav className={`sidebar${menuOpen ? ' open' : ''}`} data-testid="sidebar" onClick={(e) => { if ((e.target as HTMLElement).closest('a')) setMenuOpen(false) }}>
          <div className="brand">
            <span data-testid="brand-name">{brand?.property_name ?? 'Lakshmi Resort'}</span><small>Booking Management · Version 1.11.2</small>
          </div>
          {/* CR-2: the menus come from the server's menu registry and the administrator's per-user access. */}
          {me.menus.map((m, i) => (
            <Fragment key={m.code}>
              {m.group && m.group !== me.menus[i - 1]?.group && <div className="nav-group">{m.group}</div>}
              <NavLink to={m.path} end={m.path === '/'}>
                {m.label}{m.code === 'whatsapp' && <> <WaBadge /></>}
              </NavLink>
            </Fragment>
          ))}
        </nav>
        <div className="main">
          <div className="topbar">
            <button className="secondary menu-btn" data-testid="menu-btn" onClick={() => setMenuOpen(!menuOpen)}>☰ Menu</button>
            <div className="who" data-testid="who">
              {me.display_name}
              <small>{app ? (appType() === 'OWNER' ? 'Owner app' : 'Front desk app') : me.roles.join(', ')}</small>
            </div>
            {!app && me.local_sign_in && <ChangePassword />}
            {!app && (
              <button className="secondary" data-testid="sign-out" onClick={() => signOut()}>
                Sign out
              </button>
            )}
          </div>
          <MenuGuard me={me}>
          <Routes>
            <Route path="/" element={home ? <Navigate to={home} replace /> : <Dashboard />} />
            <Route path="/house-rules" element={<HouseRules />} />
            <Route path="/occupancy" element={<Occupancy />} />
            <Route path="/availability" element={<Availability />} />
            <Route path="/new-booking" element={<NewBooking />} />
            <Route path="/bookings" element={<BookingList />} />
            <Route path="/bookings/:reference" element={<BookingDetail />} />
            <Route path="/date-blocks" element={<DateBlocks />} />
            <Route path="/admin/pricing" element={<Pricing />} />
            <Route path="/admin/configuration" element={<Configuration />} />
            <Route path="/admin/terms" element={<Terms />} />
            <Route path="/admin/access" element={<Access />} />
            <Route path="/admin/audit" element={<Audit />} />
            <Route path="/admin/sms-outbox" element={<SmsOutbox />} />
            <Route path="/admin/refunds" element={<RefundApprovals />} />
            <Route path="/admin/cancellation-policy" element={<PoliciesPage />} />
            <Route path="/requests" element={<RequestsPage />} />
            <Route path="/front-desk" element={<FrontDesk />} />
            <Route path="/bookings/:reference/check-in" element={<CheckIn />} />
            <Route path="/enquiries" element={<Enquiries />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/kitchen-sheet" element={<KitchenSheet />} />
            <Route path="/admin/food" element={<FoodAdmin />} />
            <Route path="/whatsapp" element={<WhatsAppInbox />} />
            <Route path="/admin/chatbot" element={<ChatbotAdmin />} />
            <Route path="/admin/discounts" element={<DiscountsAdmin />} />
            <Route path="/admin/privacy" element={<PrivacyAdmin />} />
            <Route path="/admin/health" element={<SystemHealth />} />
            <Route path="/payment-links" element={<PaymentLinks />} />
            <Route path="/offline-payments" element={<OfflineQueue />} />
            <Route path="/reconciliation" element={<Reconciliation />} />
            <Route path="/accounts" element={<Accounts />} />
            <Route path="/expenses" element={<Expenses />} />
            <Route path="/documents/:id/print" element={<DocumentPrint />} />
            <Route path="/bookings/:reference/receipts/:paymentId" element={<ReceiptView />} />
          </Routes>
          </MenuGuard>
        </div>
      </div>
    </MeContext.Provider>
  )
}
