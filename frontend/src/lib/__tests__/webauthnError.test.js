import { describe, it, expect } from 'vitest'
import { webAuthnErrorKey } from '../webauthnError'

describe('WebAuthn error messages', () => {
  it.each([
    ['TimeoutError', 'auth.securityKeyTimeout'],
    ['AbortError', 'auth.securityKeyInterrupted'],
    ['NotAllowedError', 'auth.securityKeyNotCompleted'],
  ])('maps %s without guessing from a translated browser message', (name, key) => {
    expect(webAuthnErrorKey(new DOMException('localized message', name))).toBe(key)
  })
  it.each([undefined, new Error('cancelled by the server'), { status: 401, name: 'NotAllowedError' }, new DOMException('wrong origin', 'SecurityError')])(
    'leaves other failures to the existing handler', (error) => expect(webAuthnErrorKey(error)).toBeNull(),
  )
})
