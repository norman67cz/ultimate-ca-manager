import { describe, expect, it } from 'vitest'
import { queueWithOwnCrl } from '../../e2e/support/own-crl-queue'

const own = { id: 501, common_name: 'own-ca' }
const foreign = (id, label = `ca-${id}`) => ({ kind: 'crl_missing', tier: 'critical', id,
  label, due_at: '2026-01-01T00:00:00Z', href_hint: `/crl-ocsp?ca=${id}` })
const body = (items, total = items.length, missing = items.length) => ({ status: 'ok', data: {
  items, total, counts: { crl_missing: missing }, filter_hints: { manual_renewal_due: { renewal: 'manual_renewal_due' } },
} })

describe('own CA dashboard queue fixture', () => {
  it('makes the own CA actionable in an empty queue without altering the input', () => {
    const input = body([], 0, 0), output = queueWithOwnCrl(input, own)
    expect(output.data.items).toEqual([{ kind: 'crl_missing', tier: 'critical', id: 501, label: 'own-ca',
      due_at: expect.any(String), href_hint: '/crl-ocsp?ca=501' }])
    expect(output.data.total).toBe(1)
    expect(output.data.counts.crl_missing).toBe(1)
    expect(input.data.items).toEqual([])
  })

  it('replaces the full first page when the own CA is the 101st critical item', () => {
    const items = Array.from({ length: 100 }, (_, i) => foreign(i + 1, i === 0 ? 'own-ca' : undefined))
    const input = body(items, 101, 101)
    expect(items.filter((i) => i.id === own.id && i.label === own.common_name)).toHaveLength(0)
    const output = queueWithOwnCrl(input, own)
    expect(output.data.items).toHaveLength(100)
    expect(output.data.items[0]).toMatchObject({ kind: 'crl_missing', tier: 'critical', id: 501,
      label: 'own-ca', href_hint: '/crl-ocsp?ca=501' })
    expect(output.data.items.filter((i) => i.id === own.id)).toHaveLength(1)
    expect(output.data.items[1]).toEqual(items[0])
    expect(output.data.total).toBe(101)
    expect(output.data.counts.crl_missing).toBe(101)
  })

  it('moves an already returned own item without duplicating it or changing counts', () => {
    const input = body([foreign(17), foreign(501, 'own-ca')])
    const output = queueWithOwnCrl(input, own)
    expect(output.data.items.map((i) => i.id)).toEqual([501, 17])
    expect(output.data.total).toBe(2)
    expect(output.data.counts.crl_missing).toBe(2)
  })

  it('rejects a matching ID with the wrong name and leaves a similar foreign name untouched', () => {
    expect(() => queueWithOwnCrl(body([foreign(501, 'another-ca')]), own)).toThrow('Ambiguous')
    const output = queueWithOwnCrl(body([foreign(502, 'own-ca')]), own)
    expect(output.data.items.map((i) => i.id)).toEqual([501, 502])
  })

  it('rejects malformed or partial queue responses', () => {
    expect(() => queueWithOwnCrl({ data: { items: [] } }, own)).toThrow('Invalid')
  })
})

it('prepares every dashboard GET while leaving other pages and request shapes to the server', async () => {
  const { installOwnCrlQueue } = await import('../../e2e/support/own-crl-queue')
  let callback, path = '/', adapted = 0, fallback = 0
  const page = { url: () => `https://test.invalid${path}`, route: async (_pattern, handler) => { callback = handler } }
  await installOwnCrlQueue(page, own)
  const makeRoute = (method, url) => ({
    request: () => ({ method: () => method, url: () => `https://test.invalid${url}` }),
    fetch: async () => ({ ok: () => true, json: async () => body([], 0, 0) }),
    fulfill: ({ json }) => { adapted++; expect(json.data.items[0].id).toBe(own.id) },
    fallback: () => { fallback++ },
  })
  await callback(makeRoute('GET', '/api/v2/dashboard/queue?limit=100'))
  await callback(makeRoute('GET', '/api/v2/dashboard/queue?limit=100'))
  await callback(makeRoute('POST', '/api/v2/dashboard/queue?limit=100'))
  await callback(makeRoute('GET', '/api/v2/dashboard/queue?limit=10'))
  await callback(makeRoute('GET', '/api/v2/dashboard/queue?limit=100&kind=ca_expiring'))
  path = '/cas'
  await callback(makeRoute('GET', '/api/v2/dashboard/queue?limit=100'))
  expect([adapted, fallback]).toEqual([2, 4])
})
