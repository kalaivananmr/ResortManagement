import { useEffect, useRef, useState } from 'react'
import { NavLink, Route, Routes } from 'react-router-dom'
import { ApiError, get } from './api'
import { currentUser, signIn, signOut, userManager } from './auth'
import { MeContext, can, type Me , useApi } from './ui'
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
  return (
    <div className="center-screen">
      <div className="login-card">
        <h1>Lakshmi Resort</h1>
        <p className="subtitle">Staff &amp; Admin Portal</p>
        <p style={{ fontSize: '.9rem', color: '#5f6b6a' }}>
          Sign in with your resort account. Staff and administrators must complete multi-factor
          authentication (authenticator app code).
        </p>
        <button data-testid="sign-in" onClick={() => signIn()} style={{ width: '100%', marginTop: 12 }}>
          Sign in
        </button>
        <p style={{ marginTop: 18, fontSize: '.9rem' }}>
          Guest? <a href="/book" data-testid="book-link">Book a room or the whole resort</a> (no account needed).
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

export default function App() {
  const [me, setMe] = useState<Me | null>(null)
  const [state, setState] = useState<'loading' | 'anon' | 'ready' | 'error'>('loading')
  const [err, setErr] = useState('')
  const isCallback = window.location.pathname === '/callback'
  // Public guest booking page only; staff pages such as /bookings must not match.
  const isPublic = window.location.pathname === '/book' || window.location.pathname === '/book/'
  const isSim = window.location.pathname === '/wa-sim'
  const isMy = window.location.pathname === '/my' || window.location.pathname === '/my/'

  useEffect(() => {
    if (isCallback || isPublic || isSim || isMy) return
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
  if (state === 'error' || !me) return <div className="banner bad">Cannot reach the API: {err}</div>

  const admin = me.roles.includes('ADMIN')
  return (
    <MeContext.Provider value={me}>
      <div className="shell">
        <nav className="sidebar">
          <div className="brand">
            Lakshmi Resort<small>Booking Management · Phase 8</small>
          </div>
          <NavLink to="/" end>Dashboard</NavLink>
          <NavLink to="/house-rules">House rules</NavLink>
          {can(me, 'occupancy.check') && <NavLink to="/occupancy">Occupancy &amp; ages</NavLink>}
          {can(me, 'booking.view_all') && (
            <>
              <div className="nav-group">Bookings</div>
              {can(me, 'booking.check_in_out') && <NavLink to="/front-desk">Front desk</NavLink>}
              {can(me, 'enquiry.manage') && <NavLink to="/enquiries">Enquiries</NavLink>}
              {can(me, 'enquiry.manage') && <NavLink to="/whatsapp">WhatsApp inbox <WaBadge /></NavLink>}
              <NavLink to="/availability">Availability</NavLink>
              {can(me, 'booking.create_on_behalf') && <NavLink to="/new-booking">New phone booking</NavLink>}
              <NavLink to="/bookings">Bookings &amp; holds</NavLink>
              <NavLink to="/requests">Guest requests</NavLink>
              {can(me, 'date_block.manage') && <NavLink to="/date-blocks">Date blocks</NavLink>}
              <div className="nav-group">Payments</div>
              {can(me, 'payment_link.manage') && <NavLink to="/payment-links">Payment links</NavLink>}
              {can(me, 'payment.verify_offline') && <NavLink to="/offline-payments">Offline payments</NavLink>}
              {can(me, 'finance.reconcile') && <NavLink to="/reconciliation">Reconciliation</NavLink>}
              {can(me, 'reports.view') && <NavLink to="/reports">Reports</NavLink>}
              {can(me, 'reports.view') && <NavLink to="/kitchen-sheet">Kitchen meal sheet</NavLink>}
            </>
          )}
          {admin && (
            <>
              <div className="nav-group">Administration</div>
              <NavLink to="/admin/configuration">Resort configuration</NavLink>
              <NavLink to="/admin/pricing">Rooms &amp; pricing</NavLink>
              <NavLink to="/admin/food">Food menu</NavLink>
              <NavLink to="/admin/chatbot">Chatbot &amp; messages</NavLink>
              <NavLink to="/admin/discounts">Discounts</NavLink>
              <NavLink to="/admin/privacy">Privacy &amp; retention</NavLink>
              <NavLink to="/admin/health">System health</NavLink>
              <NavLink to="/admin/cancellation-policy">Cancellation policy</NavLink>
              <NavLink to="/admin/terms">Terms &amp; house rules</NavLink>
              <NavLink to="/admin/access">Users, roles &amp; permissions</NavLink>
              <NavLink to="/admin/audit">Audit log</NavLink>
              <NavLink to="/admin/refunds">Refund approvals</NavLink>
              <NavLink to="/admin/sms-outbox">Message outbox</NavLink>
            </>
          )}
        </nav>
        <div className="main">
          <div className="topbar">
            <div className="who" data-testid="who">
              {me.display_name}
              <small>{me.roles.join(', ')}</small>
            </div>
            <button className="secondary" data-testid="sign-out" onClick={() => signOut()}>
              Sign out
            </button>
          </div>
          <Routes>
            <Route path="/" element={<Dashboard />} />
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
            <Route path="/documents/:id/print" element={<DocumentPrint />} />
            <Route path="/bookings/:reference/receipts/:paymentId" element={<ReceiptView />} />
          </Routes>
        </div>
      </div>
    </MeContext.Provider>
  )
}
