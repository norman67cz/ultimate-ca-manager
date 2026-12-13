import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const api = vi.hoisted(() => ({ post: vi.fn() }))
vi.mock('../apiClient', () => ({ apiClient: api }))
import { authMethodsService as service } from '../auth-methods.service'

const bytes = (...values) => new Uint8Array(values).buffer
const options = (overrides = {}) => ({
  challenge: 'AQID', rpId: 'ucm.homeland', timeout: 60_000, userVerification: 'required',
  allowCredentials: [{ id: '-_8', type: 'public-key', transports: ['usb'] }],
  ...overrides,
})
const credential = (userHandle = bytes(4)) => ({
  id: '-_8', rawId: bytes(251, 255), type: 'public-key',
  response: { authenticatorData: bytes(1), clientDataJSON: bytes(2), signature: bytes(3), userHandle },
})
const serialized = {
  id: '-_8', rawId: '-_8', type: 'public-key',
  response: { authenticatorData: 'AQ', clientDataJSON: 'Ag', signature: 'Aw', userHandle: 'BA' },
}
let get
let finish
const holdPrompt = () => get.mockImplementation(({ signal }) => new Promise((resolve, reject) => {
  finish = resolve
  // Model browsers that still reject with AbortError rather than the signal's reason.
  signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true })
}))

beforeEach(() => {
  vi.useFakeTimers()
  api.post.mockReset()
  get = vi.fn().mockResolvedValue(credential())
  vi.stubGlobal('navigator', { credentials: { get } })
  vi.stubGlobal('PublicKeyCredential', class {})
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('WebAuthn assertion timeout and serialization', () => {
  it.each([60_000, 90_000, 120_000])('honours server timeout %i and aborts only after its grace period', async (timeout) => {
    holdPrompt()
    const result = service.getAssertion(options({ timeout })).catch(error => error)
    const request = get.mock.calls[0][0]
    expect(request.publicKey.timeout).toBe(timeout)
    await vi.advanceTimersByTimeAsync(timeout + 1_999)
    expect(request.signal.aborted).toBe(false)
    await vi.advanceTimersByTimeAsync(1)
    expect(request.signal.aborted).toBe(true)
    expect(await result).toMatchObject({ name: 'TimeoutError' })
    expect(vi.getTimerCount()).toBe(0)
  })

  it.each([undefined, null, 0, -1, NaN, Infinity, -Infinity, '60000', {}, true])(
    'uses 60 seconds for invalid or missing timeout %s', async (timeout) => {
      holdPrompt()
      const result = service.getAssertion(options({ timeout })).catch(error => error)
      const request = get.mock.calls[0][0]
      expect(request.publicKey.timeout).toBe(60_000)
      await vi.advanceTimersByTimeAsync(61_999)
      expect(request.signal.aborted).toBe(false)
      await vi.advanceTimersByTimeAsync(1)
      expect(await result).toMatchObject({ name: 'TimeoutError' })
    },
  )

  it.each([12_000, 15_000, 30_000, 45_000])('allows a PIN ceremony to finish after %i ms', async (delay) => {
    holdPrompt()
    const result = service.getAssertion(options())
    const { signal } = get.mock.calls[0][0]
    await vi.advanceTimersByTimeAsync(delay)
    expect(signal.aborted).toBe(false)
    finish(credential())
    expect(await result).toEqual(serialized)
    expect(vi.getTimerCount()).toBe(0)
    await vi.advanceTimersByTimeAsync(100_000)
    expect(signal.aborted).toBe(false)
  })

  it.each(['required', 'preferred', 'discouraged'])('preserves %s verification, RP ID, conversions and input options', async (userVerification) => {
    const supplied = options({ userVerification, extensions: { appid: 'https://ucm.homeland' } })
    const original = JSON.stringify(supplied)
    expect(await service.getAssertion(supplied)).toEqual(serialized)
    const { publicKey } = get.mock.calls[0][0]
    expect(publicKey).toMatchObject({ rpId: 'ucm.homeland', userVerification, timeout: 60_000,
      extensions: supplied.extensions, allowCredentials: [{ type: 'public-key', transports: ['usb'] }] })
    expect(new Uint8Array(publicKey.challenge)).toEqual(new Uint8Array([1, 2, 3]))
    expect(new Uint8Array(publicKey.allowCredentials[0].id)).toEqual(new Uint8Array([251, 255]))
    expect(JSON.stringify(supplied)).toBe(original)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('preserves null userHandle and optional allowCredentials', async () => {
    get.mockResolvedValue(credential(null))
    const result = await service.getAssertion(options({ allowCredentials: undefined }))
    expect(result).toEqual({ ...serialized, response: { ...serialized.response, userHandle: null } })
    expect(get.mock.calls[0][0].publicKey.allowCredentials).toBeUndefined()
  })

  it.each(['NotAllowedError', 'AbortError', 'SecurityError'])('preserves an early %s and clears its timer', async (name) => {
    const error = new DOMException('Browser refused', name)
    get.mockRejectedValue(error)
    await expect(service.getAssertion(options())).rejects.toBe(error)
    const { signal } = get.mock.calls[0][0]
    expect(vi.getTimerCount()).toBe(0)
    await vi.advanceTimersByTimeAsync(100_000)
    expect(signal.aborted).toBe(false)
  })

  it('clears the timer when credentials.get throws synchronously', async () => {
    get.mockImplementation(() => { throw new TypeError('Invalid options') })
    await expect(service.getAssertion(options())).rejects.toThrow('Invalid options')
    expect(vi.getTimerCount()).toBe(0)
  })

  it('rejects a missing credential and clears the timer', async () => {
    get.mockResolvedValue(null)
    await expect(service.getAssertion(options())).rejects.toThrow('No credential returned')
    expect(vi.getTimerCount()).toBe(0)
  })
})

const routes = [
  ['login', () => service.authenticateWebAuthn('alice'), '/auth/login/webauthn/start', '/auth/login/webauthn/verify', { username: 'alice' }],
  ['unlock', () => service.unlockPasskey(), '/auth/unlock/webauthn/options', '/auth/unlock/webauthn/verify', {}],
  ['login second factor', () => service.login2FAWebAuthn(), '/auth/login/2fa/webauthn/options', '/auth/login/2fa/webauthn/verify', {}],
  ['unlock second factor', () => service.unlock2FAWebAuthn(), '/auth/unlock/2fa/webauthn/options', '/auth/unlock/2fa/webauthn/verify', {}],
]

describe.each(routes)('%s through the shared assertion', (_label, authenticate, start, verify, identity) => {
  const session = { user: { username: 'alice' }, authenticated: true }
  beforeEach(() => {
    api.post.mockImplementation(async (path) => ({ data: path === start ? { options: options() } : session }))
  })

  it('waits for a 45-second ceremony then verifies the serialized assertion on the server', async () => {
    holdPrompt()
    const result = authenticate()
    await vi.advanceTimersByTimeAsync(45_000)
    expect(api.post).toHaveBeenCalledTimes(1)
    expect(api.post).toHaveBeenCalledWith(start, identity)
    expect(get.mock.calls[0][0].signal.aborted).toBe(false)
    finish(credential())
    expect(await result).toEqual(session)
    expect(api.post).toHaveBeenLastCalledWith(verify, { ...identity, response: serialized })
    expect(vi.getTimerCount()).toBe(0)
  })

  it('does not verify a timed-out request and can retry with a fresh signal', async () => {
    holdPrompt()
    const failed = authenticate().catch(error => error)
    await vi.advanceTimersByTimeAsync(62_000)
    expect(await failed).toMatchObject({ name: 'TimeoutError' })
    expect(api.post).toHaveBeenCalledTimes(1)
    get.mockResolvedValue(credential())
    expect(await authenticate()).toEqual(session)
    expect(api.post).toHaveBeenLastCalledWith(verify, { ...identity, response: serialized })
    expect(get.mock.calls[1][0].signal.aborted).toBe(false)
  })

  it('does not verify a browser cancellation', async () => {
    const cancelled = new DOMException('Cancelled', 'NotAllowedError')
    get.mockRejectedValue(cancelled)
    await expect(authenticate()).rejects.toBe(cancelled)
    expect(api.post).toHaveBeenCalledTimes(1)
  })

  it('preserves a server verification refusal', async () => {
    const refusal = Object.assign(new Error('Verification failed'), { status: 401 })
    api.post.mockImplementation(async path => {
      if (path === start) return { data: { options: options() } }
      throw refusal
    })
    await expect(authenticate()).rejects.toBe(refusal)
    expect(vi.getTimerCount()).toBe(0)
  })
})
