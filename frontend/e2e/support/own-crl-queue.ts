import type { Page } from '@playwright/test'

type QueueItem = { kind: string; tier: string; id: number; label: string; due_at: string; href_hint: string }
type QueueData = { items: QueueItem[]; counts: Record<string, number>; total: number; [key: string]: unknown }
type QueueResponse = { data: QueueData; [key: string]: unknown }
type OwnCA = { id: number; common_name: string }

/** Put this test's real CA on its dashboard page, even when the API's first 100 rows omit it. */
export function queueWithOwnCrl(body: QueueResponse, ca: OwnCA): QueueResponse {
  const data = body?.data
  if (!data || !Array.isArray(data.items) || !data.counts || !Number.isInteger(data.total) ||
      !Number.isInteger(ca.id) || ca.id <= 0 || !ca.common_name) throw new Error('Invalid dashboard queue fixture input')
  const own = data.items.filter((item) => item.id === ca.id && (item.kind === 'crl_missing' || item.kind === 'crl_due'))
  if (own.length > 1 || (own.length === 1 && own[0].label !== ca.common_name)) {
    throw new Error('Ambiguous own CA in dashboard queue')
  }
  const item: QueueItem = own[0] || {
    kind: 'crl_missing', tier: 'critical', id: ca.id, label: ca.common_name,
    due_at: new Date().toISOString(), href_hint: `/crl-ocsp?ca=${ca.id}`,
  }
  const counted = own.length === 1 || (data.total > data.items.length && Number(data.counts.crl_missing) > 0)
  const items = [item, ...data.items.filter((entry) => entry !== own[0])].slice(0, 100)
  const counts = { ...data.counts, crl_missing: Number(data.counts.crl_missing || 0) + (own.length || counted ? 0 : 1) }
  const total = data.total + (own.length || counted ? 0 : 1)
  return { ...body, data: { ...data, items, counts, total } }
}

/** Route only this page's dashboard queue GETs; its cards can fetch the same queue twice. */
export async function installOwnCrlQueue(page: Page, ca: OwnCA) {
  await page.route('**/api/v2/dashboard/queue?*', async (route) => {
    const request = route.request(), url = new URL(request.url())
    if (request.method() !== 'GET' || url.pathname !== '/api/v2/dashboard/queue' ||
        url.searchParams.get('limit') !== '100' || url.searchParams.has('kind') ||
        new URL(page.url()).pathname !== '/') {
      return route.fallback()
    }
    const response = await route.fetch()
    if (!response.ok()) throw new Error(`Dashboard queue returned ${response.status()}`)
    const original = await response.json() as QueueResponse
    const prepared = queueWithOwnCrl(original, ca)
    return route.fulfill({ response, json: prepared })
  })
}
