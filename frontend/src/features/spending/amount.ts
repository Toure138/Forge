/** Amounts typed by a person: dollars, with a comma or a point, and two decimals at most. */
const AMOUNT = /^\d{1,9}(?:[.,]\d{1,2})?$/

export const AMOUNT_EXPECTED = 'Saisissez un montant en dollars, par exemple 12,50.'

/** Null when it is not an amount; 0 is one. The server alone knows the highest permitted. */
export function parseAmount(text: string): number | null {
  const typed = text.replace(/\s/g, '')
  return AMOUNT.test(typed) ? Number(typed.replace(',', '.')) : null
}

/** « 12,50 », « 10 »: as a person would type it. */
export function amountField(usd: number): string {
  return Number.isInteger(usd) ? String(usd) : usd.toFixed(2).replace('.', ',')
}
