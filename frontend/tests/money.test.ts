import { describe, expect, it } from 'vitest'
import {
  compareMoney,
  formatMoney,
  formatPercentString,
  moneyInputProblem,
  normalizeMoneyInput,
  toCents,
} from '../src/lib/money'

describe('formatMoney', () => {
  it('formats the API decimal strings in USD', () => {
    expect(formatMoney('1250.00')).toBe('$1,250.00')
    expect(formatMoney('0.5')).toBe('$0.50')
    expect(formatMoney('7')).toBe('$7.00')
    expect(formatMoney('-42.5')).toBe('-$42.50')
    expect(formatMoney('-0.01')).toBe('-$0.01')
  })

  it('keeps amounts beyond float precision exact', () => {
    // 2^53 + 1 dollars and one cent: a float would round this.
    expect(formatMoney('9007199254740993.01')).toBe('$9,007,199,254,740,993.01')
    expect(formatMoney('99999999999999.99')).toBe('$99,999,999,999,999.99')
    // 0.1 + 0.2 style sums are never done in floats.
    expect(formatMoney('0.30')).toBe('$0.30')
  })

  it('rounds extra decimals half away from zero, on the string', () => {
    expect(formatMoney('1.005')).toBe('$1.01')
    expect(formatMoney('1.004')).toBe('$1.00')
    expect(formatMoney('-1.005')).toBe('-$1.01')
  })

  it('shows a dash when there is no amount, and the raw text when it is not a decimal', () => {
    expect(formatMoney(null)).toBe('—')
    expect(formatMoney(undefined)).toBe('—')
    expect(formatMoney('')).toBe('—')
    expect(formatMoney('abc')).toBe('abc')
  })
})

describe('toCents and compareMoney', () => {
  it('converts exactly to BigInt cents', () => {
    expect(toCents('1250.00')).toBe(125000n)
    expect(toCents('-0.07')).toBe(-7n)
    expect(toCents('12e3')).toBeNull()
  })

  it('compares amounts without floats', () => {
    expect(compareMoney('5000.01', '5000.00')).toBe(1)
    expect(compareMoney('5000', '5000.00')).toBe(0)
    expect(compareMoney('0.1', '0.10')).toBe(0)
    expect(compareMoney('9007199254740993.00', '9007199254740992.00')).toBe(1)
    expect(() => compareMoney('x', '1')).toThrow()
  })
})

describe('money input', () => {
  it('accepts dollars and cents, with $ and commas', () => {
    expect(normalizeMoneyInput('$1,250.50 ')).toBe('1250.50')
    expect(moneyInputProblem('$1,250.50')).toBeNull()
    expect(moneyInputProblem('0', { allowZero: true })).toBeNull()
  })

  it('refuses zero, negatives, too many decimals and junk', () => {
    expect(moneyInputProblem('0')).toMatch(/above zero/)
    expect(moneyInputProblem('-5')).toMatch(/dollars and cents/)
    expect(moneyInputProblem('1.005')).toMatch(/2 decimals/)
    expect(moneyInputProblem('1e3')).not.toBeNull()
    expect(moneyInputProblem('')).toMatch(/Enter an amount/)
    expect(moneyInputProblem('1234567890123')).not.toBeNull()
  })
})

describe('formatPercentString', () => {
  it('shows a decimal percent parameter without float conversion', () => {
    expect(formatPercentString('30')).toBe('30%')
    expect(formatPercentString('30.00')).toBe('30%')
    expect(formatPercentString('12.50')).toBe('12.5%')
    expect(formatPercentString(null)).toBe('—')
  })
})
