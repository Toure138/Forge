import type { Inline } from './readAnswer'

/** Everything up to the start of the last sentence (its own final point does not count). */
const BEFORE_LAST_SENTENCE = /^[\s\S]*(?:[.!?…]\s+|\n)(?=\S)/

/** What is read as text, and the part of it to underline, `to` excluded. */
type Leaf = Exclude<Inline, { children: Inline[] }>
type Ranges = Map<Leaf, { from: number; to: number }>

const textOf = (leaf: Leaf): string => {
  if (leaf.type === 'break') return '\n'
  return leaf.type === 'source' ? '' : leaf.text
}

/**
 * The texts of a line, with the sentence that comes before each number of the source `opened` put
 * in `cited`: the one that this source supports. It may go through several forms, such as bold.
 */
export function withOpenedSentence(line: readonly Inline[], opened: number): Inline[] {
  const ranges: Ranges = new Map()
  /** Since the last number. */
  let part: Leaf[] = []
  /** The last part with a text: `[1][2]` share the same one. */
  let sentence: Leaf[] = []
  /** The last one underlined: `[1][1]` do not read it again. */
  let done: Leaf[] | undefined
  for (const leaf of leavesOf(line)) {
    if (leaf.type !== 'source') {
      part.push(leaf)
      continue
    }
    if (part.some((before) => textOf(before).trim() !== '')) sentence = part
    part = []
    if (leaf.n !== opened || sentence === done) continue
    addLastSentence(sentence, ranges)
    done = sentence
  }
  return ranges.size === 0 ? [...line] : cited(line, ranges)
}

function leavesOf(nodes: readonly Inline[]): Leaf[] {
  return nodes.flatMap((node) => ('children' in node ? leavesOf(node.children) : [node]))
}

function addLastSentence(leaves: readonly Leaf[], ranges: Ranges): void {
  const text = leaves.map(textOf).join('')
  const from = BEFORE_LAST_SENTENCE.exec(text)?.[0].length ?? text.length - text.trimStart().length
  const to = text.trimEnd().length
  let at = 0
  for (const leaf of leaves) {
    const { length } = textOf(leaf)
    if (at < to && at + length > from) {
      ranges.set(leaf, { from: Math.max(0, from - at), to: Math.min(length, to - at) })
    }
    at += length
  }
}

/** Each node keeps its place: a number that moved would be a new button, and lose the focus. */
function cited(nodes: readonly Inline[], ranges: Ranges): Inline[] {
  return nodes.map((node): Inline => {
    if ('children' in node) return { ...node, children: cited(node.children, ranges) }
    const range = ranges.get(node)
    if (range === undefined) return node
    // A code or a formula is not cut.
    if (node.type !== 'text') return { type: 'cited', children: [node] }
    const part = (from: number, to?: number): Inline[] => {
      const text = node.text.slice(from, to)
      return text === '' ? [] : [{ type: 'text', text }]
    }
    return {
      type: 'pieces',
      children: [
        ...part(0, range.from),
        { type: 'cited', children: part(range.from, range.to) },
        ...part(range.to),
      ],
    }
  })
}
