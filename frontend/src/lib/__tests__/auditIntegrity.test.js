import { describe, it, expect } from 'vitest'
import { integrityMessage } from '../auditIntegrity'

describe('integrityMessage', () => {
  it('names the entry an unsealed write broke the chain at', () => {
    const m = integrityMessage({ valid: false, status: 'broken', first_error_id: 42,
      first_error_code: 'not_sealed_by_key', error_count: 3 })
    expect(m).toEqual({ level: 'error', key: 'audit.integrityUnsealedAfterKey', params: { id: 42, errors: 3 } })
  })

  it('names the entry any other break is at', () => {
    const m = integrityMessage({ valid: false, status: 'broken', first_error_id: 7,
      first_error_code: 'tampered', errors: [{}] })
    expect(m.key).toBe('audit.integrityBroken')
    expect(m.params).toEqual({ id: 7, errors: 1 })
  })

  it('warns, not succeeds, when the log is not protected', () => {
    const m = integrityMessage({ valid: true, status: 'unprotected', checked: 10,
      protection: { key_available: false, not_attested: 10 } })
    expect(m.level).toBe('warning')
    expect(m.key).toBe('audit.integrityUnprotected')
  })

  it('warns when the key changed without this server recording it', () => {
    const m = integrityMessage({ valid: true, status: 'unprotected', checked: 9,
      protection: { key_rotation_id: 6, rotation_attested: false, not_attested: 5 } })
    expect(m).toEqual({ level: 'warning', key: 'audit.integrityRotationUnattested',
      params: { rotation: 6, older: 5 } })
  })

  it('says where a key rotation re-anchored the chain', () => {
    const m = integrityMessage({ valid: true, status: 'intact', checked: 9,
      protection: { protected_from_id: 5, key_rotation_id: 6, not_attested: 4, protected: 5 } })
    expect(m).toEqual({ level: 'success', key: 'audit.integrityIntactRotated',
      params: { id: 5, rotation: 6, older: 4 } })
  })

  it('reports a fully attested log as verified', () => {
    const m = integrityMessage({ valid: true, status: 'intact', checked: 3,
      protection: { protected_from_id: 1, not_attested: 0, protected: 3 } })
    expect(m).toEqual({ level: 'success', key: 'audit.integrityVerified', params: { count: 3 } })
  })

  it('warns about unverifiable object links while preserving the intact chain result', () => {
    const m = integrityMessage({ valid: true, status: 'intact', checked: 9,
      protection: { protected_from_id: 5, key_rotation_id: 6, not_attested: 4, protected: 5,
        foreign_resource_status: 'unverifiable' } })
    expect(m).toEqual({ level: 'warning', key: 'audit.integrityObjectLinksUnverifiable',
      chain: { level: 'success', key: 'audit.integrityIntactRotated', params: { id: 5, rotation: 6, older: 4 } } })
  })

  it('reports an object-link integrity error when the chain itself is intact', () => {
    const m = integrityMessage({ valid: true, status: 'intact', checked: 3,
      protection: { foreign_resource_status: 'broken' } })
    expect(m).toEqual({ level: 'error', key: 'audit.integrityObjectLinksBroken',
      chain: { level: 'success', key: 'audit.integrityVerified', params: { count: 3 } } })
  })

  it('preserves a specific chain failure even when object-link verification fails too', () => {
    const m = integrityMessage({ valid: false, status: 'broken', first_error_id: 42,
      first_error_code: 'not_sealed_by_key', error_count: 1, protection: { foreign_resource_status: 'broken' } })
    expect(m).toEqual({ level: 'error', key: 'audit.integrityUnsealedAfterKey', params: { id: 42, errors: 1 } })
  })

  it('keeps the existing chain presentation with verified object links', () => {
    const m = integrityMessage({ valid: true, status: 'unprotected', checked: 7,
      protection: { foreign_resource_status: 'verified', not_attested: 5 } })
    expect(m).toEqual({ level: 'warning', key: 'audit.integrityUnprotected', params: { count: 7, unprotected: 5 } })
  })
})
