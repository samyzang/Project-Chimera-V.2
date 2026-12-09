import { describe, expect, it } from 'vitest'
import type { Payee } from '../src/api/types'
import { TOKEN_ENV_RE, describeRule, payeeReadyAt, percentProblem, tokenEnvProblem } from '../src/lib/treasury'

describe('tokenEnvProblem', () => {
  it('accepts environment variable names in the API pattern', () => {
    expect(tokenEnvProblem('MERCURY_TOKEN_ACME')).toBeNull()
    expect(tokenEnvProblem('  MERCURY_TOKEN_ACME  ')).toBeNull()
    expect(tokenEnvProblem('T1')).toBeNull()
  })

  it('matches the server pattern (^[A-Z][A-Z0-9_]{1,127}$)', () => {
    expect(TOKEN_ENV_RE.source).toBe('^[A-Z][A-Z0-9_]{1,127}$')
    expect(tokenEnvProblem(`A${'B'.repeat(127)}`)).toBeNull()
    expect(tokenEnvProblem(`A${'B'.repeat(128)}`)).not.toBeNull()
  })

  it('refuses names that are not env var names', () => {
    for (const bad of ['mercury_token', '1TOKEN', 'A', 'MERCURY-TOKEN', 'MY TOKEN', '_TOKEN']) {
      expect(tokenEnvProblem(bad), bad).toMatch(/capital letters/)
    }
  })

  it('says plainly when the value looks like a pasted token', () => {
    const pasted = [
      'secret-token:mercury_production_wma_abc123XYZ',
      // Built at runtime so no key-shaped literal sits in the repository.
      ['sk', 'live', 'x'.repeat(24)].join('_'),
      'a8F3kLm9Qz2Xv7Bn4Ws1Ty6Ur0Pe5Od',
      'Bearer abcdef0123456789ABCDEF',
    ]
    for (const token of pasted) {
      expect(tokenEnvProblem(token), token).toMatch(/looks like a token.*never the token/)
    }
  })

  it('needs a name for a Mercury account and none for a manual one', () => {
    expect(tokenEnvProblem('', { required: true })).toMatch(/needs the name/)
    expect(tokenEnvProblem('')).toBeNull()
  })
})

describe('percentProblem', () => {
  it('accepts a percent above 0 and at most 100', () => {
    expect(percentProblem('30')).toBeNull()
    expect(percentProblem('12.5%')).toBeNull()
    expect(percentProblem('100')).toBeNull()
  })

  it('refuses 0, over 100 and junk', () => {
    expect(percentProblem('0')).toMatch(/above 0/)
    expect(percentProblem('100.01')).toMatch(/at most 100/)
    expect(percentProblem('abc')).toMatch(/like 30/)
  })
})

describe('describeRule', () => {
  it('reads the rule parameters as decimal strings', () => {
    expect(describeRule({ kind: 'PERCENT_OF_DEPOSIT', parameters: { percent: '30' } })).toBe(
      '30% of each settled deposit',
    )
    expect(describeRule({ kind: 'SWEEP_ABOVE_BALANCE', parameters: { keep_balance: '10000' } })).toBe(
      'Everything above $10,000.00',
    )
  })
})

describe('payeeReadyAt', () => {
  const payee: Payee = {
    id: 'p',
    entity_id: 'e',
    name: 'Owner checking',
    provider_recipient_id: 'r',
    first_seen_at: '2026-12-01T10:00:00Z',
    details_changed_at: null,
    active: true,
    linked_account_id: null,
    linked_by: null,
  }

  it('ends the cooling-off N days after the payee first appeared', () => {
    expect(payeeReadyAt(payee).toISOString()).toBe('2026-12-04T10:00:00.000Z')
  })

  it('restarts it when the bank details change', () => {
    const changed = { ...payee, details_changed_at: '2026-12-08T09:30:00Z' }
    expect(payeeReadyAt(changed, 3).toISOString()).toBe('2026-12-11T09:30:00.000Z')
  })
})
