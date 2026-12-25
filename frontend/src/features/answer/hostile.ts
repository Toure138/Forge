/**
 * What micromark reads in a time out of proportion with the length (spec 025, AC-21; measured in
 * the Journal of T005): signs of emphasis that nothing closes, each compared with all those before
 * it, brackets, and containers (quotations, lists) opened and closed again and again. A text beyond these
 * limits is not read at all: nobody writes one, and a trapped document may dictate it.
 */
const MAX_LENGTH = 100_000
/** The sum, over the paragraphs, of the square of the signs in each. */
const MAX_EMPHASIS_COST = 10_000_000
const MAX_CONTAINERS = 1_500
const MAX_BRACKETS = 3_000

/** The marks of quotations and lists at the start of a line. No part can match in two ways. */
const HEAD = /^[ \t]*(?:(?:>|(?:[-*+]|\d{1,9}[.)])(?=[ \t]|$))[ \t]*)*/
const MARK = />|[-*+]|\d+[.)]/g
const EMPHASIS = /\*+|_+|~+/g

export function isTooCostly(text: string): boolean {
  if (text.length > MAX_LENGTH || (text.match(/\]/g)?.length ?? 0) > MAX_BRACKETS) return true
  let emphasisCost = 0
  let signs = 0
  let containers = 0
  let previousHead = ''
  for (const line of text.split(/\r\n|\r|\n/)) {
    const head = HEAD.exec(line)?.[0] ?? ''
    if (head.length === line.length) {
      // A blank line, inside a container or not: the paragraph ends.
      emphasisCost += signs * signs
      signs = 0
    }
    const marks = head.match(MARK) ?? []
    // The same line start goes on with the same containers, but a list inside opens each time.
    containers += head === previousHead ? marks.slice(1).filter((mark) => mark !== '>').length : marks.length
    previousHead = line.trim() === '' ? '' : head
    signs += countSigns(line, head.length)
  }
  return containers > MAX_CONTAINERS || emphasisCost + signs * signs > MAX_EMPHASIS_COST
}

const isBlank = (char: string) => char.trim() === ''
const isWord = (char: string) => /[\p{L}\p{N}]/u.test(char)

/** The signs that may open or close an emphasis: neither « 2 * 3 » nor « snake_case ». */
function countSigns(line: string, start: number): number {
  let count = 0
  EMPHASIS.lastIndex = start
  for (let found = EMPHASIS.exec(line); found !== null; found = EMPHASIS.exec(line)) {
    const before = line.charAt(found.index - 1)
    const after = line.charAt(EMPHASIS.lastIndex)
    if (isBlank(before) && isBlank(after)) continue
    if (found[0].startsWith('_') && isWord(before) && isWord(after)) continue
    count++
  }
  return count
}
