/** Browser ceremony errors only; server verification failures keep their existing handling. */
export function webAuthnErrorKey(error) {
  if (error?.status) return null
  switch (error?.name) {
    case 'TimeoutError': return 'auth.securityKeyTimeout'
    case 'AbortError': return 'auth.securityKeyInterrupted'
    // Browsers deliberately do not distinguish cancellation, timeout and unavailable credentials.
    case 'NotAllowedError': return 'auth.securityKeyNotCompleted'
    default: return null
  }
}
