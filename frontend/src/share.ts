// 10 Dec 2026: share a bill with the guest on WhatsApp (front desk and owner apps, and the web portal).
// The message opens in WhatsApp on the phone (WhatsApp Web on a computer), addressed to the guest, ready to send.
import { isApp } from './api'
import { fmtDate } from './booking'
import { inr } from './ui'

/** wa.me wants the number with its country code and no "+"; a 10-digit Indian mobile gets 91 in front. */
export function waNumber(mobile: string | null | undefined): string {
  const d = (mobile ?? '').replace(/\D/g, '')
  return d.length === 10 ? `91${d}` : d
}

export function openWhatsApp(mobile: string | null | undefined, text: string) {
  const url = `https://wa.me/${waNumber(mobile)}?text=${encodeURIComponent(text)}`
  if (isApp()) window.location.href = url          // the app hands wa.me links to the WhatsApp app
  else window.open(url, '_blank', 'noopener')
}

export type BillLine = { service_date: string; description: string; line_type?: string; quantity: number | string
  line_total: number | string; tax_amount: number | string; discount_amount?: number | string | null }

/** The running bill of a stay (or only its food), as a WhatsApp message. */
export function billText(o: { property: string; reference: string; guest: string; checkIn: string; checkOut: string; pkg?: string | null
  lines: BillLine[]; total: number | string; paid: number | string; due: number | string; foodOnly?: boolean }): string {
  const lines = o.foodOnly ? o.lines.filter((l) => l.line_type === 'FOOD') : o.lines
  const sum = (k: 'line_total' | 'tax_amount') => lines.reduce((a, l) => a + Number(l[k]), 0)
  const out = [
    `*${o.property}* - ${o.foodOnly ? 'Food bill' : 'Bill'}`,
    `Booking ${o.reference}, ${o.guest}`,
    o.pkg === 'CORPORATE' ? `Corporate day outing ${fmtDate(o.checkIn)}` : `Stay ${fmtDate(o.checkIn)} to ${fmtDate(o.checkOut)}`,
    '',
    // 20 Dec 2026: each line before the discount, then the discount, so the total adds up
    ...lines.map((l) => `${fmtDate(l.service_date)} ${l.description}${Number(l.quantity) > 1 ? ` x${Number(l.quantity)}` : ''}: ${inr(Number(l.line_total) + Number(l.discount_amount ?? 0))}`),
    '',
  ]
  const disc = lines.reduce((a, l) => a + Number(l.discount_amount ?? 0), 0)
  // 23 Dec 2026: original amounts, then the discount, then the subtotal after the discount
  if (disc) out.push(`Discount: -${inr(disc)}`, `Subtotal: ${inr(sum('line_total'))}`)
  if (o.foodOnly) {
    const tax = sum('tax_amount')
    if (tax) out.push(`Tax: ${inr(tax)}`)
    out.push(`*Food total: ${inr(sum('line_total') + tax)}*`)
  } else {
    const tax = sum('tax_amount')
    if (tax) out.push(`Tax: ${inr(tax)}`)
    out.push(`*Total: ${inr(o.total)}*`, `Paid: ${inr(o.paid)}`, `*Balance due: ${inr(o.due)}*`)
  }
  out.push('', 'Thank you for staying with us.')
  return out.join('\n')
}
