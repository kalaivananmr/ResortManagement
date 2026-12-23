// Phase 7 (A12): staff WhatsApp inbox with handover, chatbot answers and message templates (admin), and the
// WhatsApp simulator that plays the guest's phone until the resort's Meta account is connected (item 11).
import { useEffect, useRef, useState } from 'react'
import { AvailabilityPicker } from '../availability'
import { Link } from 'react-router-dom'
import { ApiError, BASE, get, send } from '../api'
import { fmtDate } from '../booking'
import { ErrorPanel, Page, fmtDateTime, inr, useApi, useBranding, useMe, useScrollIntoView } from '../ui'

type Conv = {
  id: number; mobile: string; state: string; handover_reason: string | null; handover_at: string | null; last_inbound_at: string | null
  updated_at: string; enquiry_id: number; guest: string | null; assigned_to: string | null; assigned_user_id: number | null
  enquiry_status: string | null; check_in: string | null; check_out: string | null; quoted_total: number | null
  last_message: string | null; window_open: boolean | null
}
type Msg = { id: number; direction: string; sender: string; message_type: string; message_text: string | null; delivery_status: string | null
  template_name: string | null; at: string; staff?: string | null }
type Detail = Conv & { messages: Msg[]; undelivered: { id: number; status: string; body: string; last_error: string | null }[]
  opted_in: boolean; staff_hours: string; assignments: { assigned_at: string; released_at: string | null; assignment_reason: string; assigned_to: string; assigned_by: string | null }[] }

const REASONS: Record<string, string> = {
  HUMAN_REQUESTED: 'Guest asked for a person', UNANSWERED: 'Chatbot could not answer', EXCEPTION_REQUEST: 'Discount / refund / exception',
  CANCELLATION_REQUEST: 'Cancellation request (D-30)', INTEGRATION_ERROR: 'System error', STAFF_TAKEOVER: 'Taken over by staff',
}
const STATE_LABEL: Record<string, string> = { BOT: 'With chatbot', HANDOVER_PENDING: 'Waiting for staff', WITH_STAFF: 'With staff', CLOSED: 'Closed' }
const badge = (s: string) => <span className={`badge ${s === 'HANDOVER_PENDING' ? 'bad' : s === 'WITH_STAFF' ? 'warn' : s === 'CLOSED' ? '' : 'ok'}`}>{STATE_LABEL[s] ?? s}</span>

function Bubble({ m }: { m: Msg }) {
  const out = m.direction === 'OUTBOUND'
  return (
    <div className={`bubble ${out ? 'out' : 'in'}`} data-testid={`msg-${m.sender}`}>
      <div className="who">{out ? (m.sender === 'STAFF' ? `Staff${m.staff ? ` · ${m.staff}` : ''}` : m.sender === 'BOT' ? 'Chatbot' : 'Notification') : 'Guest'}
        {m.template_name ? ` · template ${m.template_name}` : ''}</div>
      <div className="txt">{m.message_text}</div>
      <div className="meta">{fmtDateTime(m.at)}{out && m.delivery_status ? ` · ${m.delivery_status.toLowerCase()}` : ''}</div>
    </div>
  )
}

export function WhatsAppInbox() {
  const me = useMe()
  const [state, setState] = useState('')
  const list = useApi<Conv[]>(`/api/staff/whatsapp${state ? `?state=${state}` : ''}`, [state])
  const [sel, setSel] = useState<number | null>(null)
  const [d, setD] = useState<Detail | null>(null)
  const [text, setText] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const staff = useApi<{ id: number; display_name: string }[]>('/api/staff/whatsapp/staff-members')
  const [assignTo, setAssignTo] = useState('')
  const [nameEdit, setNameEdit] = useState<string | null>(null)
  const load = async (id: number) => setD(await get<Detail>(`/api/staff/whatsapp/${id}`))
  useEffect(() => { if (sel) load(sel) }, [sel])
  useEffect(() => {
    const t = setInterval(() => { list.reload(); if (sel) load(sel) }, 5000)
    return () => clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel])
  const act = async (path: string, body: unknown, ok: string) => {
    setMsg(null)
    try { setD(await send<Detail>('POST', `/api/staff/whatsapp/${sel}/${path}`, body)); setMsg({ ok: true, text: ok }); list.reload(); return true }
    catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }); return false }
  }
  const mine = d?.assigned_user_id === me.user_id
  return (
    <Page title="WhatsApp inbox" subtitle="Conversations with the chatbot and those handed over to staff (A12.2). Replies are allowed within 24 hours of the guest's last message; after that only approved templates can be sent.">
      <div className="row" style={{ marginBottom: 10 }}>
        <select data-testid="wa-filter" value={state} onChange={(e) => setState(e.target.value)}>
          <option value="">All conversations</option>{Object.entries(STATE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {list.error && <ErrorPanel error={list.error} />}
      <div className="wa-layout">
        <div className="panel wa-list" data-testid="wa-list">
          {list.data?.length === 0 && <p className="subtitle">No conversations.</p>}
          {list.data?.map((c) => (
            <button key={c.id} className={`wa-item ${sel === c.id ? 'on' : ''}`} data-testid={`wa-conv-${c.mobile}`} onClick={() => { setSel(c.id); setMsg(null); setNameEdit(null) }}>
              <div className="row" style={{ justifyContent: 'space-between' }}><strong>{c.guest ?? c.mobile}</strong>{badge(c.state)}</div>
              <small>{c.mobile}{c.handover_reason ? ` · ${REASONS[c.handover_reason] ?? c.handover_reason}` : ''}</small>
              <div className="wa-last">{c.last_message}</div>
            </button>
          ))}
        </div>
        <div className="panel wa-detail" data-testid="wa-detail">
          {!d ? <p className="subtitle">Choose a conversation.</p> : (
            <>
              {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="wa-message">{msg.text}</div>}
              <div className="row" style={{ justifyContent: 'space-between' }}>
                <div>{nameEdit === null
                  ? <h2 style={{ margin: 0 }}><span data-testid="wa-guest-name">{d.guest ?? d.mobile}</span>{' '}
                      <button className="secondary" style={{ padding: '2px 8px', fontSize: '.8rem', verticalAlign: 'middle' }} data-testid="wa-edit-name" title="Correct the name the booking is made in" onClick={() => setNameEdit(d.guest ?? '')}>Edit name</button></h2>
                  : <div className="row">
                      <input data-testid="wa-name-input" value={nameEdit} onChange={(e) => setNameEdit(e.target.value)} placeholder="Guest's full name" />
                      <button data-testid="wa-name-save" disabled={nameEdit.trim().length < 2} onClick={async () => { if (await act('name', { full_name: nameEdit.trim() }, 'Name saved: bookings are made in this name.')) setNameEdit(null) }}>Save</button>
                      <button className="secondary" onClick={() => setNameEdit(null)}>Cancel</button>
                    </div>}
                  <small>{d.mobile} · {d.opted_in ? 'opted in to WhatsApp updates' : 'no WhatsApp opt-in'}</small></div>
                <div data-testid="wa-state">{badge(d.state)}</div>
              </div>
              <div className="cards" style={{ margin: '10px 0' }}>
                <div className="card"><div className="k">Handover</div><div className="v" style={{ fontSize: '0.95rem' }} data-testid="wa-reason">{d.handover_reason ? REASONS[d.handover_reason] : '—'}</div></div>
                <div className="card"><div className="k">Assigned to</div><div className="v" style={{ fontSize: '0.95rem' }} data-testid="wa-assigned">{d.assigned_to ?? '—'}</div></div>
                <div className="card"><div className="k">Enquiry</div><div className="v" style={{ fontSize: '0.95rem' }}>{d.enquiry_status ?? '—'}{d.check_in ? ` · ${fmtDate(d.check_in)} → ${fmtDate(d.check_out!)}` : ''}{d.quoted_total ? ` · ${inr(d.quoted_total)}` : ''}</div></div>
                <div className="card"><div className="k">24-hour window</div><div className="v" style={{ fontSize: '0.95rem' }} data-testid="wa-window">{d.window_open ? 'Open' : 'Closed'}</div></div>
              </div>
              <div className="chat" data-testid="wa-thread">{d.messages.map((m) => <Bubble key={m.id} m={m} />)}</div>
              {d.undelivered.length > 0 && <div className="banner warn">Not delivered: {d.undelivered.map((u) => `${u.status}${u.last_error ? ` (${u.last_error})` : ''}`).join('; ')}</div>}
              {d.state !== 'CLOSED' && (
                <div style={{ marginTop: 10 }}>
                  <div className="row">
                    {d.state !== 'WITH_STAFF' || !mine ? <button data-testid="wa-take" onClick={() => act('take', {}, 'Conversation taken: you can reply now.')}>Take conversation</button> : null}
                    <select data-testid="wa-assign-to" value={assignTo} onChange={(e) => setAssignTo(e.target.value)}>
                      <option value="">Assign to…</option>{staff.data?.map((u) => <option key={u.id} value={u.id}>{u.display_name}</option>)}
                    </select>
                    <button className="secondary" disabled={!assignTo} data-testid="wa-assign" onClick={() => act('assign', { user_id: Number(assignTo) }, 'Assigned.')}>Assign</button>
                    <button className="secondary" data-testid="wa-to-bot" onClick={() => act('return-to-bot', {}, 'Handed back to the chatbot.')}>Back to chatbot</button>
                    <button className="secondary" data-testid="wa-close" onClick={() => act('close', {}, 'Conversation closed.')}>Close</button>
                    <Link to={`/new-booking?enquiry=${d.enquiry_id}`} data-testid="wa-make-booking" className="btn-link">Make booking</Link>
                  </div>
                  {d.state === 'WITH_STAFF' && mine && (
                    <div className="row" style={{ marginTop: 10 }}>
                      <textarea data-testid="wa-reply-text" rows={2} style={{ flex: 1 }} value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a reply to the guest" />
                      <button data-testid="wa-send" disabled={!text.trim()} onClick={async () => { if (await act('reply', { text }, 'Reply sent.')) setText('') }}>Send</button>
                    </div>
                  )}
                </div>
              )}
              {d.assignments.length > 0 && (
                <details style={{ marginTop: 10 }}><summary>Assignment history</summary>
                  <ul>{d.assignments.map((a, i) => <li key={i}>{fmtDateTime(a.assigned_at)}: {a.assigned_to} ({a.assignment_reason}{a.assigned_by ? `, by ${a.assigned_by}` : ''}){a.released_at ? ` — released ${fmtDateTime(a.released_at)}` : ''}</li>)}</ul>
                </details>
              )}
            </>
          )}
        </div>
      </div>
    </Page>
  )
}

// ---------------------------------------------------------------- admin: approved answers and templates

type Article = { id: number; topic: string; keywords: string; approved_answer: string; is_active: boolean; sort_order: number; approved_by: string | null; updated_at: string }
type Tmpl = { id: number; event_code: string; channel: string; provider_template_name: string | null; body: string; description: string | null; is_active: boolean; updated_by: string | null }

export function ChatbotAdmin() {
  const arts = useApi<Article[]>('/api/admin/chatbot/articles')
  const tmpls = useApi<Tmpl[]>('/api/admin/notification-templates')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const ref = useScrollIntoView<HTMLDivElement>(msg?.text)
  const [edit, setEdit] = useState<Partial<Article> | null>(null)
  const [tEdit, setTEdit] = useState<Tmpl | null>(null)
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null)
    try { await fn(); setMsg({ ok: true, text: ok }); arts.reload(); tmpls.reload(); return true }
    catch (e) { setMsg({ ok: false, text: `${(e as ApiError).status}: ${(e as ApiError).message}` }); return false }
  }
  if (arts.error) return <ErrorPanel error={arts.error} />
  return (
    <Page title="Chatbot and messages" subtitle="Approved chatbot answers and message wording, changed here without a software release (A12.3, B6.12.10). Prices are never written here: the chatbot takes them from the pricing engine.">
      {msg && <div ref={ref} className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="cb-message">{msg.text}</div>}
      <div className="panel">
        <h2>Approved answers</h2>
        <p className="subtitle">The chatbot answers with the article whose keywords best match the guest's message.</p>
        <table data-testid="cb-articles">
          <thead><tr><th>Topic</th><th>Keywords</th><th>Answer</th><th>Active</th><th /></tr></thead>
          <tbody>{arts.data?.map((a) => (
            <tr key={a.id}><td>{a.topic}</td><td><small>{a.keywords}</small></td><td className="msg-body">{a.approved_answer}</td><td>{a.is_active ? 'Yes' : 'No'}</td>
              <td><button className="secondary" data-testid={`cb-edit-${a.topic}`} onClick={() => setEdit(a)}>Edit</button></td></tr>
          ))}</tbody>
        </table>
        <button style={{ marginTop: 10 }} data-testid="cb-new" onClick={() => setEdit({ topic: '', keywords: '', approved_answer: '', is_active: true, sort_order: 100 })}>New answer</button>
        {edit && (
          <div className="panel" data-testid="cb-form" style={{ marginTop: 10 }}>
            <label className="field"><span className="lbl">Topic</span><input data-testid="cb-topic" value={edit.topic} onChange={(e) => setEdit({ ...edit, topic: e.target.value })} /></label>
            <label className="field"><span className="lbl">Keywords (comma-separated)</span><input data-testid="cb-keywords" value={edit.keywords} onChange={(e) => setEdit({ ...edit, keywords: e.target.value })} /></label>
            <label className="field"><span className="lbl">Approved answer</span><textarea data-testid="cb-answer" rows={3} value={edit.approved_answer} onChange={(e) => setEdit({ ...edit, approved_answer: e.target.value })} /></label>
            <label className="row"><input type="checkbox" checked={edit.is_active} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} /> Active</label>
            <div className="row" style={{ marginTop: 8 }}>
              <button data-testid="cb-save" onClick={async () => {
                const body = { topic: edit.topic, keywords: edit.keywords, approved_answer: edit.approved_answer, is_active: edit.is_active, sort_order: edit.sort_order ?? 100 }
                if (await run(() => edit.id ? send('PUT', `/api/admin/chatbot/articles/${edit.id}`, body) : send('POST', '/api/admin/chatbot/articles', body), `Answer "${edit.topic}" saved.`)) setEdit(null)
              }}>Save answer</button>
              <button className="secondary" onClick={() => setEdit(null)}>Cancel</button>
            </div>
          </div>
        )}
      </div>
      <div className="panel">
        <h2>Message templates</h2>
        <p className="subtitle">Chatbot messages (BOT_…) and notifications. In notifications, {'{details}'} carries the booking's dates and amounts from the system; WhatsApp messages sent more than 24 hours after the guest's last message use the approved Meta template named here.</p>
        <table data-testid="cb-templates">
          <thead><tr><th>Message</th><th>Channel</th><th>Meta template</th><th>Wording</th><th /></tr></thead>
          <tbody>{tmpls.data?.map((t) => (
            <tr key={t.id}><td>{t.description ?? t.event_code}<br /><small className="mono">{t.event_code}</small></td><td>{t.channel}</td><td className="mono">{t.provider_template_name ?? '—'}</td>
              <td className="msg-body">{t.body}</td><td><button className="secondary" data-testid={`tm-edit-${t.event_code}-${t.channel}`} onClick={() => setTEdit(t)}>Edit</button></td></tr>
          ))}</tbody>
        </table>
        {tEdit && (
          <div className="panel" data-testid="tm-form" style={{ marginTop: 10 }}>
            <strong>{tEdit.description} ({tEdit.channel})</strong>
            <label className="field"><span className="lbl">Wording</span><textarea data-testid="tm-body" rows={4} value={tEdit.body} onChange={(e) => setTEdit({ ...tEdit, body: e.target.value })} /></label>
            {tEdit.channel === 'WHATSAPP' && !tEdit.event_code.startsWith('BOT_') && (
              <label className="field"><span className="lbl">Approved Meta template name</span><input data-testid="tm-meta" value={tEdit.provider_template_name ?? ''} onChange={(e) => setTEdit({ ...tEdit, provider_template_name: e.target.value || null })} /></label>
            )}
            <div className="row" style={{ marginTop: 8 }}>
              <button data-testid="tm-save" onClick={async () => {
                if (await run(() => send('PUT', `/api/admin/notification-templates/${tEdit.id}`, { body: tEdit.body, provider_template_name: tEdit.provider_template_name, is_active: tEdit.is_active }), 'Template saved.')) setTEdit(null)
              }}>Save template</button>
              <button className="secondary" onClick={() => setTEdit(null)}>Cancel</button>
            </div>
          </div>
        )}
      </div>
    </Page>
  )
}

// ---------------------------------------------------------------- simulator (public page, test environments only)

type SimMsg = { id: number; direction: string; sender: string; message_text: string | null; template_name: string | null; delivery_status: string | null; at: string; has_qr?: boolean
  message_type?: string; document?: { kind: string } | null; flow?: { cta: string; data: { min_date: string; max_date: string; max_check_out?: string } } | null; media_token?: string
  buttons?: { id: string; title: string }[] | null; proof_id?: number | null; proof_token?: string }
type FormData = { check_in: string; check_out: string; adults: string; children: string; child_ages: string }
const DOC_LABEL: Record<string, string> = { rules: 'Rules and regulations.pdf', invoice: 'Bill (invoice).pdf', house_rules: 'House rules.pdf' }

/** Links in a message open in a new tab, as WhatsApp makes them tappable. */
function linkify(t: string | null) {
  if (!t) return t
  return t.split(/(https?:\/\/[^\s)]+)/g).map((p, i) => /^https?:\/\//.test(p)
    ? <a key={i} href={p} target="_blank" rel="noreferrer" data-testid="sim-link">{p}</a> : p)
}

export function WhatsAppSimulator() {
  const brand = useBranding()
  const q = new URLSearchParams(window.location.search)
  const [mobile, setMobile] = useState(q.get('mobile') ?? '98765 00000')
  const [name, setName] = useState(q.get('name') ?? 'Test Guest')
  const [text, setText] = useState('')
  const [msgs, setMsgs] = useState<SimMsg[]>([])
  const [err, setErr] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const open = async () => {
    try { setMsgs((await send<{ messages: SimMsg[] }>('POST', '/api/sim-whatsapp/open', { mobile })).messages); setErr('') }
    catch (e) { setErr((e as ApiError).message) }
  }
  useEffect(() => { open(); const t = setInterval(open, 3000); return () => clearInterval(t) // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mobile])
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [msgs.length])
  // 12 Dec 2026: the booking form (a WhatsApp Flow on a real phone): calendars for the dates, boxes for the guests
  const [form, setForm] = useState<{ min: string; max: string; maxOut: string } | null>(null)
  const blank: FormData = { check_in: '', check_out: '', adults: '', children: '', child_ages: '' }
  const [f, setF] = useState<FormData>(blank)
  const submitForm = async () => {
    try {
      setMsgs((await send<{ messages: SimMsg[] }>('POST', '/api/sim-whatsapp/form', { mobile, name, ...f })).messages)
      setForm(null); setF(blank); setErr('')
    } catch (e) { setErr((e as ApiError).message) }
  }
  // 12 Dec 2026: a picture from the phone (the UPI payment screenshot) and the reply buttons (the payment check)
  const pic = useRef<HTMLInputElement>(null)
  const sendPicture = async (file: File | undefined) => {
    if (!file) return
    const data = await new Promise<string>((ok, bad) => {
      const r = new FileReader()
      r.onload = () => ok(String(r.result).split(',')[1] ?? ''); r.onerror = () => bad(r.error); r.readAsDataURL(file)
    })
    try {
      setMsgs((await send<{ messages: SimMsg[] }>('POST', '/api/sim-whatsapp/image', { mobile, name, data, mime_type: file.type || 'image/png', caption: text.trim() || null })).messages)
      setText(''); setErr('')
    } catch (e) { setErr((e as ApiError).message) }
    if (pic.current) pic.current.value = ''
  }
  const tapButton = async (b: { id: string; title: string }) => {
    try { setMsgs((await send<{ messages: SimMsg[] }>('POST', '/api/sim-whatsapp/button', { mobile, name, ...b })).messages); setErr('') }
    catch (e) { setErr((e as ApiError).message) }
  }
  const sendMsg = async () => {
    if (!text.trim()) return
    try { setMsgs((await send<{ messages: SimMsg[] }>('POST', '/api/sim-whatsapp/send', { mobile, name, text })).messages); setText(''); setErr('') }
    catch (e) { setErr((e as ApiError).message) }
  }
  return (
    <div className="sim-wrap">
      <div className="banner warn" style={{ maxWidth: 420 }}>WhatsApp simulator (test environment): plays the guest's phone. Messages go through the real webhook with Meta-format signed requests; nothing reaches WhatsApp.</div>
      <div className="phone" data-testid="sim-phone">
        <div className="phone-head">
          <strong>{brand?.property_name ?? ''}</strong><small>WhatsApp Business · simulator</small>
        </div>
        <div className="row phone-id">
          <input data-testid="sim-mobile" value={mobile} onChange={(e) => setMobile(e.target.value)} title="Guest's WhatsApp number" />
          <input data-testid="sim-name" value={name} onChange={(e) => setName(e.target.value)} title="Profile name" />
        </div>
        <div className="phone-chat" data-testid="sim-thread">
          {msgs.map((m) => (
            <div key={`${m.direction}${m.id}`} className={`bubble ${m.direction === 'INBOUND' ? 'mine' : 'theirs'}`} data-testid={m.direction === 'INBOUND' ? 'sim-out' : 'sim-in'}>
              {m.template_name && <div className="who">template {m.template_name}</div>}
              {m.has_qr && <img className="sim-qr" data-testid="sim-qr" src={`${BASE}/api/sim-whatsapp/media/${m.id}`} alt="UPI QR code" />}
              {m.proof_id && <img className="sim-proof" data-testid="sim-proof" src={`${BASE}/api/sim-whatsapp/proof/${m.proof_id}?t=${m.proof_token}`} alt="Payment screenshot" />}
              {m.document && (
                <a className="sim-doc" data-testid={`sim-doc-${m.document.kind}`} target="_blank" rel="noreferrer"
                  href={`${BASE}/api/sim-whatsapp/media/${m.id}?t=${m.media_token}`}>
                  <span className="sim-doc-icon">PDF</span><span>{DOC_LABEL[m.document.kind] ?? 'Document.pdf'}</span>
                </a>
              )}
              <div className="txt" style={{ whiteSpace: 'pre-line' }}>{linkify(m.message_text)}</div>
              {m.flow && (
                <button className="sim-flow-btn" data-testid="sim-form-open" onClick={() => { setF(blank); setForm({ min: m.flow!.data.min_date, max: m.flow!.data.max_date, maxOut: m.flow!.data.max_check_out ?? m.flow!.data.max_date }) }}>
                  {m.flow.cta}
                </button>
              )}
              {m.buttons && m.buttons.map((b) => (
                <button key={b.id} className="sim-flow-btn" data-testid="sim-button" onClick={() => tapButton(b)}>{b.title}</button>
              ))}
              <div className="meta">{fmtDateTime(m.at)}{m.direction === 'INBOUND' ? ' ✓✓' : ''}</div>
            </div>
          ))}
          <div ref={end} />
        </div>
        {form && (
          <div className="sim-form" data-testid="sim-form">
            <div className="row" style={{ justifyContent: 'space-between' }}>
              <strong>Booking details</strong>
              <button className="secondary" data-testid="sim-form-close" onClick={() => setForm(null)}>✕</button>
            </div>
            <small>Pick your dates and tell us who is coming.</small>
            <label className="field"><span className="lbl">Check-in date</span>
              <input type="date" data-testid="sim-form-check-in" min={form.min} max={form.max} value={f.check_in}
                onChange={(e) => setF({ ...f, check_in: e.target.value, check_out: f.check_out && f.check_out > e.target.value ? f.check_out : '' })} /></label>
            <label className="field"><span className="lbl">Check-out date</span>
              <input type="date" data-testid="sim-form-check-out" min={f.check_in || form.min} max={form.maxOut} value={f.check_out}
                onChange={(e) => setF({ ...f, check_out: e.target.value })} /></label>
            <AvailabilityPicker checkIn={f.check_in} checkOut={f.check_out} min={form.min} max={form.max} testId="sim-pick"
              onPick={(check_in, check_out) => setF({ ...f, check_in, check_out })} />
            <label className="field"><span className="lbl">Number of adults</span>
              <input type="number" inputMode="numeric" min={1} data-testid="sim-form-adults" value={f.adults} onChange={(e) => setF({ ...f, adults: e.target.value })} /></label>
            <label className="field"><span className="lbl">Number of children</span>
              <input type="number" inputMode="numeric" min={0} data-testid="sim-form-children" value={f.children} placeholder="0 if no children" onChange={(e) => setF({ ...f, children: e.target.value })} /></label>
            <label className="field"><span className="lbl">Children's ages</span>
              <input data-testid="sim-form-ages" value={f.child_ages} placeholder="One age for each child, e.g. 8, 4" onChange={(e) => setF({ ...f, child_ages: e.target.value })} /></label>
            <button data-testid="sim-form-submit" disabled={!f.check_in || !f.check_out || !f.adults} onClick={submitForm}>Check availability</button>
          </div>
        )}
        {err && <div className="banner bad">{err}</div>}
        <div className="row phone-input">
          <input data-testid="sim-text" value={text} placeholder="Message" onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') sendMsg() }} />
          <input ref={pic} type="file" accept="image/png,image/jpeg,image/webp" hidden data-testid="sim-picture" onChange={(e) => sendPicture(e.target.files?.[0])} />
          <button className="secondary" title="Send a picture (payment screenshot)" data-testid="sim-attach" onClick={() => pic.current?.click()}>📎</button>
          <button data-testid="sim-send" onClick={sendMsg}>Send</button>
        </div>
      </div>
    </div>
  )
}
