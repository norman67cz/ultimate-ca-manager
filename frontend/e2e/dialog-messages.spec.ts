import { test, expect, createCA, uid } from './support/fixtures'
import type { Locator, Page } from '@playwright/test'

// The element the browser hits at the centre of `target`: inside it, the target is on top and not inert
async function hitInside(page: Page, target: Locator) {
  const box = await target.boundingBox()
  expect(box).toBeTruthy()
  return page.evaluate(([x, y, id]) => {
    const hit = document.elementFromPoint(x, y)
    return !!hit && !!hit.closest(`#${id}`)
  }, [box!.x + box!.width / 2, box!.y + box!.height / 2, await target.getAttribute('id')] as const)
}

test('the error of a form dialog shows in the dialog, above its buttons (#456)', { tag: '@notices' }, async ({ page, api }) => {
  void api // signs the page in
  await page.route('**/api/v2/templates', (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 409, contentType: 'application/problem+json',
      body: JSON.stringify({ status: 409, detail: 'E2E: a template of this name exists', message: 'E2E: a template of this name exists' }) })
    : route.fallback())
  await page.goto('/templates')
  await page.getByRole('main').getByRole('button', { name: 'Create Template', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Create Template' })
  await dialog.getByLabel('Template Name').fill(uid('tpl'))
  await dialog.getByRole('button', { name: 'Create', exact: true }).click()

  const alert = dialog.getByRole('alert')
  await expect(alert).toHaveText(/E2E: a template of this name exists/)
  await expect(dialog.locator('.modal-actions').last().getByRole('alert')).toBeVisible()
  await expect(page.locator('#toast')).not.toHaveClass(/visible/)
  // Readable where it is: nothing covers it
  await alert.evaluate((el) => { el.id = 'e2e-dialog-alert' })
  expect(await hitInside(page, alert)).toBe(true)
  // Its close button at the right edge of the message, however short the text
  const [bar, cross] = await Promise.all([alert.boundingBox(), alert.getByRole('button', { name: 'Close the message' }).boundingBox()])
  expect(bar!.x + bar!.width - (cross!.x + cross!.width)).toBeLessThanOrEqual(12)
  await alert.getByRole('button', { name: 'Close the message' }).click()
  await expect(alert).toHaveCount(0)
  await expect(dialog).toBeVisible()
})

test('a toast raised before a dialog opens stays above it and its button answers (#456)', { tag: '@notices' }, async ({ page, api }) => {
  const ca = await createCA(api)
  let publishes = 0
  await page.route(`**/api/v2/crl/${ca.id}/regenerate`, (route) => {
    publishes += 1
    return route.fulfill({ status: 500, contentType: 'application/problem+json',
      body: JSON.stringify({ status: 500, detail: 'E2E: publication failed', message: 'E2E: publication failed' }) })
  })
  // The queue shows six rows: this CA's row comes first, ahead of other tests' CAs on the shared instance
  await page.route('**/api/v2/dashboard/queue**', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    const items = body?.data?.items
    if (Array.isArray(items)) body.data.items = [...items.filter((i) => i.label === ca.common_name), ...items.filter((i) => i.label !== ca.common_name)]
    return route.fulfill({ response, json: body })
  })
  await page.goto('/')
  const queue = page.getByRole('region', { name: 'To handle' })
  const publish = queue.getByRole('button', { name: `Publish now ${ca.common_name}`, exact: true }).first()
  await expect(publish).toBeVisible()
  // A card loading above moves the others between press and release: every card has loaded first
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  await publish.click()
  const toast = page.locator('#toast')
  await expect(toast).toHaveText(/E2E: publication failed/)
  await expect.poll(() => publishes).toBe(1)

  await page.getByRole('button', { name: 'Help', exact: true }).first().click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  // Drawn in the dialog, in the top layer above it
  await expect(dialog.locator('#toast')).toHaveCount(1)
  expect(await toast.evaluate((el) => el.matches(':popover-open'))).toBe(true)
  const retry = toast.locator('#toast-retry')
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(toast).toBeVisible()
  const placement = await toast.evaluate((line) => {
    const r = line.getBoundingClientRect()
    return { visible: r.top >= 0 && r.bottom <= innerHeight, bottom: Math.round(innerHeight - r.bottom) }
  })
  expect(placement.visible && placement.bottom >= 0).toBe(true)
  await expect(toast).toHaveText(/E2E: publication failed/)
  expect(await hitInside(page, retry)).toBe(true)
  await retry.click()
  await expect.poll(() => publishes).toBe(2)
  await expect(dialog).toBeVisible()
  // Closed by its own button, the dialog stays
  await expect(toast).toHaveText(/E2E: publication failed/)
  const close = toast.locator('#toast-close')
  expect(await hitInside(page, close)).toBe(true)
  await close.click()
  await expect(toast).not.toHaveText(/E2E: publication failed/)
  await expect(dialog).toBeVisible()
})

test('a long action notice remains readable and actionable at phone height', { tag: '@notices' }, async ({ page, api }) => {
  const ca = await createCA(api)
  const detail = 'The certificate authority is unavailable and the operation may be retried after reviewing the audit record. '.repeat(5)
  let attempts = 0
  await page.route(`**/api/v2/crl/${ca.id}/regenerate`, (route) => {
    attempts += 1
    const message = `E2E: publication failed attempt ${attempts} ${detail}`
    return route.fulfill({ status: 500, contentType: 'application/problem+json',
      body: JSON.stringify({ status: 500, detail: message, message }) })
  })
  await page.route('**/api/v2/dashboard/queue**', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    const items = body?.data?.items
    if (Array.isArray(items)) body.data.items = [...items.filter((i) => i.label === ca.common_name), ...items.filter((i) => i.label !== ca.common_name)]
    return route.fulfill({ response, json: body })
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  const publish = page.getByRole('region', { name: 'To handle' })
    .getByRole('button', { name: `Publish now ${ca.common_name}`, exact: true }).first()
  await expect(publish).toBeVisible()
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  await publish.click()
  const toast = page.locator('#toast')
  await expect(toast).toContainText('E2E: publication failed attempt 1')
  await page.getByRole('combobox', { name: 'Navigate' }).selectOption('cas')
  const opener = page.locator('[data-action=create-ca]').first()
  await opener.click()
  const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
  await expect(dialog).toBeVisible()
  const field = dialog.locator('#ca-cn')
  await field.fill(uid('action-field'))
  for (const height of [844, 480, 320]) {
    await page.setViewportSize({ width: 390, height })
    await field.scrollIntoViewIfNeeded()
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    await expect(toast).toContainText('E2E: publication failed attempt 1')
    const state = await dialog.evaluate((d) => {
      const line = d.querySelector('#toast.visible'), foot = d.querySelector(':scope > .modal-body > form > .modal-actions:last-child')
      const t = line?.getBoundingClientRect(), f = foot?.getBoundingClientRect(), input = d.querySelector('#ca-cn')
      const hit = (el: Element | null | undefined) => {
        if (!el) return false
        const r = el.getBoundingClientRect(), point = document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)
        return !!point && el.contains(point)
      }
      return { own: !!line?.textContent?.includes('E2E: publication failed attempt 1'),
        open: !!line?.matches(':popover-open'), top: t?.top, bottom: t?.bottom, footTop: f?.top,
        retry: hit(line?.querySelector('#toast-retry')), close: hit(line?.querySelector('#toast-close')),
        buttons: [...(foot?.querySelectorAll('button') || [])].map(hit),
        focusedField: document.activeElement === input && hit(input),
        scrollable: !!line && line.scrollHeight > line.clientHeight && getComputedStyle(line).overflowY === 'auto' }
    })
    console.info('G0819_ACTION_PLACEMENT', JSON.stringify({ height, ...state }))
    expect(state.own && state.open && state.top! >= 0 && state.bottom! <= height && state.bottom! < state.footTop!, JSON.stringify(state)).toBe(true)
    expect(state.retry && state.close && state.focusedField && state.buttons.length === 2 && state.buttons.every(Boolean), JSON.stringify(state)).toBe(true)
    if (height === 320) expect(state.scrollable).toBe(true)
  }
  await page.keyboard.press('F8')
  await expect(toast).toBeFocused()
  await page.keyboard.press('PageDown')
  await expect.poll(() => toast.evaluate((line) => line.scrollTop)).toBeGreaterThan(0)
  const afterKey = await toast.evaluate((line) => line.scrollTop)
  const box = await toast.boundingBox()
  await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2)
  await page.mouse.wheel(0, 1000)
  await expect.poll(() => toast.evaluate((line) => line.scrollTop)).toBeGreaterThan(afterKey)
  await expect(toast).toContainText(detail.trim())
  await page.mouse.wheel(0, -1000)
  await expect.poll(() => toast.evaluate((line) => line.scrollTop)).toBe(0)
  const retry = toast.locator('#toast-retry')
  expect(await hitInside(page, retry)).toBe(true)
  await retry.evaluate((button) => button.addEventListener('pointerdown', () => {
    const line = button.closest('#toast')!, r = line.getBoundingClientRect()
    ;(window as any).__g0819RetryPointer = { at: Date.now(), text: line.textContent, open: line.matches(':popover-open'),
      visible: r.top >= 0 && r.bottom <= innerHeight, retry: button.getBoundingClientRect().toJSON() }
  }, { once: true }))
  await retry.click()
  const retryPointer = await page.evaluate(() => (window as any).__g0819RetryPointer)
  console.info('G0819_RETRY_POINTER', JSON.stringify(retryPointer))
  expect(retryPointer?.text?.includes('attempt 1') && retryPointer?.open && retryPointer?.visible).toBe(true)
  await expect.poll(() => attempts).toBe(2)
  await expect(toast).toContainText('E2E: publication failed attempt 2')
  const close = toast.locator('#toast-close')
  expect(await hitInside(page, close)).toBe(true)
  await close.evaluate((button) => button.addEventListener('pointerdown', () => {
    const line = button.closest('#toast')!, r = line.getBoundingClientRect()
    ;(window as any).__g0819ClosePointer = { at: Date.now(), text: line.textContent, open: line.matches(':popover-open'),
      visible: r.top >= 0 && r.bottom <= innerHeight, close: button.getBoundingClientRect().toJSON() }
  }, { once: true }))
  await close.click()
  const closePointer = await page.evaluate(() => (window as any).__g0819ClosePointer)
  console.info('G0819_CLOSE_POINTER', JSON.stringify(closePointer))
  expect(closePointer?.text?.includes('attempt 2') && closePointer?.open && closePointer?.visible).toBe(true)
  await expect(toast).not.toContainText('E2E: publication failed attempt 2')
  await expect(dialog).toBeVisible()
  await dialog.locator('.modal-actions').last().locator('button[type=button]').click()
  await expect(dialog).toBeHidden()
  await expect(opener).toBeFocused()
})
