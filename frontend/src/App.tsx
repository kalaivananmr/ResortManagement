import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { ApiError, appType, get, isApp } from './api'
import { currentUser, signIn, signOut, userManager } from './auth'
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
  return (
    <div className="center-screen">
      <div className="login-card">
        <h1 data-testid="login-name">{brand?.property_name ?? 'Lakshmi Resort'}</h1>
        <p className="subtitle">Staff &amp; Admin Portal</p>
        <p style={{ fontSize: '.9rem', color: 'var(--muted)' }}>
          Sign in with your resort account. Staff and administrators must complete multi-factor
          authentication (authenticator app code).
        </p>
        <button data-testid="sign-in" onClick={() => signIn()} style={{ width: '100%', marginTop: 12 }}>
          Sign in
        </button>
        <p style={{ marginTop: 18, fontSize: '.9rem' }}>
          Guest? <a href="/book" data-testid="book-link">Book the whole {(brand?.property_type ?? 'villa').toLowerCase()}</a> (no account needed).
        </p>
      </div>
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
    currentUser().then(async (u) => {
      if (!u) return setState('anon')
      try {
        setMe(await get<Me>('/api/me'))
        setState('ready')
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          await userManager.removeUser()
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
            <span data-testid="brand-name">{brand?.property_name ?? 'Lakshmi Resort'}</span><small>Booking Management · Version 1.4</small>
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
