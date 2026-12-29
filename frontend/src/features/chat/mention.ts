/** « @ » in the message field, to change agent (spec 016, FR-8, FR-10). */

export interface Mention {
  /** Where the « @ » is. */
  start: number
  end: number
  /** What follows it. */
  query: string
}

/** The word that the person is writing at `caret`, if it begins with « @ »; never an address. */
export function mentionAt(text: string, caret: number): Mention | null {
  const found = /(?:^|\s)@([^\s@]*)$/.exec(text.slice(0, caret))
  if (found === null) return null
  const query = found[1]
  return { start: caret - query.length - 1, end: caret, query }
}

/** `text` without the mention, nor two spaces where it was. */
export function withoutMention(text: string, { start, end }: Mention): string {
  const before = text.slice(0, start)
  const after = text.slice(end)
  return before === '' || /\s$/.test(before) ? before + after.trimStart() : before + after
}

/** Neither its case nor its accents. */
const plain = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').toLocaleLowerCase('fr')

/** Those whose name has a word that begins with `query`. */
export function matching<T extends { name: string }>(all: readonly T[], query: string): T[] {
  const wanted = plain(query)
  return all.filter(({ name }) =>
    plain(name)
      .split(/[\s'’-]+/)
      .some((word) => word.startsWith(wanted)),
  )
}

/** The id of an agent in the list `id`. */
export const mentionId = (id: string, index: number) => `${id}-${index}`
