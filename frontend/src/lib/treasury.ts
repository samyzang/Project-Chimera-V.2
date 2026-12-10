// Treasury display and input rules shared by the Money screens.

import type { BankAccount, Payee, TransferRule } from '../api/types'
import { formatMoney, formatPercentString, toCents } from './money'
import { humanize } from './format'

/** The API's own pattern (api/treasury.py AccountIn.token_env). */
export const TOKEN_ENV_RE = /^[A-Z][A-Z0-9_]{1,127}$/

function looksLikeSecret(value: string): boolean {
  if (/^(secret-token:|sk_|pk_|Bearer\s)/i.test(value)) return true
  const long = value.length >= 24
  const mixed = /[a-z]/.test(value) && /[A-Z0-9]/.test(value)
  return long && (mixed || /[^A-Za-z0-9_]/.test(value))
}

/**
 * Why `value` cannot be saved as token_env, or null when it can.
 * token_env is the NAME of an environment variable that holds the entity's own
 * bank token on the server, never the token itself.
 */
export function tokenEnvProblem(value: string, options: { required?: boolean } = {}): string | null {
  const name = value.trim()
  if (!name) return options.required ? 'A Mercury account needs the name of its token variable.' : null
  if (TOKEN_ENV_RE.test(name)) return null
  if (looksLikeSecret(name)) {
    return 'This looks like a token. Enter the NAME of the environment variable that holds it ' +
      '(for example MERCURY_TOKEN_ACME_LLC), never the token itself.'
  }
  return 'Use an environment variable name: capital letters, digits and underscores, ' +
    'starting with a letter (2 to 128 characters).'
}

export function accountLabel(account: BankAccount | undefined | null): string {
  if (!account) return 'Unknown account'
  const tail = account.last4 ? ` ····${account.last4}` : ''
  return `${humanize(account.purpose)}${tail}`
}

/** In plain words, what one standing rule does. */
export function describeRule(rule: Pick<TransferRule, 'kind' | 'parameters'>): string {
  if (rule.kind === 'PERCENT_OF_DEPOSIT') {
    return `${formatPercentString(rule.parameters.percent)} of each settled deposit`
  }
  const keep = rule.parameters.keep_balance
  return `Everything above ${formatMoney(typeof keep === 'string' ? keep : String(keep ?? ''))}`
}

/** Why a PERCENT_OF_DEPOSIT percent cannot be used (above 0, at most 100), or null. */
export function percentProblem(input: string): string | null {
  const value = input.trim().replace(/%$/, '')
  if (!/^\d{1,3}(\.\d{1,2})?$/.test(value)) return 'Enter a percent like 30 or 12.5.'
  const hundredths = toCents(value)
  if (hundredths === null || hundredths <= 0n || hundredths > 10_000n) return 'The percent must be above 0 and at most 100.'
  return null
}

/** chimera.treasury.settings payee_cooling_off_days default. The API does not expose the value. */
export const DEFAULT_COOLING_OFF_DAYS = 3

/** When the payee's cooling-off period ends (engine.payee_ready_at). */
export function payeeReadyAt(payee: Payee, coolingOffDays = DEFAULT_COOLING_OFF_DAYS): Date {
  const first = new Date(payee.first_seen_at).getTime()
  const changed = payee.details_changed_at ? new Date(payee.details_changed_at).getTime() : first
  return new Date(Math.max(first, changed) + coolingOffDays * 86_400_000)
}
