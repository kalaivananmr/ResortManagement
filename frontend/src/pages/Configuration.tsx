import { useEffect, useState } from 'react'
import { ApiError, send } from '../api'
import { ErrorPanel, Page, useApi } from '../ui'
import RoomsVilla from './RoomsVilla'
import BookingSources from './BookingSources'
import { applyBrand, contrastWithWhite, DEFAULT_BRAND, hexToRgb, rememberBrand, rgbToHex, type Rgb } from '../theme'

type Kind = 'int' | 'money' | 'time' | 'bool' | 'select' | 'text'
type F = { key: string; label: string; kind: Kind; options?: string[]; help?: string; required?: boolean; decision?: string }

const SECTIONS: { title: string; fields: F[] }[] = [
  {
    title: 'Occupancy and guests (A4)',
    fields: [
      { key: 'max_total_guests', label: 'Maximum total guests', kind: 'int', required: true },
      { key: 'max_adults', label: 'Maximum adults', kind: 'int' },
      { key: 'max_children', label: 'Maximum children', kind: 'int' },
      { key: 'min_total_guests', label: 'Minimum total guests', kind: 'int' },
      { key: 'standard_guest_count', label: 'Whole-resort standard occupancy', kind: 'int', help: 'Guests included in the whole-villa rent. Extra guests above this pay the extra-guest charge' },
      { key: 'child_max_age', label: 'Child maximum age (years)', kind: 'int', required: true, help: 'Age ≤ this is a child; older is an adult' },
    ],
  },
  {
    title: 'Check-in, check-out and holds (A2)',
    fields: [
      { key: 'check_in_time', label: 'Check-in time', kind: 'time', required: true },
      { key: 'check_out_time', label: 'Check-out time', kind: 'time', required: true },
      { key: 'hold_duration_minutes', label: 'Self-service hold (minutes)', kind: 'int', required: true },
      { key: 'max_active_holds_per_customer', label: 'Max active holds per customer', kind: 'int', required: true },
    ],
  },
  {
    title: 'Corporate package (day outing, whole villa)',
    fields: [
      { key: 'corporate_enabled', label: 'Offer the corporate package', kind: 'bool', help: 'Shown on the booking pages as "Corporate day outing". Needs every value below and a tax rule (Villa & pricing > Taxes; CORPORATE, or ALL)' },
      { key: 'corporate_rate_per_person', label: 'Rate per person for the day, food included (₹)', kind: 'money', help: 'Agreed 8 Dec 2026: ₹1,800. Taxes are added on top' },
      { key: 'corporate_min_persons', label: 'Minimum persons per day', kind: 'int' },
      { key: 'corporate_max_persons', label: 'Maximum persons per day', kind: 'int' },
      { key: 'corporate_check_in_time', label: 'Corporate check-in time', kind: 'time', help: 'Same day as check-out (no overnight stay)' },
      { key: 'corporate_check_out_time', label: 'Corporate check-out time', kind: 'time' },
      { key: 'corporate_alcohol_policy', label: 'Alcohol', kind: 'select', options: ['OUTSIDE_ALLOWED', 'NOT_PERMITTED'], help: 'OUTSIDE_ALLOWED = guests may bring their own; NOT_PERMITTED = no alcohol. Shown in the corporate terms ({{corporate_alcohol_rule}})' },
    ],
  },
  {
    title: 'Stay and booking-window rules (A5.8)',
    fields: [
      { key: 'min_nights', label: 'Minimum nights', kind: 'int' },
      { key: 'max_nights', label: 'Maximum nights', kind: 'int' },
      { key: 'max_advance_booking_days', label: 'Book up to (days ahead)', kind: 'int' },
      { key: 'same_day_booking_cutoff', label: 'Same-day booking cut-off', kind: 'time' },
    ],
  },
  {
    title: 'Payments (A6)',
    fields: [
      { key: 'advance_type', label: 'Advance type', kind: 'select', options: ['FLAT', 'PERCENT'], required: true, help: 'FLAT = a fixed ₹ amount; PERCENT = a share of the total payable' },
      { key: 'advance_amount', label: 'Advance value (₹ if flat, % if percent; non-refundable)', kind: 'money', required: true, help: 'e.g. 1000 with FLAT, or 50 with PERCENT for half the total' },
      { key: 'payment_link_validity_minutes', label: 'Payment link validity (minutes)', kind: 'int', help: 'Allowed 15 – 1440 (1 day)' },
      { key: 'balance_deadline_type', label: 'Balance due', kind: 'select', options: ['HOURS_BEFORE_CHECKIN', 'DAYS_BEFORE_CHECKIN', 'AT_CHECK_OUT', 'IMMEDIATE'], help: 'Decided (item 3): before check-in or at check-out; unpaid = pending bill' },
      { key: 'balance_deadline_value', label: 'Hours / days before check-in', kind: 'int' },
      { key: 'offline_balance_methods', label: 'Balance at the resort (offline)', kind: 'select', options: ['UPI_CASH', 'UPI', 'CASH'], help: 'Decided (D-26). Not set = not accepted' },
      { key: 'rounding_rule', label: 'Money rounding rule', kind: 'select', options: ['NEAREST_10', 'NEAREST_1', 'NONE'], help: 'Decided (D-28): total rounded to the nearest ₹10' },
      { key: 'food_selection_cutoff_hours', label: 'Food selection cut-off (hours before check-in)', kind: 'int', required: true, help: 'Decided (item 7): set by the admin' },
      { key: 'food_late_change_allowed', label: 'Allow late meal changes (Administrator approval)', kind: 'bool', help: 'Decided (item 7). Off = no changes after the deadline' },
    ],
  },
  {
    title: 'Extra guests and quotes (item 9, A9.2)',
    fields: [
      { key: 'children_count_in_standard', label: 'Children use standard places', kind: 'bool', help: 'If off, every child pays the extra-child charge' },
      { key: 'free_child_max_age', label: 'Children free up to age', kind: 'int', help: 'Empty = no free age' },
      { key: 'quote_validity_minutes', label: 'Quote valid for (minutes)', kind: 'int', required: true },
    ],
  },
  {
    title: 'OTP and hold-abuse limits (A5.5, A5.10)',
    fields: [
      { key: 'otp_validity_minutes', label: 'OTP valid for (minutes)', kind: 'int', required: true },
      { key: 'otp_max_attempts', label: 'OTP attempts allowed', kind: 'int', required: true },
      { key: 'otp_requests_per_mobile_per_hour', label: 'OTP requests per number per hour', kind: 'int', required: true },
      { key: 'otp_requests_per_ip_per_hour', label: 'OTP requests per network per hour', kind: 'int', required: true },
      { key: 'holds_per_customer_per_day', label: 'Holds per customer per 24 h', kind: 'int', help: 'Empty = no limit' },
      { key: 'holds_per_ip_per_hour', label: 'Holds per network per hour', kind: 'int', help: 'Empty = no limit' },
    ],
  },
  {
    title: 'Front desk (D-20, D-21, D-22, D-23)',
    fields: [
      { key: 'early_checkin_charge', label: 'Early check-in charge (₹)', kind: 'money', help: 'Empty = not offered; only when the villa is free the night before' },
      { key: 'late_checkout_charge', label: 'Late check-out charge (₹)', kind: 'money', help: 'Empty = not offered; only when the villa is free the night after' },
      { key: 'gst_enabled', label: 'Charge GST', kind: 'bool', help: 'Off = no GST on new quotes and bookings (stay, extra guests, meals, corporate package, service charges); their invoices are plain invoices without GSTIN. Bookings already made keep their GST. The tax rules under Villa & pricing stay for when GST is switched on again' },
      { key: 'service_charges_taxable', label: 'Charge GST on service charges', kind: 'bool', help: 'Date-change fee, early/late charges; uses tax rules for SERVICE' },
      { key: 'security_deposit_amount', label: 'Security deposit (₹)', kind: 'money', help: 'Empty = no deposit' },
      { key: 'id_copy_retention_days', label: 'Keep ID copies for (days)', kind: 'int', help: 'Empty = ID copies are not stored' },
      { key: 'late_arrival_alert_hours', label: 'Late-arrival reminder after (hours past check-in time)', kind: 'int', required: true },
    ],
  },
  {
    title: 'Privacy and discounts (D-38, D-34)',
    fields: [
      { key: 'personal_data_retention_years', label: 'Keep personal data for (years)', kind: 'int', help: 'Guest records are kept (8 Dec 2026): nothing is anonymised automatically. Used only when you press Run now under Privacy requests' },
      { key: 'personal_data_retention_months', label: '… and months (0 – 11)', kind: 'int' },
      { key: 'manual_discount_max_percent', label: 'Staff manual discount: maximum %', kind: 'money', help: 'Decided (D-34): set by the admin. Empty = staff cannot give manual discounts' },
    ],
  },
  {
    title: 'WhatsApp chatbot (D-35)',
    fields: [
      { key: 'staff_hours_start', label: 'Staff available from', kind: 'time', required: true, help: 'Decided (D-35): 10 AM' },
      { key: 'staff_hours_end', label: 'Staff available until', kind: 'time', required: true, help: 'Decided (D-35): 6 PM. Outside these hours the chatbot says when staff are back' },
      { key: 'chatbot_enabled', label: 'Chatbot answers WhatsApp messages', kind: 'bool', help: 'Off = every message goes straight to staff' },
      { key: 'chatbot_unanswered_limit', label: 'Hand over after this many messages not understood', kind: 'int', required: true, help: '1 – 5' },
    ],
  },
  {
    title: 'Date change (A5.6, Administrator only)',
    fields: [
      { key: 'max_date_changes', label: 'Maximum date changes', kind: 'int', help: 'Empty = date changes disabled' },
      { key: 'date_change_cutoff_hours', label: 'Change cut-off (hours before check-in)', kind: 'int', help: 'Empty = no cut-off' },
      { key: 'date_change_fee_type', label: 'Change fee type', kind: 'select', options: ['NONE', 'FIXED', 'PERCENT'], required: true },
      { key: 'date_change_fee_value', label: 'Change fee value', kind: 'money', required: true },
      { key: 'refund_lower_date_change_cost', label: 'Refund a lower cost', kind: 'bool' },
      { key: 'resort_cancel_refund_percent', label: 'Refund % when the resort cancels a fully paid booking', kind: 'money', required: true, help: 'D-18: advance-only bookings get no refund' },
      { key: 'date_change_horizon_value', label: 'Horizon (from the booking date)', kind: 'int' },
      { key: 'date_change_horizon_unit', label: 'Horizon unit', kind: 'select', options: ['WEEKS', 'MONTHS'] },
      { key: 'date_change_rate_basis', label: 'Rate basis', kind: 'select', options: ['ORIGINAL_RATE_CARD', 'ORIGINAL_AVERAGE'], required: true },
    ],
  },
  {
    title: 'House-rules values (A5.12)',
    fields: [
      { key: 'visitor_hours_start', label: 'Visitor hours start', kind: 'time' },
      { key: 'visitor_hours_end', label: 'Visitor hours end', kind: 'time' },
      { key: 'quiet_hours_start', label: 'Quiet hours start', kind: 'time' },
      { key: 'quiet_hours_end', label: 'Quiet hours end', kind: 'time' },
      { key: 'pool_hours_start', label: 'Pool hours start', kind: 'time' },
      { key: 'pool_hours_end', label: 'Pool hours end', kind: 'time' },
      { key: 'pool_child_supervision_age', label: 'Pool supervision age', kind: 'int' },
      { key: 'smoking_cleaning_fee', label: 'Smoking cleaning fee (₹)', kind: 'money' },
      { key: 'outside_alcohol_policy', label: 'Outside alcohol', kind: 'select', options: ['PRIVATE_ROOMS_ONLY', 'NOT_PERMITTED'] },
      { key: 'pet_policy', label: 'Pets', kind: 'select', options: ['NOT_PERMITTED', 'PET_FRIENDLY_ROOMS'] },
    ],
  },
]
const ALL = SECTIONS.flatMap((s) => s.fields)

type Cfg = Record<string, unknown> & { id: number; effective_from: string; effective_to: string | null }
type Resp = { current_id: number; versions: Cfg[] }

const toForm = (c: Cfg) =>
  Object.fromEntries(
    ALL.map((f) => {
      const v = c[f.key]
      if (v === null || v === undefined) return [f.key, f.kind === 'bool' ? false : '']
      if (f.kind === 'time') return [f.key, String(v).slice(0, 5)]
      return [f.key, f.kind === 'bool' ? Boolean(v) : String(v)]
    }),
  ) as Record<string, string | boolean>

const toBody = (form: Record<string, string | boolean>) =>
  Object.fromEntries(
    ALL.map((f) => {
      const v = form[f.key]
      if (f.kind === 'bool') return [f.key, Boolean(v)]
      if (v === '' || v === undefined) return [f.key, null]
      if (f.kind === 'int') return [f.key, Number(v)]
      if (f.kind === 'money') return [f.key, String(v)]
      return [f.key, v]
    }),
  )

export default function Configuration() {
  const { data, error, reload } = useApi<Resp>('/api/admin/configuration')
  const [form, setForm] = useState<Record<string, string | boolean>>({})
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [newFrom, setNewFrom] = useState('')
  const [closePrev, setClosePrev] = useState(true)
  const current = data?.versions.find((v) => v.id === data.current_id)

  useEffect(() => {
    if (current) setForm(toForm(current))
  }, [current?.id, data]) // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <Page title="Resort configuration"><ErrorPanel error={error} /></Page>
  if (!data || !current) return null

  const save = async () => {
    setMsg(null)
    try {
      await send('PUT', `/api/admin/configuration/${current.id}`, toBody(form))
      setMsg({ ok: true, text: 'Configuration saved. The change is recorded in the audit log.' })
      reload()
    } catch (e) {
      setMsg({ ok: false, text: (e as ApiError).message })
    }
  }
  const createVersion = async () => {
    setMsg(null)
    try {
      const v = await send<Cfg>('POST', '/api/admin/configuration', {
        effective_from: newFrom,
        close_previous: closePrev,
        values: toBody(form),
      })
      setMsg({ ok: true, text: `Version #${v.id} created, effective from ${v.effective_from}.` })
      reload()
    } catch (e) {
      setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` })
    }
  }

  return (
    <Page
      title="Resort configuration"
      subtitle={`Editing version #${current.id} (effective from ${current.effective_from}${current.effective_to ? ` to ${current.effective_to}` : ''}). Fields shaded yellow wait for a business decision.`}
    >
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="config-message">{msg.text}</div>}
      <div className="panel">
        {SECTIONS.map((s) => (
          <div key={s.title}>
            <h3>{s.title}</h3>
            <div className="grid">
              {s.fields.map((f) => (
                <label className="field" key={f.key}>
                  <span className="lbl">{f.label}{f.required ? ' *' : ''}</span>
                  {f.kind === 'select' ? (
                    <select id={f.key} data-testid={`cfg-${f.key}`} className={f.decision && !form[f.key] ? 'pending' : ''}
                      value={String(form[f.key] ?? '')} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}>
                      {!f.required && <option value="">— not set —</option>}
                      {f.options!.map((o) => <option key={o} value={o}>{o}</option>)}
                    </select>
                  ) : f.kind === 'bool' ? (
                    <input type="checkbox" id={f.key} data-testid={`cfg-${f.key}`} checked={Boolean(form[f.key])}
                      onChange={(e) => setForm({ ...form, [f.key]: e.target.checked })} style={{ width: 20 }} />
                  ) : (
                    <input id={f.key} data-testid={`cfg-${f.key}`}
                      type={f.kind === 'time' ? 'time' : f.kind === 'text' ? 'text' : 'number'}
                      step={f.kind === 'money' ? '0.01' : '1'}
                      className={f.decision && !form[f.key] ? 'pending' : ''}
                      value={String(form[f.key] ?? '')} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                  )}
                  {(f.help || f.decision) && <small>{f.decision ? `Pending decision: ${f.decision}. ` : ''}{f.help ?? ''}</small>}
                </label>
              ))}
            </div>
          </div>
        ))}
        <div className="row" style={{ marginTop: 20 }}>
          <button data-testid="save-config" onClick={save}>Save changes to version #{current.id}</button>
          <button className="secondary" onClick={() => setForm(toForm(current))}>Discard edits</button>
        </div>
      </div>

      <RoomsVilla />
      <BrandColour />
      <PropertyDetails />
      <AccountCategories />
      <div className="panel">
        <h2>Effective-dated versions</h2>
        <table data-testid="config-versions">
          <thead><tr><th>#</th><th>Effective from</th><th>Effective to</th><th>Max guests</th><th>Child ≤</th><th>Link validity</th><th>Status</th></tr></thead>
          <tbody>
            {data.versions.map((v) => (
              <tr key={v.id} className={v.id === data.current_id ? 'current' : ''}>
                <td>{v.id}</td><td>{v.effective_from}</td><td>{v.effective_to ?? 'open-ended'}</td>
                <td>{String(v.max_total_guests)}</td><td>{String(v.child_max_age)}</td>
                <td>{v.payment_link_validity_minutes ? `${v.payment_link_validity_minutes} min` : 'links off'}</td>
                <td>{v.id === data.current_id ? <span className="badge brand">In effect</span> : v.effective_from > current.effective_from ? 'Future' : 'Past'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <h3>Create a new version from the values above</h3>
        <div className="row">
          <label className="field">
            <span className="lbl">Effective from</span>
            <input type="date" data-testid="new-version-from" value={newFrom} onChange={(e) => setNewFrom(e.target.value)} />
          </label>
          <label className="row" style={{ marginTop: 18 }}>
            <input type="checkbox" data-testid="close-previous" checked={closePrev} onChange={(e) => setClosePrev(e.target.checked)} />
            Close the previous period the day before
          </label>
          <button data-testid="create-version" disabled={!newFrom} onClick={createVersion} style={{ marginTop: 18 }}>Create version</button>
        </div>
      </div>
      <BookingSources />
    </Page>
  )
}

type Cat = { id: number; kind: string; code: string; label: string; in_profit: boolean; needs_note: boolean
  is_active: boolean; used: number }

/** 11 Dec 2026: the heads of expense and of other income used in Accounts and Expenses. A head can be added or
 *  deleted; one that already has entries is removed from the lists but kept for those entries (adding the same
 *  name again brings it back). */
function AccountCategories() {
  const { data, reload } = useApi<{ expense: Cat[]; income: Cat[] }>('/api/admin/configuration/account-categories')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  if (!data) return null
  const call = async (f: () => Promise<{ message?: string; label?: string }>, ok: (r: { message?: string; label?: string }) => string) => {
    setMsg(null)
    try { const r = await f(); setMsg({ ok: true, text: ok(r) }); reload() }
    catch (e) { setMsg({ ok: false, text: (e as ApiError).message }) }
  }
  const remove = (c: Cat) => {
    if (!window.confirm(c.used ? `Remove ${c.label}? Its ${c.used} entries keep it; it will not be offered for new entries.` : `Delete ${c.label}?`)) return
    call(() => send('DELETE', `/api/admin/configuration/account-categories/${c.id}`, undefined), (r) => r.message ?? 'Removed.')
  }
  const add = (body: { kind: string; label: string; in_profit: boolean; needs_note: boolean }) =>
    call(() => send('POST', '/api/admin/configuration/account-categories', body), (r) => `${r.label} added.`)
  return (
    <div className="panel" data-testid="account-categories">
      <h3>Account categories</h3>
      <p className="subtitle">The heads for expenses and for other income, used in Accounts and Expenses. Money from guests' bookings is counted automatically and needs no head.</p>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="cat-message">{msg.text}</div>}
      <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', alignItems: 'start' }}>
        <CatList kind="EXPENSE" title="Expense heads" rows={data.expense} onAdd={add} onRemove={remove} />
        <CatList kind="INCOME" title="Other income heads" rows={data.income} onAdd={add} onRemove={remove} />
      </div>
    </div>
  )
}

function CatList({ kind, title, rows, onAdd, onRemove }: { kind: string; title: string; rows: Cat[]
  onAdd: (b: { kind: string; label: string; in_profit: boolean; needs_note: boolean }) => void; onRemove: (c: Cat) => void }) {
  const [label, setLabel] = useState('')
  const [notInProfit, setNotInProfit] = useState(false)
  const [needsNote, setNeedsNote] = useState(false)
  const k = kind.toLowerCase()
  const active = rows.filter((c) => c.is_active)
  return (
    <div data-testid={`cat-${k}`}>
      <h4>{title}</h4>
      <table className="compact">
        <thead><tr><th>Head</th><th>Entries</th><th /></tr></thead>
        <tbody>
          {active.map((c) => (
            <tr key={c.id} data-testid={`cat-${k}-${c.code}`}>
              <td>{c.label}{!c.in_profit && <small> (not in profit)</small>}{c.needs_note && <small> · note needed</small>}</td>
              <td>{c.used}</td>
              <td><button className="secondary" data-testid={`cat-del-${k}-${c.code}`} disabled={active.length <= 1} onClick={() => onRemove(c)}>Delete</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.some((c) => !c.is_active) && (
        <small className="subtitle">Removed, kept for old entries: {rows.filter((c) => !c.is_active).map((c) => c.label).join(', ')}. Add the same name to bring one back.</small>
      )}
      <div className="row" style={{ marginTop: 8, alignItems: 'flex-end' }}>
        <label className="field" style={{ flex: 1 }}><span className="lbl">New head</span>
          <input data-testid={`cat-new-${k}`} maxLength={60} value={label} onChange={(e) => setLabel(e.target.value)}
            placeholder={kind === 'EXPENSE' ? 'e.g. Diesel, Internet' : 'e.g. Hall rent, Coconut sale'} /></label>
        <button data-testid={`cat-add-${k}`} disabled={!label.trim()} onClick={() => {
          onAdd({ kind, label: label.trim(), in_profit: !notInProfit, needs_note: needsNote })
          setLabel(''); setNotInProfit(false); setNeedsNote(false)
        }}>Add</button>
      </div>
      <div className="row" style={{ marginTop: 6, gap: 16 }}>
        {kind === 'EXPENSE' && <label className="row"><input type="checkbox" data-testid={`cat-capital-${k}`} checked={notInProfit} onChange={(e) => setNotInProfit(e.target.checked)} /> Not counted in profit (asset purchase)</label>}
        <label className="row"><input type="checkbox" data-testid={`cat-note-${k}`} checked={needsNote} onChange={(e) => setNeedsNote(e.target.checked)} /> Needs a note</label>
      </div>
    </div>
  )
}

type Upi = { upi_id: string; label: string | null }
type ResortMaster = { name: string; timezone: string; legal_name: string | null; gstin: string | null; billing_address: string | null
  state_name: string | null; invoice_prefix: string; upi_ids: Upi[]; property_type: string; payment_check_mobile: string | null }
const MAX_UPI = 9

/** CR-3 (1 Dec 2026): property name, address, GST and up to 9 UPI IDs. D-27: GST details print on tax invoices;
 *  the UPI IDs are shown to guests who pay the balance at the resort. */
function PropertyDetails() {
  const { data, reload } = useApi<ResortMaster>('/api/admin/resort')
  const [f, setF] = useState<ResortMaster | null>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  useEffect(() => { if (data) setF({ ...data, upi_ids: data.upi_ids ?? [] }) }, [data])
  if (!f) return null
  const field = (k: keyof ResortMaster, label: string, help?: string) => (
    <label className="field" key={k}><span className="lbl">{label}</span>
      <input data-testid={`biz-${k}`} value={(f[k] as string | null) ?? ''} onChange={(e) => setF({ ...f, [k]: e.target.value || null })} />{help && <small>{help}</small>}</label>
  )
  const setUpi = (i: number, p: Partial<Upi>) => setF({ ...f, upi_ids: f.upi_ids.map((u, j) => (j === i ? { ...u, ...p } : u)) })
  return (
    <div className="panel" data-testid="property-details">
      <h3>Property details</h3>
      <p className="subtitle">The name and address are shown to guests and printed on tax invoices with the GST details. The UPI IDs are shown to guests who pay at the resort.</p>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="biz-message">{msg.text}</div>}
      <div className="grid">
        {field('name', 'Property name')}
        {field('property_type', 'Property type', 'What guests book as a whole, e.g. Villa or Resort')}
        {field('billing_address', 'Address')}
        {field('legal_name', 'Legal name (on invoices)')}
        {field('gstin', 'GSTIN', '15 characters, e.g. 33ABCDE1234F1Z5')}
        {field('state_name', 'State')}
        {field('invoice_prefix', 'Invoice number prefix', 'Up to 4 letters/digits, e.g. LR → LR/26-27/000001')}
        {field('payment_check_mobile', 'Payment check WhatsApp number', 'The resort\'s own mobile (not the WhatsApp Business number). When a guest pays the UPI QR code and sends the screenshot, this number is asked "Payment received? Yes / No"; Yes confirms the booking. Leave empty to verify only on the Offline payments page.')}
      </div>
      <h3 style={{ marginTop: 18 }}>UPI IDs <small>({f.upi_ids.length} of {MAX_UPI})</small></h3>
      <table className="compact" data-testid="upi-table">
        <thead><tr><th>#</th><th>UPI ID</th><th>Label (optional)</th><th /></tr></thead>
        <tbody>
          {f.upi_ids.map((u, i) => (
            <tr key={i}>
              <td>{i + 1}</td>
              <td><input data-testid={`upi-id-${i}`} value={u.upi_id} placeholder="name@bank" onChange={(e) => setUpi(i, { upi_id: e.target.value.trim() })} /></td>
              <td><input data-testid={`upi-label-${i}`} value={u.label ?? ''} placeholder="e.g. Main account" onChange={(e) => setUpi(i, { label: e.target.value || null })} /></td>
              <td><button className="secondary" data-testid={`upi-remove-${i}`} onClick={() => setF({ ...f, upi_ids: f.upi_ids.filter((_, j) => j !== i) })}>Remove</button></td>
            </tr>
          ))}
          {f.upi_ids.length === 0 && <tr><td colSpan={4}><small>No UPI IDs yet.</small></td></tr>}
        </tbody>
      </table>
      <div className="row" style={{ marginTop: 10 }}>
        <button className="secondary" data-testid="upi-add" disabled={f.upi_ids.length >= MAX_UPI}
          onClick={() => setF({ ...f, upi_ids: [...f.upi_ids, { upi_id: '', label: null }] })}>Add UPI ID</button>
        {f.upi_ids.length >= MAX_UPI && <small data-testid="upi-max">Up to {MAX_UPI} UPI IDs can be added.</small>}
      </div>
      <button style={{ marginTop: 14 }} data-testid="biz-save" onClick={async () => {
        setMsg(null)
        try {
          await send('PUT', '/api/admin/resort', { ...f, upi_ids: f.upi_ids.filter((u) => u.upi_id), payment_check_mobile: f.payment_check_mobile ?? '' })
          setMsg({ ok: true, text: 'Property details saved.' }); reload()
        } catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }) }
      }}>Save property details</button>
    </div>
  )
}

const SWATCHES = ['#1d5c55', '#0f766e', '#1e5a8a', '#2f4b9a', '#5b3e96', '#8e2f5a', '#a4372a', '#9a5b12', '#3f6212', '#374151']

/** The application's main colour, picked like the Windows colour dialog: a colour field, Red/Green/Blue
 *  0–255 or a hex code. The page previews it at once; Save makes it the colour for every user. */
function BrandColour() {
  const { data, reload } = useApi<{ brand_color: string }>('/api/branding')
  const saved = data?.brand_color ?? DEFAULT_BRAND
  const [rgb, setRgb] = useState<Rgb | null>(null)
  const [hexText, setHexText] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  useEffect(() => { if (data) { setRgb(hexToRgb(data.brand_color)); setHexText(data.brand_color) } }, [data])
  // Leaving the page without saving puts the saved colour back.
  useEffect(() => () => applyBrand(localStorage.getItem('brand_color') ?? DEFAULT_BRAND), [])
  if (!rgb) return null
  const hex = rgbToHex(rgb)
  const pick = (c: Rgb) => { setRgb(c); setHexText(rgbToHex(c)); applyBrand(rgbToHex(c)); setMsg(null) }
  const channel = (k: keyof Rgb, label: string) => (
    <label key={k}><span>{label}</span>
      <input type="number" min={0} max={255} data-testid={`brand-${k}`} value={rgb[k]}
        onChange={(e) => pick({ ...rgb, [k]: Math.max(0, Math.min(255, Number(e.target.value) || 0)) })} /></label>
  )
  return (
    <div className="panel">
      <h3>Application colour</h3>
      <p className="subtitle" style={{ marginTop: 0 }}>Used for the menu bar, buttons, links and headings on every page, including the
        login and guest booking pages. Other users see the new colour the next time they open or refresh the app.</p>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="brand-message">{msg.text}</div>}
      <div className="colour-picker">
        <section>
          <div className="cp-title">Colours</div>
          <input type="color" className="cp-field" data-testid="brand-picker" value={hex} aria-label="Colour field"
            onChange={(e) => pick(hexToRgb(e.target.value)!)} />
          <small>Click the box to open the colour field</small>
        </section>
        <section>
          <div className="cp-title">Colour model: RGB</div>
          <div className="cp-values">
            {channel('r', 'Red')}{channel('g', 'Green')}{channel('b', 'Blue')}
            <label><span>Hex</span>
              <input data-testid="brand-hex" value={hexText} maxLength={7}
                onChange={(e) => {
                  setHexText(e.target.value)
                  const c = hexToRgb(e.target.value)
                  if (c) { setRgb(c); applyBrand(rgbToHex(c)); setMsg(null) }
                }} /></label>
          </div>
        </section>
        <section>
          <div className="cp-title">Standard</div>
          <div className="cp-swatches">
            {SWATCHES.map((c) => <button key={c} title={c} aria-label={c} className={c === hex ? 'on' : ''}
              style={{ background: c }} onClick={() => pick(hexToRgb(c)!)} />)}
          </div>
          <div className="cp-compare">
            <div><small>New</small><span data-testid="brand-new" style={{ background: hex }} /></div>
            <div><small>Current</small><span data-testid="brand-current" style={{ background: saved }} /></div>
          </div>
        </section>
      </div>
      {contrastWithWhite(hex) < 4.5 && <div className="banner warn" style={{ marginTop: 16 }} data-testid="brand-contrast">
        This colour is light: links and headings in it will be hard to read on a white background. A darker shade is recommended.</div>}
      <div className="row" style={{ marginTop: 12 }}>
        <button data-testid="brand-save" disabled={hex === saved} onClick={async () => {
          try {
            const r = await send<{ brand_color: string }>('PUT', '/api/admin/branding', { brand_color: hex })
            rememberBrand(r.brand_color)
            setMsg({ ok: true, text: 'Application colour saved for all users.' })
            reload()
          } catch (e) { setMsg({ ok: false, text: (e as ApiError).message }) }
        }}>Save colour</button>
        <button className="secondary" disabled={hex === saved} onClick={() => pick(hexToRgb(saved)!)}>Cancel</button>
        <button className="secondary" disabled={hex === DEFAULT_BRAND} onClick={() => pick(hexToRgb(DEFAULT_BRAND)!)}>Default colour</button>
      </div>
    </div>
  )
}
