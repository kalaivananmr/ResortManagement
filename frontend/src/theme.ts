import { get } from './api'

/** The administrator picks one colour (Resort configuration → Application colour); every shade the
 *  pages use is worked out from it here, so a change shows on every staff, guest and login page. */
export const DEFAULT_BRAND = '#1d5c55'
const CACHE_KEY = 'brand_color'
const DARK_INK = '#1f2a2a'

export type Rgb = { r: number; g: number; b: number }

export function hexToRgb(hex: string): Rgb | null {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim())
  if (!m) return null
  const n = parseInt(m[1], 16)
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 }
}

export function rgbToHex({ r, g, b }: Rgb): string {
  return '#' + [r, g, b].map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('')
}

/** a mixed towards b; t = 0 gives a, t = 1 gives b. */
function mix(a: Rgb, b: Rgb, t: number): string {
  return rgbToHex({ r: a.r + (b.r - a.r) * t, g: a.g + (b.g - a.g) * t, b: a.b + (b.b - a.b) * t })
}

function luminance({ r, g, b }: Rgb): number {
  const ch = (v: number) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4 }
  return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)
}

/** WCAG contrast ratio of the colour against white (4.5 or more = readable text on white). */
export function contrastWithWhite(hex: string): number {
  const c = hexToRgb(hex)
  return c ? 1.05 / (luminance(c) + 0.05) : 1
}

export function applyBrand(hex: string): void {
  const c = hexToRgb(hex)
  if (!c) return
  const white = { r: 255, g: 255, b: 255 }
  const black = { r: 0, g: 0, b: 0 }
  // Text on the coloured bars and buttons: white on darker colours, dark on light ones.
  const inkIsWhite = contrastWithWhite(hex) >= 3
  const ink = inkIsWhite ? '#ffffff' : DARK_INK
  const s = document.documentElement.style
  s.setProperty('--brand', rgbToHex(c))
  s.setProperty('--brand-ink', ink)
  s.setProperty('--brand-ink-soft', mix(hexToRgb(ink)!, c, 0.2))
  s.setProperty('--brand-soft', mix(c, white, 0.88))
  s.setProperty('--brand-line', mix(c, white, 0.68))
  // Second stop of the login and guest-page gradients.
  s.setProperty('--brand-2', inkIsWhite ? mix(c, white, 0.15) : mix(c, black, 0.12))
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', rgbToHex(c))
}

/** Apply the last known colour at once (no flash of the old colour), then the current one from the server. */
export function loadBrand(): void {
  const cached = localStorage.getItem(CACHE_KEY)
  if (cached) applyBrand(cached)
  get<{ brand_color: string }>('/api/branding')
    .then(({ brand_color }) => { localStorage.setItem(CACHE_KEY, brand_color); applyBrand(brand_color) })
    .catch(() => undefined)
}

export function rememberBrand(hex: string): void {
  localStorage.setItem(CACHE_KEY, hex)
  applyBrand(hex)
}
