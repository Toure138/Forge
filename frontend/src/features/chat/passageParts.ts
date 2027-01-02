/** A passage in the order of its lines: its texts, and the rows of a sheet or of a table. */
export type PassagePart = { text: string } | { header: readonly string[]; rows: readonly string[][] }

const ROW = /^\s*\|.*\|\s*$/
const DASHES = /^\s*\|(\s*:?-+:?\s*\|)+\s*$/

/** « \\| » is a bar that was written in the cell. */
const cellsOf = (line: string) =>
  line
    .trim()
    .slice(1, -1)
    .split(/(?<!\\)\|/)
    .map((cell) => cell.replaceAll('\\|', '|').trim())

/** The document reader writes its tables with bars: nobody reads those (untrusted, plain text). */
export function passageParts(text: string): PassagePart[] {
  const parts: PassagePart[] = []
  const lines = text.split('\n')
  let words: string[] = []
  const endWords = () => {
    const shown = words.join('\n').replace(/^\n+|\n+$/g, '')
    if (shown !== '') parts.push({ text: shown })
    words = []
  }
  for (let n = 0; n < lines.length; n++) {
    if (!ROW.test(lines[n]) || !DASHES.test(lines[n + 1] ?? '')) {
      words.push(lines[n])
      continue
    }
    endWords()
    const header = cellsOf(lines[n])
    const rows: string[][] = []
    for (n += 2; n < lines.length && ROW.test(lines[n]); n++) rows.push(cellsOf(lines[n]))
    n -= 1
    parts.push({ header, rows })
  }
  endWords()
  return parts
}
