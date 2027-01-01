import { describe, expect, it } from 'vitest'
import { wholeNumbers } from './wholeNumbers'

describe('wholeNumbers', () => {
  it.each([
    ['Total : 61 800 FCFA', 'Total : 61\u00a0800 FCFA'],
    ['1 140 000', '1\u00a0140\u00a0000'],
    ['en 2026 120 ventes', 'en 2026 120 ventes'],
    ['le 12 mars 2026', 'le 12 mars 2026'],
  ])('keeps the thousands of « %s » together', (text, shown) => {
    expect(wholeNumbers(text)).toBe(shown)
  })
})
