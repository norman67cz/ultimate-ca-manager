import { test, expect, uid, createCA, issueCert } from './support/fixtures'
import { PALETTES, usePalette, expectPalette } from './support/themes'
import type { Locator, Page } from '@playwright/test'

// The product's dialogs drawn as the mockup's modal(): a native dialog, its widths, focus in and back
type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  const b = await locator.boundingBox()
  expect(b).not.toBeNull()
  return b as Box
}


const CA_FOOT = ':scope > .modal-body > .modal-actions:last-child, :scope > .modal-body > form > .modal-actions:last-child'

test.afterEach(async ({ page }) => {
  if (!page.isClosed()) await page.evaluate(() => (window as any).__g0818StopNotices?.()).catch(() => undefined)
})

// Read the notice identity and paint stack in one browser turn. A held/action notice is not
// permission to leave controls covered: only a temporary notice may be over the footer.
async function measureCAFoot(dialog: Locator, expectedCn?: string, selector = CA_FOOT, probeHeld = false, wrongCn?: string) {
  return dialog.evaluate(async (d, { selector, cn, probeHeld, wrongCn }) => {
    d.scrollTop = (d.scrollHeight - d.clientHeight) / 2
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    const foot = d.querySelector(selector)
    if (!foot) return { footExists: false, scrolls: false, left: 0, right: 0, overflowX: 0,
      drawn: false, coveredByToast: false, noticeMatches: false, wrongNoticeMatches: false, wrongCoveredByToast: false, transient: false, footAt: -1, top: 'missing' }
    const f = foot.getBoundingClientRect()
    const b = d.getBoundingClientRect()
    const left = b.left + d.clientLeft, right = left + d.clientWidth
    const stack = document.elementsFromPoint(left + 4, f.top + f.height / 2)
    const footAt = stack.findIndex((element) => foot.contains(element))
    const notice = d.querySelector('#toast.visible[popover]')
    const isTransient = (candidate: Element | null) => !!candidate && candidate.matches(':popover-open') &&
      !candidate.classList.contains('failure') && !candidate.querySelector('button')
    const transient = isTransient(notice)
    let heldClassTransient: boolean | null = null
    let actionChildTransient: boolean | null = null
    if (probeHeld && notice) {
      // Test-only sensitivity probes in the same browser turn. Restore the real notice
      // before React or its timer can observe any change; never dismiss the toast.
      const wasFailure = notice.classList.contains('failure')
      notice.classList.add('failure')
      try { heldClassTransient = isTransient(notice) } finally { if (!wasFailure) notice.classList.remove('failure') }
      const testButton = document.createElement('button')
      notice.appendChild(testButton)
      try { actionChildTransient = isTransient(notice) } finally { testButton.remove() }
    }
    const noticeMatches = !!notice && (cn === null || !!notice.textContent?.includes(cn))
    const wrongNoticeMatches = !!notice && !!wrongCn && !!notice.textContent?.includes(wrongCn)
    const noticeOnlyAbove = !!notice && footAt > 0 &&
      stack.slice(0, footAt).every((element) => notice.contains(element))
    const coveredByToast = transient && noticeMatches && noticeOnlyAbove
    const wrongCoveredByToast = transient && wrongNoticeMatches && noticeOnlyAbove
    return {
      footExists: true, scrolls: d.scrollHeight > d.clientHeight + 1,
      left: f.left - left, right: right - f.right, overflowX: d.scrollWidth - d.clientWidth,
      drawn: footAt === 0, coveredByToast, noticeMatches, wrongNoticeMatches, wrongCoveredByToast, transient, heldClassTransient, actionChildTransient, footAt,
      top: footAt === 0 ? 'foot' : notice && notice.contains(stack[0]) ? 'notice' : 'other',
    }
  }, { selector, cn: expectedCn ?? null, probeHeld, wrongCn: wrongCn ?? null })
}

// Browser hit-testing and Playwright's actionability must agree before the form is closed.
async function assertCAFootReachable(page: Page, dialog: Locator) {
  const foot = dialog.locator(CA_FOOT)
  const cancel = foot.locator('button[type=button]')
  const create = foot.locator('button[type=submit]')
  // The notice may have arrived after the first layout sample; only natural expiry is allowed.
  await dialog.locator('#ca-cn').fill(`${uid('reachable')}.example.com`)
  await expect(cancel).toBeVisible()
  await expect(create).toBeEnabled()
  const direct = await measureCAFoot(dialog)
  expect(direct.footExists && direct.drawn && !direct.coveredByToast, JSON.stringify(direct)).toBe(true)
  const pointer = await foot.evaluate((el) => [...el.querySelectorAll('button')].map((button) => {
    const r = button.getBoundingClientRect()
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
    return { type: button.type, reachable: !!hit && button.contains(hit) }
  }))
  expect(pointer).toEqual([{ type: 'button', reachable: true }, { type: 'submit', reachable: true }])
  await cancel.click({ trial: true })
  await create.click({ trial: true })
  await cancel.focus()
  await page.keyboard.press('Tab')
  await expect(create).toBeFocused()
  await cancel.click()
  await expect(dialog).toBeHidden()
}

test.describe('desktop', () => {
  test.use({ viewport: { width: 1600, height: 1000 } })

  test('a form dialog is the wide modal, its first field focused, the opener focused again on Escape', async ({ page, api }) => {
    await page.goto('/csrs')
    const open = page.locator('#csr-generate')
    await open.focus()
    await open.click()
    const dialog = page.getByRole('dialog', { name: 'Generate CSR' })
    await expect(dialog).toBeVisible()
    expect(await dialog.evaluate((el) => el.tagName)).toBe('DIALOG')
    expect(Math.round((await box(dialog)).width)).toBe(920)
    const cn = dialog.getByLabel(/^Common name/)
    await expect(cn).toBeFocused()
    expect(Math.round((await box(cn)).height)).toBe(36)
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
    await expect(open).toBeFocused()
  })

  test('a confirmation is the narrow modal, the warning notice first and Cancel focused', async ({ page, api }) => {
    const cn = `${uid('ask')}.example.com`
    await api.post('/csrs', { cn, key_type: 'RSA 2048' })
    await page.goto('/csrs')
    await page.getByRole('main').getByRole('row').filter({ hasText: cn }).locator('.entity-name').click()
    const panel = page.locator('#inspector')
    await expect(panel.getByText(cn).first()).toBeVisible()
    await panel.getByRole('button', { name: /^Other actions for/ }).click()
    await page.getByTestId('action-menu').getByRole('menuitem', { name: 'Delete', exact: true }).click()
    const ask = page.getByRole('dialog', { name: `Delete “${cn}”?` })
    await expect(ask).toBeVisible()
    expect(Math.round((await box(ask)).width)).toBe(520)
    await expect(ask.locator('.notice.warn')).toBeVisible()
    await expect(ask.getByRole('button', { name: 'Cancel' })).toBeFocused()
    await ask.getByRole('button', { name: 'Cancel' }).click()
    await expect(ask).toBeHidden()
  })
})

// A dialog's helps and notices read on 64 ch (about 75 characters) of their own font at most, in the wide dialogs too
const DIALOGS: [string, string][] = [['/templates', '#template-new'], ['/policies', '#policy-new'], ['/cas', '[data-action=create-ca]'],
  ['/ssh/cas', '#ssh-ca-new'], ['/hsm', '#hsm-new'], ['/certificates', '[data-action=issue]'], ['/ssh/certificates', '#ssh-cert-new'], ['/rbac', '#rbac-new']]
for (const width of [1280, 1920]) {
  test(`at ${width}px the helps and notices of the form dialogs stop at 64ch`, async ({ page, api: _api }) => {
    test.setTimeout(120_000)
    await page.setViewportSize({ width, height: 1200 })
    let measured = 0
    for (const [path, opener] of DIALOGS) {
      await page.goto(path)
      await page.locator(opener).first().click()
      const dialog = page.locator('dialog[open]').last()
      await expect(dialog, path).toBeVisible()
      // the folded parts hold helps too
      const folded = dialog.locator('.advanced-toggle[aria-expanded=false]')
      // The dialog redraws while its parts unfold: a click that misses is played again
      await expect(async () => {
        while (await folded.count()) await folded.first().click({ timeout: 2_000 })
      }).toPass({ timeout: 30_000 })
      const m = await dialog.evaluate((d) => {
        const over: string[] = []
        let count = 0, widest = 0
        for (const el of d.querySelectorAll('small, p.small, p.muted, p.group-hint, .modal-head p, .notice > span')) {
          if (getComputedStyle(el).display === 'inline' || !(el as HTMLElement).offsetParent) continue
          const probe = document.createElement('span')
          probe.style.cssText = 'position:absolute;visibility:hidden;width:64ch'
          el.appendChild(probe)
          const limit = probe.getBoundingClientRect().width
          probe.remove()
          const w = el.getBoundingClientRect().width
          count += 1
          widest = Math.max(widest, w / limit)
          if (w > limit + 1) over.push(`${el.textContent?.slice(0, 40)}: ${Math.round(w)} > ${Math.round(limit)}`)
        }
        return { over, count, widest, width: d.getBoundingClientRect().width }
      })
      expect(m.over, path).toEqual([])
      measured += m.count
    }
    expect(measured).toBeGreaterThan(30)
  })
}

// A form dialog taller than the window keeps its actions in view at its foot, whichever dialog it is
for (const [width, height] of [[1600, 900], [390, 844]]) {
  test(`at ${width}x${height} the actions of a long form dialog stay in view`, async ({ page, api: _api }) => {
    test.setTimeout(120_000)
    await page.setViewportSize({ width, height })
    let long = 0
    for (const [path, opener] of DIALOGS) {
      await page.goto(path)
      await page.locator(opener).first().click()
      const dialog = page.locator('dialog[open]').last()
      await expect(dialog, path).toBeVisible()
      const m = await dialog.evaluate((d) => {
        const actions = [...d.querySelectorAll('.modal-actions')].filter((a) => (a as HTMLElement).offsetParent).pop()
        if (!actions) return null
        const a = actions.getBoundingClientRect()
        const b = d.getBoundingClientRect()
        return { scrolls: d.scrollHeight > d.clientHeight + 1, inView: a.top >= b.top - 1 && a.bottom <= b.bottom + 1, a: [a.top, a.bottom], b: [b.top, b.bottom] }
      })
      expect(m, path).not.toBeNull()
      if (!m!.scrolls) continue
      long += 1
      expect(m!.inView, `${path} ${JSON.stringify(m)}`).toBe(true)
    }
    expect(long).toBeGreaterThan(2)
  })
}

// The sticky actions of a long dialog lie on the dialog's own ground, opaque, in every palette
for (const [family, mode] of PALETTES) {
  test(`${family} ${mode}: the sticky actions of a long dialog share the dialog's opaque ground`, async ({ page, api: _api }) => {
    test.setTimeout(120_000)
    await usePalette(page, family, mode)
    await page.setViewportSize({ width: 1600, height: 900 })
    for (const [path, opener] of DIALOGS.slice(0, 3)) {
      await page.goto(path)
      await expectPalette(page, family, mode)
      await page.locator(opener).first().click()
      const dialog = page.locator('dialog[open]').last()
      await expect(dialog, path).toBeVisible()
      const m = await dialog.evaluate((d) => {
        const actions = [...d.querySelectorAll('.modal-actions')].filter((a) => (a as HTMLElement).offsetParent).pop()
        return { dialog: getComputedStyle(d).backgroundColor, actions: actions && getComputedStyle(actions).backgroundColor }
      })
      expect(m.actions, path).toBe(m.dialog)
      expect(m.dialog, path).toMatch(/^rgb\(/)
    }
  })
}

// The sticky foot of a long dialog spans the dialog's whole width, and a field reached by Tab scrolls in above it
for (const [width, height] of [[390, 844], [1280, 800]]) {
  test(`at ${width}x${height} the foot of a long dialog spans it and no field reached by Tab hides under it`, async ({ page, api: _api }) => {
    test.setTimeout(120_000)
    await page.setViewportSize({ width, height })
    await page.goto('/cas')
    await page.locator('[data-action=create-ca]').first().click()
    const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
    await expect(dialog).toBeVisible()
    // (a), (b), (d): scrolled half way, the foot's edges are the dialog's client edges, and it is drawn there
    const edges = await measureCAFoot(dialog)
    expect(edges.footExists).toBe(true)
    expect(edges.scrolls).toBe(true)
    expect(Math.abs(edges.left), JSON.stringify(edges)).toBeLessThanOrEqual(1)
    expect(Math.abs(edges.right), JSON.stringify(edges)).toBeLessThanOrEqual(1)
    expect(edges.drawn || edges.coveredByToast, JSON.stringify(edges)).toBe(true)
    expect(edges.overflowX).toBe(0)

    // (c) Tab through the fields from the top: each one focused ends above the foot
    await dialog.evaluate((d) => { d.scrollTop = 0 })
    await dialog.locator('#ca-cn').focus()
    const hidden: string[] = []
    let visited = 0
    for (let i = 0; i < 80; i += 1) {
      const m = await dialog.evaluate(async (d, sel) => {
        // The scroll a focus asks may be smooth: measured once it has rested six frames
        for (let last = -1, still = 0; still < 6;) {
          await new Promise((r) => requestAnimationFrame(r))
          still = d.scrollTop === last ? still + 1 : 0
          last = d.scrollTop
        }
        const el = document.activeElement as HTMLElement
        const foot = d.querySelector(sel)!
        if (!d.contains(el) || foot.contains(el)) return { done: true }
        const r = el.getBoundingClientRect()
        const top = foot.getBoundingClientRect().top
        return { done: false, under: r.bottom > top + 1, name: `${el.tagName}#${el.id} ${Math.round(r.bottom)}>${Math.round(top)}` }
      }, CA_FOOT)
      if (m.done) break
      visited += 1
      if (m.under) hidden.push(m.name!)
      await page.keyboard.press('Tab')
    }
    expect(visited).toBeGreaterThan(5)
    expect(hidden).toEqual([])
    await expect(dialog).toHaveCSS('scroll-padding-bottom', /^\d+px$/)
    // The original direct hit-test and real controls must work after any transient notice.
    await assertCAFootReachable(page, dialog)
  })
}

// The same unique certificate event is checked before, during and after its natural notice.
// A different worker's certificate notice cannot satisfy the identity check.
test('a temporary certificate notice leaves the mobile CA footer reachable', { tag: '@notices' }, async ({ page, api }) => {
  const ca = await createCA(api)
  const cn = `${uid('foot-notice')}.example.com`
  const wrongCn = `${uid('other-notice')}.example.com`
  await page.setViewportSize({ width: 390, height: 844 })
  const connected = page.waitForEvent('websocket', (ws) => ws.url().includes('/socket.io'))
    .then((ws) => ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes('"connected"'), timeout: 30_000 }))
  await page.goto('/cas')
  await connected
  await page.locator('[data-action=create-ca]').first().click()
  const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
  await expect(dialog).toBeVisible()
  // Observe the exact CN before the event; another worker may replace the shared notice.
  await watchNoticeSamples(page, 'dialog[data-testid=create-ca-dialog]', CA_FOOT)
  await issueCert(api, ca.id, { cn })
  const observations = () => page.evaluate(() => (window as any).__g0818NoticeSamples)
  await expect.poll(async () => (await observations()).some((sample) => sample.text?.includes(cn))).toBe(true)
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
  const own = assessOwnNotice(await observations(), cn)
  expect(own.state, JSON.stringify(own)).toBe('valid')
  expect(own.sample.bottom).toBeLessThan(own.sample.footTop)
  const during = await measureCAFoot(dialog, undefined, CA_FOOT, true, wrongCn)
  console.info('G0814_FOOT_DURING', JSON.stringify(during))
  expect(during.footExists && during.noticeMatches && during.transient, JSON.stringify(during)).toBe(true)
  expect([during.heldClassTransient, during.actionChildTransient]).toEqual([false, false])
  expect(during.drawn && !during.coveredByToast, JSON.stringify(during)).toBe(true)
  // A different CN is rejected using the same DOM and paint stack as the positive event.
  expect([during.wrongNoticeMatches, during.wrongCoveredByToast]).toEqual([false, false])
  const missing = await measureCAFoot(dialog, cn, ':scope > .g0814-missing-footer')
  expect(missing.footExists || missing.drawn || missing.coveredByToast).toBe(false)

  // A deliberately foreign, test-owned obstruction is never accepted as a notice.
  await dialog.evaluate((d, selector) => {
    const foot = d.querySelector(selector)!
    const r = foot.getBoundingClientRect()
    const blocker = document.createElement('div')
    blocker.id = 'g0814-foreign-layer'
    blocker.style.cssText = `position:fixed;left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px;z-index:2147483647;pointer-events:auto;background:transparent`
    d.appendChild(blocker)
  }, CA_FOOT)
  try {
    const foreign = await measureCAFoot(dialog, cn)
    console.info('G0814_FOOT_FOREIGN', JSON.stringify(foreign))
    expect(foreign.drawn || foreign.coveredByToast, JSON.stringify(foreign)).toBe(false)
    // After the app's own timer removes the notice, the test-owned obstruction still
    // blocks both the direct footer hit and the submit button's pointer centre.
    const obstructed = await measureCAFoot(dialog)
    console.info('G0814_FOOT_OBSTRUCTED', JSON.stringify(obstructed))
    expect(obstructed.drawn || obstructed.coveredByToast, JSON.stringify(obstructed)).toBe(false)
    const submitHit = await dialog.evaluate((d, selector) => {
      const button = d.querySelector(selector)?.querySelector('button[type=submit]')
      if (!button) return false
      const r = button.getBoundingClientRect()
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
      return !!hit && button.contains(hit)
    }, CA_FOOT)
    expect(submitHit).toBe(false)
  } finally {
    // Remove only the test-owned obstruction; never alter or dismiss the app's notice.
    await dialog.evaluate((d) => d.querySelector('#g0814-foreign-layer')?.remove())
  }

  // The notice must disappear by its own timer, without a new event or a close action.
  await expect(dialog.locator('#toast.visible')).toHaveCount(0, { timeout: 10_000 })
  const timeline = await observations()
  const firstOwn = timeline.findIndex((sample) => sample.text?.includes(cn))
  const expiry = timeline.findIndex((sample, index) => index > firstOwn && !sample.hasToast)
  const intervening = timeline.slice(firstOwn, expiry).filter((sample) => sample.text && !sample.text.includes(cn))
  console.info('G0819_NATURAL_EXPIRY', JSON.stringify({ cn, firstOwn, expiry, intervening, timeline }))
  expect(firstOwn).toBeGreaterThanOrEqual(0)
  expect(expiry).toBeGreaterThan(firstOwn)
  expect(intervening).toEqual([])

  const after = await measureCAFoot(dialog)
  console.info('G0814_FOOT_AFTER', JSON.stringify(after))
  expect(after.footExists && after.drawn && !after.coveredByToast, JSON.stringify(after)).toBe(true)
  await assertCAFootReachable(page, dialog)
})

// Record all states before a real event, including absent, closed and obstructed notices.
// A test's own CN is checked separately from the notice present at the eventual click.
async function watchNoticeSamples(page: Page, dialogSelector: string, footSelector: string) {
  await page.evaluate(({ dialogSelector, footSelector }) => {
    const samples: Array<Record<string, unknown>> = []
    ;(window as any).__g0818NoticeSamples = samples
    const capture = () => {
      const dialog = [...document.querySelectorAll(dialogSelector)].at(-1)
      const toast = dialog?.querySelector('#toast.visible')
      const foot = dialog?.querySelector(footSelector)
      const t = toast?.getBoundingClientRect(), f = foot?.getBoundingClientRect()
      const hits = [...(foot?.querySelectorAll('button') || [])].map((button) => {
        const r = button.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
        return { type: button.type, reachable: !!hit && button.contains(hit) }
      })
      const sample = { at: Date.now(), text: toast?.textContent?.trim() || '', hasToast: !!toast, hasFoot: !!foot,
        open: !!toast?.matches(':popover-open'), visible: !!t && t.top >= 0 && t.bottom <= innerHeight,
        top: t?.top, bottom: t?.bottom, footTop: f?.top, footBottom: f?.bottom, hits,
        focused: document.activeElement?.id, windowFocused: document.hasFocus(), visibility: document.visibilityState }
      const previous = samples.at(-1)
      if (!previous || JSON.stringify({ ...previous, at: undefined }) !== JSON.stringify({ ...sample, at: undefined })) samples.push(sample)
    }
    const observer = new MutationObserver(() => { capture(); requestAnimationFrame(capture) })
    observer.observe(document.body, { subtree: true, childList: true, characterData: true,
      attributes: true, attributeFilter: ['class', 'style', 'open'] })
    ;(window as any).__g0818StopNotices = () => observer.disconnect()
    ;(window as any).__g0818CaptureNotice = capture
    capture()
  }, { dialogSelector, footSelector })
}

function assessOwnNotice(samples: any[], cn: string) {
  const own = samples.filter((sample) => sample.text?.includes(cn))
  if (!own.length) return { state: 'missing', sample: null }
  if (!own.some((sample) => sample.open)) return { state: 'closed', sample: own.at(-1) }
  if (!own.some((sample) => sample.open && sample.visible)) return { state: 'outside-viewport', sample: own.at(-1) }
  const painted = own.filter((sample) => sample.open && sample.visible)
  if (!painted.some((sample) => sample.hasFoot && sample.hits?.length === 2)) return { state: 'missing-actions', sample: painted.at(-1) }
  if (!painted.some((sample) => sample.bottom <= sample.footTop || sample.top >= sample.footBottom)) return { state: 'overlap', sample: painted.at(-1) }
  const placed = painted.filter((sample) => (sample.bottom <= sample.footTop || sample.top >= sample.footBottom) && sample.hits?.length === 2)
  if (!placed.some((sample) => sample.hits.every((hit) => hit.reachable))) return { state: 'blocked', sample: placed.at(-1) }
  return { state: 'valid', sample: placed.findLast((sample) => sample.hits.every((hit) => hit.reachable)) }
}

async function captureCancelAtPointer(dialog: Locator, footSelector: string) {
  await dialog.evaluate((d, selector) => {
    const cancel = d.querySelector(selector)?.querySelector('button[type=button]')
    if (!cancel) throw Error('missing Cancel')
    cancel.addEventListener('pointerdown', () => {
      const toast = d.querySelector('#toast.visible'), foot = d.querySelector(selector)
      const t = toast?.getBoundingClientRect(), f = foot?.getBoundingClientRect()
      const hits = [...(foot?.querySelectorAll('button') || [])].map((button) => {
        const r = button.getBoundingClientRect(), hit = document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)
        return { type: button.type, reachable: !!hit && button.contains(hit) }
      })
      ;(window as any).__g0818Pointer = { at: Date.now(), text: toast?.textContent?.trim() || '', open: !!toast?.matches(':popover-open'),
        visible: !!t && t.top >= 0 && t.bottom <= innerHeight, top: t?.top, bottom: t?.bottom,
        footTop: f?.top, focused: document.activeElement?.id, hits }
    }, { once: true })
  }, footSelector)
}

// Own WebSocket delivery, live paint and actual pointer access are distinct assertions.
for (const [width, height] of [[390, 844], [1280, 800]]) {
  test(`a live certificate notice leaves CA actions clickable at ${width}x${height}`, async ({ page, api }) => {
    const ca = await createCA(api)
    const cn = `${uid('foot-active')}.example.com`
    await page.setViewportSize({ width, height })
    const connected = page.waitForEvent('websocket', (ws) => ws.url().includes('/socket.io'))
      .then(async (ws) => { await ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes('"connected"'), timeout: 30_000 }); return ws })
    await page.goto('/cas')
    const ws = await connected
    const opener = page.locator('[data-action=create-ca]').first()
    await opener.click()
    const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
    await expect(dialog).toBeVisible()
    await dialog.locator('#ca-cn').fill(`${uid('new-ca')}.example.com`)
    await watchNoticeSamples(page, 'dialog[data-testid=create-ca-dialog]', CA_FOOT)
    const delivered = ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes(cn) })
    await issueCert(api, ca.id, { cn })
    await delivered
    const observations = () => page.evaluate(() => (window as any).__g0818NoticeSamples)
    try {
      await expect.poll(async () => (await observations()).some((sample) => sample.text?.includes(cn))).toBe(true)
    } catch (error) {
      console.info('G0818_OWN_MISSING', JSON.stringify({ cn, samples: await observations() }))
      throw error
    }
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
    const assessed = assessOwnNotice(await observations(), cn)
    console.info('G0818_OWN', JSON.stringify({ cn, ...assessed }))
    expect(assessed.state, JSON.stringify(assessed)).toBe('valid')
    expect(assessed.sample.hits).toEqual([{ type: 'button', reachable: true }, { type: 'submit', reachable: true }])
    const foot = dialog.locator(CA_FOOT)
    await expect(foot.locator('button[type=submit]')).toBeEnabled()
    const field = dialog.locator('input:visible, select:visible, textarea:visible').last()
    await field.focus()
    const focusSpace = await dialog.evaluate((d) => {
      const toast = d.querySelector('#toast.visible'), active = document.activeElement
      if (!toast || !active) return null
      const t = toast.getBoundingClientRect(), a = active.getBoundingClientRect()
      return { visible: t.height > 0, clear: a.bottom <= t.top || a.top >= t.bottom || a.right <= t.left || a.left >= t.right }
    })
    expect(focusSpace?.visible && focusSpace.clear).toBe(true)
    if (width === 1280) {
      await page.setViewportSize({ width: 390, height: 844 })
      await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
      const resized = await dialog.evaluate((d, selector) => {
        const foot = d.querySelector(selector), toast = d.querySelector('#toast.visible')
        if (!foot || !toast) return null
        const f = foot.getBoundingClientRect(), t = toast.getBoundingClientRect()
        return { above: t.bottom < f.top, visible: t.top >= 0 && t.bottom <= innerHeight }
      }, CA_FOOT)
      expect(resized?.above && resized.visible).toBe(true)
    }
    // Focus and resizing can move the sticky footer. Wait for the toast's
    // measured placement to follow that layout before sampling the real click.
    await expect.poll(() => dialog.evaluate((d, selector) => {
      const toast = d.querySelector('#toast.visible'), foot = d.querySelector(selector)
      if (!toast || !foot) return false
      const t = toast.getBoundingClientRect(), f = foot.getBoundingClientRect()
      return toast.matches(':popover-open') && t.top >= 0 && t.bottom <= innerHeight && t.bottom < f.top
    }, CA_FOOT)).toBe(true)
    const cancel = foot.locator('button[type=button]')
    await cancel.click({ trial: true })
    await expect.poll(() => dialog.evaluate((d, selector) => {
      const toast = d.querySelector('#toast.visible'), foot = d.querySelector(selector)
      return !!toast && !!foot && toast.getBoundingClientRect().bottom < foot.getBoundingClientRect().top
    }, CA_FOOT)).toBe(true)
    await captureCancelAtPointer(dialog, CA_FOOT)
    await cancel.click()
    const pointer = await page.evaluate(() => (window as any).__g0818Pointer)
    console.info('G0818_POINTER', JSON.stringify({ own: pointer?.text?.includes(cn), ...pointer }))
    expect(pointer?.open && pointer?.visible && !!pointer?.text).toBe(true)
    expect(pointer?.bottom).toBeLessThan(pointer?.footTop)
    expect(pointer?.hits).toEqual([{ type: 'button', reachable: true }, { type: 'submit', reachable: true }])
    await expect(dialog).toBeHidden()
    await expect(opener).toBeFocused()
    await page.evaluate(() => (window as any).__g0818StopNotices?.())
  })
}

// A missing event and a drawn but obstructed event must have different failure reasons.
test('notice assessment distinguishes missing identity from bad placement', () => {
  const own = 'own.example.com'
  const base = { text: own, hasFoot: true, open: true, visible: true, top: 164, bottom: 220, footTop: 232, footBottom: 299,
    hits: [{ type: 'button', reachable: true }, { type: 'submit', reachable: true }] }
  expect(assessOwnNotice([], own).state).toBe('missing')
  expect(assessOwnNotice([{ ...base, text: 'foreign.example.com' }], own).state).toBe('missing')
  expect(assessOwnNotice([{ ...base, open: false }], own).state).toBe('closed')
  expect(assessOwnNotice([{ ...base, visible: false }], own).state).toBe('outside-viewport')
  expect(assessOwnNotice([{ ...base, hits: [] }], own).state).toBe('missing-actions')
  expect(assessOwnNotice([{ ...base, bottom: 245 }], own).state).toBe('overlap')
  expect(assessOwnNotice([{ ...base, hits: [{ type: 'button', reachable: false }, { type: 'submit', reachable: false }] }], own).state).toBe('blocked')
  expect(assessOwnNotice([base], own).state).toBe('valid')
})

test('overlapping certificate sources keep current CA actions reachable', async ({ page, api }) => {
  const ca = await createCA(api)
  const first = `${uid('overlap-a')}.example.com`, second = `${uid('overlap-b')}.example.com`, third = `${uid('overlap-c')}.example.com`
  await page.setViewportSize({ width: 1280, height: 800 })
  const connected = page.waitForEvent('websocket', (ws) => ws.url().includes('/socket.io'))
    .then(async (ws) => { await ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes('"connected"'), timeout: 30_000 }); return ws })
  await page.goto('/cas')
  const ws = await connected
  const opener = page.locator('[data-action=create-ca]').first()
  await opener.click()
  const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
  await expect(dialog).toBeVisible()
  await dialog.locator('#ca-cn').fill(`${uid('new-ca')}.example.com`)
  await watchNoticeSamples(page, 'dialog[data-testid=create-ca-dialog]', CA_FOOT)
  const observations = () => page.evaluate(() => (window as any).__g0818NoticeSamples)
  const firstReceived = ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes(first) })
  await issueCert(api, ca.id, { cn: first })
  await firstReceived
  const firstAt = Date.now()
  await page.setViewportSize({ width: 390, height: 320 })
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
  await page.evaluate(() => (window as any).__g0818CaptureNotice?.())
  const before = (await observations()).at(-1)
  console.info('G0819_PARALLEL_BEFORE', JSON.stringify({ first, second, before }))
  const secondReceived = ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes(second) })
  const thirdReceived = ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes(third) })
  let sourceRunning = true
  let secondAt = 0, pointerAt = 0, thirdAt = 0
  const source = (async () => {
    try {
      await issueCert(api, ca.id, { cn: second })
      await new Promise((resolve) => setTimeout(resolve, 2000))
      await issueCert(api, ca.id, { cn: third })
    } finally { sourceRunning = false }
  })()
  try {
    await secondReceived
    secondAt = Date.now()
    const samples = await observations()
    const firstIndex = samples.findIndex((sample) => sample.text?.includes(first))
    const secondIndex = samples.findIndex((sample) => sample.text?.includes(second))
    console.info('G0819_PARALLEL_TIMELINE', JSON.stringify({ first, second, firstIndex, secondIndex, samples }))
    const cancel = dialog.locator(CA_FOOT).locator('button[type=button]')
    await expect.poll(() => dialog.evaluate((d, selector) => {
      const notice = d.querySelector('#toast.visible'), foot = d.querySelector(selector)
      if (!notice || !foot) return false
      const t = notice.getBoundingClientRect(), f = foot.getBoundingClientRect()
      const hits = [...foot.querySelectorAll('button')].map((button) => {
        const r = button.getBoundingClientRect(), hit = document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)
        return !!hit && button.contains(hit)
      })
      return notice.matches(':popover-open') && t.top >= 0 && t.bottom <= innerHeight && t.bottom < f.top && hits.length === 2 && hits.every(Boolean)
    }, CA_FOOT)).toBe(true)
    await captureCancelAtPointer(dialog, CA_FOOT)
    await cancel.click()
    const pointer = await page.evaluate(() => (window as any).__g0818Pointer)
    pointerAt = pointer?.at || 0
    console.info('G0819_PARALLEL_POINTER', JSON.stringify({ pointer, sourceRunning, third }))
    expect(pointer?.open && pointer?.visible && !!pointer?.text && sourceRunning, JSON.stringify(pointer)).toBe(true)
    expect(pointer.hits).toEqual([{ type: 'button', reachable: true }, { type: 'submit', reachable: true }])
    await expect(dialog).toBeHidden()
    await expect(opener).toBeFocused()
  } finally {
    await source
    await thirdReceived
    thirdAt = Date.now()
    console.info('G0819_PARALLEL_SOURCE_ORDER', JSON.stringify({ firstAt, secondAt, pointerAt, thirdAt }))
  }
  expect(firstAt).toBeLessThan(secondAt)
  expect(secondAt).toBeLessThan(pointerAt)
  expect(pointerAt).toBeLessThan(thirdAt)
})

// Four real API events remain live during the click. Another worker may replace
// the displayed notice, so own delivery and current pointer access are separate.
test('a paced active certificate source permits a real CA Cancel click', async ({ page, api }) => {
  test.setTimeout(60_000)
  const ca = await createCA(api)
  const prefix = uid('foot-paced')
  await page.setViewportSize({ width: 390, height: 844 })
  const connected = page.waitForEvent('websocket', (ws) => ws.url().includes('/socket.io'))
    .then((ws) => ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes('"connected"'), timeout: 30_000 }))
  await page.goto('/cas')
  await connected
  const opener = page.locator('[data-action=create-ca]').first()
  await opener.click()
  const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
  await expect(dialog).toBeVisible()
  await dialog.locator('#ca-cn').fill(`${uid('new-ca')}.example.com`)
  await watchNoticeSamples(page, 'dialog[data-testid=create-ca-dialog]', CA_FOOT)
  let done = false
  const times: number[] = []
  const started = Date.now()
  const source = (async () => {
    try {
      for (let i = 0; i < 4; i++) {
        await issueCert(api, ca.id, { cn: `${prefix}-${i}.example.com` })
        times.push(Date.now() - started)
        if (i < 3) await new Promise((resolve) => setTimeout(resolve, 500))
      }
    } finally { done = true }
  })()
  try {
    const observations = () => page.evaluate(() => (window as any).__g0818NoticeSamples)
    await expect.poll(async () => (await observations()).some((sample) => sample.text?.includes(prefix))).toBe(true)
    const own = assessOwnNotice(await observations(), prefix)
    console.info('G0818_PACED_OWN', JSON.stringify({ ...own, count: times.length, sourceRunning: !done }))
    expect(own.state, JSON.stringify(own)).toBe('valid')
    const foot = dialog.locator(CA_FOOT)
    const cancel = foot.locator('button[type=button]')
    await expect(foot.locator('button[type=submit]')).toBeEnabled()
    await cancel.click({ trial: true })
    await expect.poll(() => dialog.evaluate((d, selector) => {
      const toast = d.querySelector('#toast.visible'), foot = d.querySelector(selector)
      if (!toast || !foot) return false
      const t = toast.getBoundingClientRect(), f = foot.getBoundingClientRect()
      const hits = [...foot.querySelectorAll('button')].map((button) => {
        const r = button.getBoundingClientRect(), hit = document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)
        return !!hit && button.contains(hit)
      })
      return toast.matches(':popover-open') && t.top >= 0 && t.bottom <= innerHeight && t.bottom < f.top && hits.length === 2 && hits.every(Boolean)
    }, CA_FOOT)).toBe(true)
    await captureCancelAtPointer(dialog, CA_FOOT)
    await cancel.click()
    const pointer = await page.evaluate(() => (window as any).__g0818Pointer)
    console.info('G0818_PACED_POINTER', JSON.stringify({ own: pointer?.text?.includes(prefix), ...pointer,
      count: times.length, elapsed: Date.now() - started, sourceRunning: !done }))
    expect(pointer?.open && pointer?.visible && !!pointer?.text && !done).toBe(true)
    expect(pointer?.hits).toEqual([{ type: 'button', reachable: true }, { type: 'submit', reachable: true }])
    await expect(dialog).toBeHidden()
    await expect(opener).toBeFocused()
    expect(done).toBe(false)
    console.info('G0818_PACED_CLICK', JSON.stringify({ count: times.length, elapsed: Date.now() - started, sourceRunning: !done }))
  } finally { await source }
  console.info('G0817_PACED_SOURCE', JSON.stringify({ count: times.length, times, elapsed: Date.now() - started }))
  expect(times).toHaveLength(4)
  await page.evaluate(() => (window as any).__g0818StopNotices?.())
})

// A narrow confirmation uses the default placement when its foot is clear of the toast.
test('a short confirmation keeps its actions and a live notice usable', { tag: '@notices' }, async ({ page, api }) => {
  const ca = await createCA(api)
  const csrCn = `${uid('short-dialog')}.example.com`
  const certCn = `${uid('short-notice')}.example.com`
  const csr = await api.post('/csrs', { cn: csrCn, key_type: 'RSA 2048' })
  await page.setViewportSize({ width: 1600, height: 900 })
  const connected = page.waitForEvent('websocket', (ws) => ws.url().includes('/socket.io'))
    .then((ws) => ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes('"connected"'), timeout: 30_000 }))
  await page.goto('/csrs')
  await connected
  await page.getByRole('main').getByRole('row').filter({ hasText: csrCn }).locator('.entity-name').click()
  const panel = page.locator('#inspector')
  await expect(panel.getByText(csrCn).first()).toBeVisible()
  const actions = panel.getByRole('button', { name: /^Other actions for CSR-/ })
  const actionName = await actions.getAttribute('aria-label')
  expect(actionName).toMatch(/^Other actions for CSR-\d+$/)
  await actions.click()
  const menu = page.getByRole('menu', { name: actionName! })
  await expect(menu.getByRole('menuitem', { name: 'Delete', exact: true })).toBeVisible()
  await menu.getByRole('menuitem', { name: 'Delete', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: `Delete “${csrCn}”?` })
  await expect(dialog).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await watchNoticeSamples(page, 'dialog[open]', '.modal-actions:last-child')
  await issueCert(api, ca.id, { cn: certCn })
  const observations = () => page.evaluate(() => (window as any).__g0818NoticeSamples)
  await expect.poll(async () => (await observations()).some((sample) => sample.text?.includes(certCn))).toBe(true)
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
  const event = assessOwnNotice(await observations(), certCn)
  expect(event.state, JSON.stringify(event)).toBe('valid')
  expect(event.sample.hits.every((hit) => hit.reachable)).toBe(true)
  const state = await dialog.evaluate((d, cn) => {
    const notice = d.querySelector('#toast.visible'), foot = d.querySelector('.modal-actions:last-child')
    const t = notice?.getBoundingClientRect(), f = foot?.getBoundingClientRect()
    const hits = [...(foot?.querySelectorAll('button') || [])].map((button) => {
      const r = button.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
      return { name: button.textContent?.trim(), reachable: !!hit && button.contains(hit) }
    })
    return { matches: !!notice?.textContent?.includes(cn), open: !!notice?.matches(':popover-open'),
      visible: !!t && t.top >= 0 && t.bottom <= innerHeight, outsideFoot: !!t && !!f && (t.bottom <= f.top || t.top >= f.bottom), hits }
  }, certCn)
  expect(state.open && state.visible && state.outsideFoot).toBe(true)
  expect(state.hits).toEqual([{ name: 'Cancel', reachable: true }, { name: 'Delete', reachable: true }])
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toBeHidden()
  expect((await api.get(`/csrs/${csr.id}`)).common_name).toBe(csrCn)
})

// Resize and line wrapping change the popover height while the modal and its actions remain open.
test('a wrapped certificate notice repositions above the CA foot on resize', { tag: '@notices' }, async ({ page, api }) => {
  const ca = await createCA(api)
  const cn = `${uid('wrapped')}-${'x'.repeat(24)}.example.com`
  await page.setViewportSize({ width: 1280, height: 800 })
  const connected = page.waitForEvent('websocket', (ws) => ws.url().includes('/socket.io'))
    .then((ws) => ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes('"connected"'), timeout: 30_000 }))
  await page.goto('/cas')
  await connected
  await page.locator('[data-action=create-ca]').first().click()
  const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
  await expect(dialog).toBeVisible()
  await dialog.locator('#ca-cn').fill(`${uid('new-ca')}.example.com`)
  await watchNoticeSamples(page, 'dialog[data-testid=create-ca-dialog]', CA_FOOT)
  await issueCert(api, ca.id, { cn })
  const observations = () => page.evaluate(() => (window as any).__g0818NoticeSamples)
  await expect.poll(async () => (await observations()).some((sample) => sample.text?.includes(cn))).toBe(true)
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
  const own = assessOwnNotice(await observations(), cn)
  expect(own.state, JSON.stringify(own)).toBe('valid')
  await page.setViewportSize({ width: 390, height: 320 })
  await expect.poll(() => dialog.evaluate((d, selector) => {
    const notice = d.querySelector('#toast.visible'), foot = d.querySelector(selector)
    if (!notice || !foot) return false
    const t = notice.getBoundingClientRect(), f = foot.getBoundingClientRect()
    return notice.matches(':popover-open') && t.top >= 0 && t.bottom <= innerHeight && t.bottom < f.top
  }, CA_FOOT)).toBe(true)
  const state = await dialog.evaluate((d, { selector, cn }) => {
    const foot = d.querySelector(selector), notice = d.querySelector('#toast.visible')
    const f = foot?.getBoundingClientRect(), t = notice?.getBoundingClientRect()
    const hits = [...(foot?.querySelectorAll('button') || [])].map((button) => {
      const r = button.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
      return !!hit && button.contains(hit)
    })
    const field = d.querySelector('#ca-cn')
    const r = field?.getBoundingClientRect(), fieldHit = r && document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)
    return { own: !!notice?.textContent?.includes(cn), open: !!notice?.matches(':popover-open'), height: t?.height,
      above: !!t && !!f && t.bottom < f.top, visible: !!t && t.top >= 0 && t.bottom <= innerHeight,
      fieldReachable: !!field && !!fieldHit && field.contains(fieldHit), hits }
  }, { selector: CA_FOOT, cn })
  console.info('G0819_WRAPPED_RESIZE', JSON.stringify({ cn, ...state }))
  expect(state.own && state.open && state.visible && state.above && state.fieldReachable, JSON.stringify(state)).toBe(true)
  expect(state.height).toBeGreaterThan(40)
  expect(state.hits).toEqual([true, true])
  await dialog.locator(CA_FOOT).locator('button[type=button]').click()
  await expect(dialog).toBeHidden()
})

test('a second certificate notice replaces the first without covering CA actions', { tag: '@notices' }, async ({ page, api }) => {
  const ca = await createCA(api)
  const first = `${uid('notice-a')}.example.com`, second = `${uid('notice-b')}.example.com`
  await page.setViewportSize({ width: 1280, height: 800 })
  const connected = page.waitForEvent('websocket', (ws) => ws.url().includes('/socket.io'))
    .then((ws) => ws.waitForEvent('framereceived', { predicate: (f) => String(f.payload).includes('"connected"'), timeout: 30_000 }))
  await page.goto('/cas')
  await connected
  const opener = page.locator('[data-action=create-ca]').first()
  await opener.click()
  const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
  await expect(dialog).toBeVisible()
  await dialog.locator('#ca-cn').fill(`${uid('new-ca')}.example.com`)
  await watchNoticeSamples(page, 'dialog[data-testid=create-ca-dialog]', CA_FOOT)
  const observations = () => page.evaluate(() => (window as any).__g0818NoticeSamples)
  await issueCert(api, ca.id, { cn: first })
  await expect.poll(async () => assessOwnNotice(await observations(), first).state).toBe('valid')
  await page.setViewportSize({ width: 390, height: 320 })
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
  await page.evaluate(() => (window as any).__g0818CaptureNotice?.())
  const before = await observations()
  const firstAtResize = before.at(-1)
  console.info('G0819_REPLACEMENT_BEFORE', JSON.stringify({ first, second, firstAtResize }))
  expect(firstAtResize.text?.includes(first) && firstAtResize.open && firstAtResize.visible, JSON.stringify(firstAtResize)).toBe(true)
  await issueCert(api, ca.id, { cn: second })
  await expect.poll(async () => assessOwnNotice(await observations(), second).state).toBe('valid')
  const samples = await observations()
  const firstIndex = samples.findIndex((sample) => sample.text?.includes(first))
  const secondIndex = samples.findIndex((sample) => sample.text?.includes(second))
  console.info('G0819_REPLACEMENT_TIMELINE', JSON.stringify({ first, second, firstIndex, secondIndex, samples }))
  expect(firstIndex).toBeGreaterThanOrEqual(0)
  expect(secondIndex).toBeGreaterThan(firstIndex)
  const current = samples.at(-1)
  expect(current.text?.includes(second) && !current.text?.includes(first) && current.open && current.visible, JSON.stringify(current)).toBe(true)
  expect(current.bottom).toBeLessThan(current.footTop)
  expect(current.hits).toEqual([{ type: 'button', reachable: true }, { type: 'submit', reachable: true }])
  await captureCancelAtPointer(dialog, CA_FOOT)
  await dialog.locator(CA_FOOT).locator('button[type=button]').click()
  const pointer = await page.evaluate(() => (window as any).__g0818Pointer)
  console.info('G0819_REPLACEMENT_POINTER', JSON.stringify(pointer))
  expect(pointer?.text?.includes(second) && !pointer?.text?.includes(first) && pointer?.open && pointer?.visible, JSON.stringify(pointer)).toBe(true)
  expect(pointer.hits).toEqual([{ type: 'button', reachable: true }, { type: 'submit', reachable: true }])
  await expect(dialog).toBeHidden()
  await expect(opener).toBeFocused()
})
