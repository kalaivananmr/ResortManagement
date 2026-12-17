import { mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { login } from './helpers'

/** Layout audit: every screen in the administrator's menu is opened and measured for overlapping
 *  controls or text, content spilling out of its panel, and sideways page scrolling.
 *  Run: npx playwright test -c layout.config.ts   (does not reset data) */
const OUT = path.resolve(__dirname, '..', '..', 'reports', 'layout-audit')

type Issue = { kind: string; a: string; b?: string; px?: string }

async function audit(page: Page): Promise<Issue[]> {
  return page.evaluate(() => {
    const SEL = 'input:not([type=hidden]), select, textarea, button, a, img, .badge, h1, h2, h3, label > span, small, p, th, .card .v, .card .k'
    const describe = (el: Element) => {
      const t = (el.getAttribute('data-testid') || el.getAttribute('aria-label') || el.textContent || (el as HTMLInputElement).value || '').trim().replace(/\s+/g, ' ').slice(0, 40)
      return `${el.tagName.toLowerCase()}${el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : ''} "${t}"`
    }
    // The part of an element actually visible: clipped by any scrolling/hidden-overflow ancestor.
    const visibleRect = (el: Element) => {
      let r = el.getBoundingClientRect()
      let box = { l: r.left, t: r.top, r: r.right, b: r.bottom }
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const cs = getComputedStyle(p)
        if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
          r = p.getBoundingClientRect()
          box = { l: Math.max(box.l, r.left), t: Math.max(box.t, r.top), r: Math.min(box.r, r.right), b: Math.min(box.b, r.bottom) }
        }
      }
      return box
    }
    const els = [...document.querySelectorAll(SEL)].filter((el) => {
      const cs = getComputedStyle(el)
      const r = el.getBoundingClientRect()
      // Content of a collapsed <details> is laid out by Chrome but not shown: not on screen, so not checked.
      const collapsed = el.closest('details:not([open])') && !el.closest('summary')
      return cs.visibility !== 'hidden' && cs.display !== 'none' && r.width > 1 && r.height > 1 && !el.closest('.sidebar') && !collapsed
    }).map((el) => ({ el, box: visibleRect(el) })).filter((x) => x.box.r - x.box.l > 1 && x.box.b - x.box.t > 1)

    const issues: { kind: string; a: string; b?: string; px?: string }[] = []
    for (let i = 0; i < els.length; i++) {
      for (let j = i + 1; j < els.length; j++) {
        const A = els[i], B = els[j]
        if (A.el.contains(B.el) || B.el.contains(A.el)) continue
        const w = Math.min(A.box.r, B.box.r) - Math.max(A.box.l, B.box.l)
        const h = Math.min(A.box.b, B.box.b) - Math.max(A.box.t, B.box.t)
        if (w > 2 && h > 2) issues.push({ kind: 'overlap', a: describe(A.el), b: describe(B.el), px: `${Math.round(w)}x${Math.round(h)}` })
      }
      // Spilling out of its panel / card, or off the right of the window.
      const { el } = els[i]
      const r = el.getBoundingClientRect()
      const panel = el.closest('.panel, .card, .login-card, .doc, .doc-print')
      if (panel) {
        const pr = panel.getBoundingClientRect()
        const pcs = getComputedStyle(panel)
        if (pcs.overflowX === 'visible' && r.right > pr.right + 1) issues.push({ kind: 'outside-panel', a: describe(el), px: `${Math.round(r.right - pr.right)}px past the right edge` })
      }
      if (visibleRect(el).r > document.documentElement.clientWidth + 1) issues.push({ kind: 'off-screen', a: describe(el) })
    }
    const se = document.scrollingElement!
    if (se.scrollWidth > se.clientWidth + 1) issues.push({ kind: 'page-scrolls-sideways', a: `${se.scrollWidth}px wide in a ${se.clientWidth}px window` })
    return issues
  })
}

test('every administrator screen: no overlaps or spill-over', async ({ page }) => {
  test.setTimeout(15 * 60_000)
  mkdirSync(OUT, { recursive: true })
  await login(page, 'admin1')
  const links = await page.locator('nav.sidebar a').evaluateAll((as) =>
    as.map((a) => ({ href: a.getAttribute('href')!, name: (a.textContent || '').trim() })))
  // A booking detail screen too (reached from the list, not the menu).
  await page.goto('/bookings')
  await page.waitForLoadState('networkidle')
  const first = await page.locator('a[href^="/bookings/"]').first().getAttribute('href', { timeout: 5000 }).catch(() => null)
  if (first) links.push({ href: first, name: 'Booking detail' })

  const report: Record<string, Issue[]> = {}
  for (const { href, name } of links) {
    await page.goto(href)
    await page.waitForLoadState('networkidle')
    await page.waitForTimeout(400)
    const slug = href.replace(/^\//, '').replace(/[^a-z0-9]+/gi, '-') || 'dashboard'
    await page.screenshot({ path: path.join(OUT, `${slug}.png`), fullPage: true })
    if (href === '/admin/configuration') {
      await page.locator('.panel', { has: page.locator('.colour-picker') }).screenshot({ path: path.join(OUT, 'colour-picker.png') })
    }
    const issues = await audit(page)
    report[`${name} (${href})`] = issues
    expect.soft(issues, `${name} (${href})`).toEqual([])
  }
  writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(report, null, 2))
})

test('self-check: the audit catches the original colour-picker overlap', async ({ page }) => {
  await login(page, 'admin1')
  await page.goto('/admin/configuration')
  await page.locator('.colour-picker').waitFor()
  expect(await audit(page)).toEqual([])
  // Recreate the reported bug: value boxes wider than their column, running under the swatches.
  await page.addStyleTag({ content: '.cp-values { grid-template-columns: 44px 104px; } .cp-values input { width: 260px !important; }' })
  const issues = await audit(page)
  expect(issues.some((i) => i.kind === 'overlap' && /brand-[rgb]|brand-hex/.test(i.a + i.b))).toBe(true)
})
