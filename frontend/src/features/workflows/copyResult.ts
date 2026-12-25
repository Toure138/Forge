/** One marker per source, as the server writes them and as `CitedText` shows them. */
const MARKER = /\[(\d+)\]/g

/** What may follow a word without the space that came before a marker. */
export const HOLDS_TO_THE_WORD = /^[\s.,;:!?…)\]}»|*]/

/**
 * The text of a result without its source numbers (FR-21), with the space that came before them.
 * Only the markers of known sources (`numbers`) go: any other number in brackets is part of the
 * text, as on the screen.
 */
export function withoutSources(text: string, numbers: readonly number[]): string {
  let written = ''
  /** The space taken away before the last marker: given back if two words would touch. */
  let space = ''
  let last = 0
  const write = (part: string) => {
    if (part === '') return // `[1][2]`: nothing between the two
    written += HOLDS_TO_THE_WORD.test(part) ? part : space + part
    space = ''
  }
  for (const marker of text.matchAll(MARKER)) {
    if (!numbers.includes(Number(marker[1]))) continue
    write(text.slice(last, marker.index))
    last = marker.index + marker[0].length
    let end = written.length
    while (end > 0 && (written[end - 1] === ' ' || written[end - 1] === '\t')) end--
    // At the start of a line, it is what makes the level of a list: it stays.
    if (end === written.length || end === 0 || written[end - 1] === '\n') continue
    space = written.slice(end)
    written = written.slice(0, end)
  }
  write(text.slice(last))
  return written
}
