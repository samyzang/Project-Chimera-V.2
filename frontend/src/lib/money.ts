// Money arrives from the API as decimal strings ("1250.00", "-42.5"). It is
// shown with Intl.NumberFormat in USD and compared as BigInt cents. It is never
// turned into a float, so no amount is ever rounded by binary arithmetic.

const DECIMAL_RE = /^([+-])?(\d+)(?:\.(\d*))?$/

/** Exact cents of a decimal string, rounding half away from zero; null if not a decimal. */
export function toCents(value: string): bigint | null {
  const match = DECIMAL_RE.exec(value.trim())
  if (!match) return null
  const [, sign, whole = '0', fraction = ''] = match
  const padded = `${fraction}000`
  let cents = BigInt(whole) * 100n + BigInt(padded.slice(0, 2))
  if ((padded[2] ?? '0') >= '5') cents += 1n
  return sign === '-' ? -cents : cents
}

const usd = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

/** "$1,250.00" from "1250.00"; "-$42.50" from "-42.5"; an em dash when absent. */
export function formatMoney(value: string | null | undefined): string {
  if (value === null || value === undefined || value.trim() === '') return '—'
  const cents = toCents(value)
  if (cents === null) return value
  const negative = cents < 0n
  const abs = negative ? -cents : cents
  const fraction = (abs % 100n).toString().padStart(2, '0')
  const text = usd
    .formatToParts(abs / 100n)
    .map((part) => (part.type === 'fraction' ? fraction : part.value))
    .join('')
  return negative ? `-${text}` : text
}

/** -1, 0 or 1. Both values must be decimal strings. */
export function compareMoney(a: string, b: string): number {
  const x = toCents(a)
  const y = toCents(b)
  if (x === null || y === null) throw new Error(`not a decimal amount: ${x === null ? a : b}`)
  return x < y ? -1 : x > y ? 1 : 0
}

/** What the user typed, without "$", commas or spaces. */
export function normalizeMoneyInput(input: string): string {
  return input.replace(/[$,\s]/g, '')
}

/**
 * Why a typed amount cannot be sent, or null. Matches the API's Money field:
 * at most 12 whole digits and 2 decimals, above zero (or zero when allowed).
 */
export function moneyInputProblem(input: string, options: { allowZero?: boolean } = {}): string | null {
  const value = normalizeMoneyInput(input)
  if (!value) return 'Enter an amount.'
  if (!/^\d{1,12}(\.\d{1,2})?$/.test(value)) {
    return 'Enter dollars and cents, like 1250 or 1250.50 (at most 2 decimals).'
  }
  const cents = toCents(value)
  if (cents === null || (options.allowZero ? cents < 0n : cents <= 0n)) {
    return options.allowZero ? 'The amount cannot be negative.' : 'The amount must be above zero.'
  }
  return null
}

/** A plain decimal parameter (a percent), shown without float conversion. */
export function formatPercentString(value: unknown): string {
  const text = String(value ?? '').trim()
  return DECIMAL_RE.test(text) ? `${text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')}%` : '—'
}
