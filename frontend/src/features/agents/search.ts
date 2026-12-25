/** The order of a list by name. */
export const byName = new Intl.Collator('fr').compare

function plain(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
}

/** Whether one of `texts` contains the words searched, whatever their case and accents. */
export function matches(query: string, ...texts: readonly string[]): boolean {
  const wanted = plain(query.trim())
  return texts.some((text) => plain(text).includes(wanted))
}
