// 4 Dec 2026: UPI QR code for a booking, from the resort's main UPI ID, shown to staff and sent to the guest on
// WhatsApp. The guest pays in any UPI app; staff then record the payment under Offline payments.
import { useEffect, useState } from 'react'
import { ApiError, api, isApp, send } from '../api'
import { can, inr, useMe } from '../ui'

type Qr = { reference: string; amount: number; default_amount: number; upi_id: string; upi_label: string | null; payee: string
  upi_link: string; qr_png_base64: string; mobile: string | null; whatsapp_window_open: boolean }

export type Shared = { to: string; amount: number; link: string | null; qr: boolean; simulator: boolean }

/** 9 Dec 2026: send the guest the payment link and the UPI QR code on WhatsApp. In the test environment the
 *  WhatsApp simulator (the guest's phone) opens in a new tab showing the message. Call from a click: the tab
 *  is opened before the request so the browser does not block it. */
export async function shareOnWhatsApp(ref: string | (() => Promise<string>), name: string): Promise<Shared> {
  // The phone apps have no tabs: the simulator (test environment only) opens in place; Back returns.
  const tab = isApp() ? null : window.open('', '_blank')
  try {
    const reference = typeof ref === 'string' ? ref : await ref()
    const r = await send<Shared>('POST', `/api/staff/bookings/${reference}/share-whatsapp`, {})
    const sim = `/wa-sim?mobile=${encodeURIComponent(r.to)}&name=${encodeURIComponent(name)}`
    if (r.simulator && tab) tab.location.href = sim
    else if (r.simulator && isApp()) window.location.href = sim
    else tab?.close()
    return r
  } catch (e) {
    tab?.close()
    throw e
  }
}

export const sharedText = (r: Shared) =>
  `Sent to ${r.to} on WhatsApp: ${[r.link && 'the payment link', r.qr && 'the UPI QR code'].filter(Boolean).join(' and ')} for ${inr(r.amount)}.` +
  (r.simulator ? ' The WhatsApp simulator opened in a new tab with the message.' : '')

export function UpiQrPanel({ reference, status }: { reference: string; status: string }) {
  const me = useMe()
  const [qr, setQr] = useState<Qr | null>(null)
  const [amount, setAmount] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const open = ['PENDING_PAYMENT', 'CONFIRMED', 'CHECKED_IN'].includes(status) && can(me, 'payment_link.manage')

  const load = async (amt?: string) => {
    setMsg(null)
    try {
      const q = await api<Qr>(`/api/staff/bookings/${reference}/upi-qr${amt ? `?amount=${encodeURIComponent(amt)}` : ''}`)
      setQr(q)
      setAmount(String(Number(q.amount)))
    } catch (e) {
      setQr(null)
      setMsg({ ok: false, text: (e as ApiError).message })
    }
  }
  useEffect(() => { if (open) load() }, [reference, status]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!open) return null

  const share = async () => {
    setBusy(true); setMsg(null)
    try {
      const r = await send<{ to: string; amount: number }>('POST', `/api/staff/bookings/${reference}/upi-qr/send`, { amount: amount || null })
      setMsg({ ok: true, text: `QR code for ${inr(r.amount)} sent to ${r.to} on WhatsApp. Record the payment under Offline payments when the guest has paid.` })
    } catch (e) {
      setMsg({ ok: false, text: (e as ApiError).message })
    } finally {
      setBusy(false)
    }
  }

  // 8 Dec 2026: share the QR picture through the phone's own apps (WhatsApp and others). This works without the
  // WhatsApp Business connection. On a computer, WhatsApp opens with the payment text; attach the downloaded picture.
  const shareQr = async () => {
    if (!qr) return
    setMsg(null)
    const text = `${qr.payee}: please pay ${inr(qr.amount)} for booking ${qr.reference} by UPI to ${qr.upi_id}. ` +
      `Scan the QR code in any UPI app (Google Pay, PhonePe, Paytm, BHIM).`
    const bytes = Uint8Array.from(atob(qr.qr_png_base64), (c) => c.charCodeAt(0))
    const file = new File([bytes], `UPI-${qr.reference}.png`, { type: 'image/png' })
    try {
      if (navigator.canShare?.({ files: [file] })) {
        await navigator.share({ files: [file], text, title: `UPI payment ${qr.reference}` })
        setMsg({ ok: true, text: 'Shared. Record the payment under Offline payments when the guest has paid.' })
        return
      }
    } catch (e) {
      if ((e as DOMException).name === 'AbortError') return      // the user closed the share sheet
    }
    const phone = (qr.mobile ?? '').replace(/\D/g, '')
    window.open(`https://wa.me/${phone}?text=${encodeURIComponent(text)}`, '_blank', 'noopener')
    setMsg({ ok: true, text: 'WhatsApp opened with the payment message. Attach the QR picture (Download) to the chat.' })
  }

  return (
    <div className="panel" data-testid="upi-qr">
      <h2>UPI QR code</h2>
      <p className="subtitle">Made from the resort's main UPI ID. The guest scans it with any UPI app, and the amount is filled in for them.</p>
      {msg && <div className={`banner ${msg.ok ? 'ok' : 'bad'}`} data-testid="upi-qr-message">{msg.text}</div>}
      <div className="row" style={{ marginBottom: 10 }}>
        <button data-testid="share-pay-wa" disabled={busy} onClick={async () => {
          setBusy(true); setMsg(null)
          try { setMsg({ ok: true, text: sharedText(await shareOnWhatsApp(reference, 'Guest')) }) }
          catch (e) { setMsg({ ok: false, text: (e as ApiError).message }) }
          finally { setBusy(false) }
        }}>Share payment link and QR code on WhatsApp</button>
      </div>
      <div className="row" style={{ alignItems: 'flex-end' }}>
        <label className="field">
          <span className="lbl">Amount (₹)</span>
          <input type="number" min={1} step="0.01" style={{ width: 160 }} data-testid="upi-qr-amount" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        <button className="secondary" data-testid="upi-qr-make" onClick={() => load(amount)}>Make QR code</button>
        {qr && Number(amount) !== Number(qr.default_amount) &&
          <button className="secondary" data-testid="upi-qr-default" onClick={() => load()}>Use {status === 'PENDING_PAYMENT' ? 'the advance' : 'the amount due'} ({inr(qr.default_amount)})</button>}
      </div>
      {qr && (
        <div className="upi-qr">
          <img data-testid="upi-qr-image" src={`data:image/png;base64,${qr.qr_png_base64}`} alt={`UPI QR code for ${inr(qr.amount)} to ${qr.upi_id}`} />
          <div>
            <div className="k">Pay</div><div className="v" data-testid="upi-qr-shown-amount">{inr(qr.amount)}</div>
            <div className="k">To UPI ID</div><div data-testid="upi-qr-upi-id"><strong>{qr.upi_id}</strong>{qr.upi_label ? ` (${qr.upi_label})` : ''}</div>
            <div className="k">Payee · note</div><div>{qr.payee} · Booking {qr.reference}</div>
            <div className="row" style={{ marginTop: 14 }}>
              <button data-testid="upi-qr-share" onClick={shareQr}>Share to WhatsApp</button>
              <a className="button-link secondary" data-testid="upi-qr-download" href={`data:image/png;base64,${qr.qr_png_base64}`} download={`UPI-${qr.reference}.png`}>Download QR code</a>
              <button className="secondary" data-testid="upi-qr-send" disabled={busy || !qr.mobile} onClick={share}
                title="Sends from the resort's WhatsApp Business number (needs the WhatsApp Business connection)">Send from the resort's WhatsApp{qr.mobile ? ` to ${qr.mobile}` : ''}</button>
            </div>
            {!qr.whatsapp_window_open && (
              <small data-testid="upi-qr-window-note">WhatsApp allows the picture only within 24 hours of the guest's last message. If the guest has not written recently, ask them to message the resort first, or send a payment link.</small>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
