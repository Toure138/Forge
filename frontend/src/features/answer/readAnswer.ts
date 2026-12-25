import type {
  AlignType,
  List,
  Nodes,
  PhrasingContent,
  RootContent,
  Table,
  TableRow,
} from 'mdast'
import { type Extension, fromMarkdown } from 'mdast-util-from-markdown'
import { gfmAutolinkLiteralFromMarkdown } from 'mdast-util-gfm-autolink-literal'
import { gfmStrikethroughFromMarkdown } from 'mdast-util-gfm-strikethrough'
import { gfmTableFromMarkdown } from 'mdast-util-gfm-table'
import { gfmTaskListItemFromMarkdown } from 'mdast-util-gfm-task-list-item'
import { gfmAutolinkLiteral } from 'micromark-extension-gfm-autolink-literal'
import { gfmStrikethrough } from 'micromark-extension-gfm-strikethrough'
import { gfmTable } from 'micromark-extension-gfm-table'
import { gfmTaskListItem } from 'micromark-extension-gfm-task-list-item'
import { isTooCostly } from './hostile'
import { UNSEEN } from './invisible'
import { type Masked, hasPart, mask, restored, restoredText, writtenBetween } from './mask'
import { type SafeAddress, safeAddress } from './safeAddress'

/** What a line of an answer is made of: only what the screen knows how to show. */
export type Inline =
  | { type: 'text'; text: string }
  | { type: 'strong'; children: Inline[] }
  | { type: 'emphasis'; children: Inline[] }
  | { type: 'delete'; children: Inline[] }
  | { type: 'code'; text: string }
  /** Its address has passed `safeAddress`. */
  | { type: 'link'; address: SafeAddress; children: Inline[] }
  | { type: 'break' }
  /** The number of a verified source: the only one that opens it (FR-21). */
  | { type: 'source'; n: number }
  /** As written, with its `$` or its brackets. */
  | { type: 'formula'; text: string }
  /** What the opened source supports: put by `withOpenedSentence`, never read. */
  | { type: 'cited'; children: Inline[] }
  /** The pieces of one text, still in one place. */
  | { type: 'pieces'; children: Inline[] }

export interface ListItem {
  /** As written, never counted again. Absent from a bullet list. */
  number?: number
  /** Absent if the item has no box. */
  checked?: boolean
  blocks: Block[]
}

export type Block =
  | { type: 'paragraph'; children: Inline[] }
  | { type: 'heading'; level: number; children: Inline[] }
  | { type: 'list'; ordered: boolean; items: ListItem[] }
  | { type: 'quote'; blocks: Block[] }
  /** `closed`: its last fence is written. Without it, a code goes on to the end of the text. */
  | { type: 'code'; text: string; language: string | undefined; closed: boolean }
  | TableBlock
  | { type: 'separator' }

export interface TableBlock {
  type: 'table'
  /** Its place among the tables of the answer, from 1: it names its zone and its file. */
  number: number
  /** Where its header is in the answer, from 1: how the server names it (spec 027). */
  line: number
  /** One per column. */
  align: AlignType[]
  header: Inline[][]
  /** A row has at most as many cells as the header. */
  rows: Inline[][][]
}

export interface AnswerBlock {
  block: Block
  /** Its text, as the model wrote it. */
  source: string
  /** The same, to show if the block cannot be. */
  written: Inline[]
}

/**
 * Reads an answer, untrusted (a model's text). Whatever is not known, not allowed or badly formed
 * stays text, as written: HTML, images, forbidden addresses, tables that would mislead. The same
 * text always gives the same result (FR-2), and no text can block the page (AC-21).
 * `numbers`: those of the sources that the server has verified.
 */
export function readAnswer(text: string, numbers: readonly number[] = []): AnswerBlock[] {
  return readFrom(text, numbers, NOTHING_SETTLED).blocks
}

/** The start of an answer that still arrives: what comes next can no longer change it. */
export interface Settled {
  text: string
  blocks: readonly AnswerBlock[]
  /** How many tables it holds. */
  tables: number
  /** The line that comes next. */
  line: number
}

export const NOTHING_SETTLED: Settled = { text: '', blocks: [], tables: 0, line: 1 }

/**
 * The same as `readAnswer` for a text that starts with `before`, whose blocks are not read again.
 * `settled` is for the next time. The codes, the formulas and the sources are still looked for in
 * the whole text: only Markdown, by far the longest to read, starts later.
 */
export function readFrom(
  text: string,
  numbers: readonly number[],
  before: Settled,
): { blocks: AnswerBlock[]; settled: Settled } {
  if (text.trim() === '') return { blocks: [], settled: before }
  const masked = mask(text, numbers)
  const start = before.text.length
  // Markdown drops this mark, and does not count it.
  const dropped = text[start] === '\ufeff' ? 1 : 0
  const reader = new Reader(masked, start + dropped, before)
  if (isTooCostly(masked.text)) {
    const written = reader.written(0, text.length)
    const block: Block = { type: 'paragraph', children: written }
    return { blocks: [{ block, source: text, written }], settled: before }
  }
  const blocks = [...before.blocks]
  let settled = before
  let afterList = false
  for (const node of parse(masked.text.slice(start)).children) {
    const [from, to] = reader.rangeOf(node)
    if (from > start && startsAfresh(masked.text, from, afterList)) {
      const line = reader.lineAt(from)
      settled = { text: text.slice(0, from), blocks: [...blocks], tables: reader.tables, line }
    }
    const written = reader.written(from, to)
    const source = text.slice(from, to)
    blocks.push(...reader.block(node, 0).map((block) => ({ block, source, written })))
    afterList = node.type === 'list'
  }
  return { blocks, settled }
}

/**
 * Whether the block that starts at `at` could be the first of a text, whatever comes next: after an
 * empty line, at the start of its own, and never the item of a list still open. An empty line ends
 * every paragraph, quotation, table and formula; the start of a line ends the lists. A code still
 * open would hold this block.
 */
function startsAfresh(text: string, at: number, afterList: boolean): boolean {
  let end = at - 1
  if (text[end] !== '\n' && text[end] !== '\r') return false
  if (text[end] === '\n' && text[end - 1] === '\r') end--
  end--
  while (text[end] === ' ' || text[end] === '\t') end--
  if (text[end] !== '\n' && text[end] !== '\r') return false
  // `2` may become `2. …`. The other one is dropped at the start of a text.
  if ((afterList && /[-*+0-9]/.test(text[at])) || text[at] === '\ufeff') return false
  return !isInOpenTag(text, at)
}

/** The text of a part of an answer, without its form. */
export function plainText(children: readonly Inline[]): string {
  return children
    .map((node) => {
      if (node.type === 'break') return '\n'
      if (node.type === 'source') return `[${node.n}]`
      return 'text' in node ? node.text : plainText(node.children)
    })
    .join('')
}

/**
 * Leaves each address as it is written. By default, Markdown decodes it (`&#58;`, `\_`) or completes
 * it (`www.` gets `http://`): the address opened would not be the one read (FR-7).
 */
const writtenAddresses: Extension = {
  exit: {
    resourceDestinationString(token) {
      const decoded = this.resume()
      const node = this.stack[this.stack.length - 1]
      // Empty: refused by `safeAddress`, so the link stays text.
      if ('url' in node) node.url = decoded === this.sliceSerialize(token) ? decoded : ''
    },
    literalAutolinkWww(token) {
      this.config.exit.data.call(this, token)
      const node = this.stack[this.stack.length - 1]
      if ('url' in node) node.url = this.sliceSerialize(token)
    },
  },
}

const DISABLED = [
  // A tag stays text (FR-4).
  'htmlFlow',
  'htmlText',
  // `[1]: https://…` would disappear, and turn each `[1]` into a link.
  'definition',
  // Four spaces do not make a code: a rule easier to share with the server.
  'codeIndented',
  // A text followed by `-` would be a title while its list arrives.
  'setextUnderline',
]

const OPTIONS: Parameters<typeof fromMarkdown>[1] = {
  extensions: [
    gfmTable(),
    gfmStrikethrough({ singleTilde: false }),
    gfmTaskListItem(),
    gfmAutolinkLiteral(),
    { disable: { null: DISABLED } },
  ],
  mdastExtensions: [
    gfmTableFromMarkdown(),
    gfmStrikethroughFromMarkdown(),
    gfmTaskListItemFromMarkdown(),
    // Without its search for more addresses in the decoded text, which loses the positions.
    { ...gfmAutolinkLiteralFromMarkdown(), transforms: [] },
    writtenAddresses,
  ],
}

const parse = (text: string) => fromMarkdown(text, OPTIONS)

/** Beyond it, a quotation, a list or an emphasis inside another stays as written (FR-5). */
const MAX_DEPTH = 10

/** `<br>`, the only tag known (H1). */
const LINE_BREAK = /<br[ \t]*\/?>/i

/** Nothing to click on, or what looks like a source number. */
const NOT_A_LINK_TEXT = new RegExp(`^[${UNSEEN}\\p{N}[\\]]*$`, 'u')

const TAG = /^<[a-z][a-z0-9-]*\s[^<>]*>/i
/** Enough for any real tag; without it, a text full of addresses would be read again and again. */
const TAG_LENGTH = 1_000
const OPEN_TAG = /^<[a-z][a-z0-9-]*\s[^<>]*$/i

/** An address inside a tag (`<img src="https://…">`) stays text with it (FR-4). */
function isInTag(text: string, at: number): boolean {
  const before = text.slice(Math.max(0, at - TAG_LENGTH), at)
  const opening = before.lastIndexOf('<')
  if (opening === -1) return false
  const start = at - before.length + opening
  const tag = TAG.exec(text.slice(start, at + TAG_LENGTH))
  return tag !== null && start + tag[0].length > at
}

/** A tag opened before `at`, whose end may still come: it concerns the addresses around `at`. */
function isInOpenTag(text: string, at: number): boolean {
  // An address and its tag are at most this far from each other, on each side.
  const before = text.slice(Math.max(0, at - 2 * TAG_LENGTH), at)
  return OPEN_TAG.test(before.slice(before.lastIndexOf('<')))
}

class Reader {
  private readonly masked: Masked
  /** Where the text given to Markdown starts. */
  private readonly start: number
  /** Those already read. */
  tables: number
  /** The line of the place `counted`. */
  private line: number
  private counted: number

  constructor(masked: Masked, start: number, before: Settled) {
    this.masked = masked
    this.start = start
    this.tables = before.tables
    this.line = before.line
    this.counted = before.text.length
  }

  /**
   * The line of a place in the answer as it is written: a masked formula has no line ends left. It
   * goes on from the last place asked for, so each place comes after the one before.
   */
  lineAt(at: number): number {
    const { original } = this.masked
    LINE_ENDS.lastIndex = this.counted
    for (let end = LINE_ENDS.exec(original); end !== null; end = LINE_ENDS.exec(original)) {
      if (end.index >= at) break
      this.line++
    }
    this.counted = at
    return this.line
  }

  /** Where a node is in the answer. */
  rangeOf(node: Nodes): [start: number, end: number] {
    const [start, end] = rangeOf(node)
    return [this.start + start, this.start + end]
  }

  /** A part of the answer as it is written. */
  written(start: number, end: number): Inline[] {
    return writtenBetween(this.masked, start, end)
  }

  /** What Markdown read there. */
  private read(node: Nodes): string {
    return this.masked.text.slice(...this.rangeOf(node))
  }

  /** `depth`: the quotations and lists around. One table may give two blocks. */
  block(node: RootContent, depth: number): Block[] {
    const asWritten = (): Block[] => [
      { type: 'paragraph', children: this.written(...this.rangeOf(node)) },
    ]
    switch (node.type) {
      case 'paragraph':
        return [{ type: 'paragraph', children: this.inlines(node.children, 0) }]
      case 'heading':
        // A lone `#`: nothing to show but itself.
        if (node.children.length === 0) return asWritten()
        return [{ type: 'heading', level: node.depth, children: this.inlines(node.children, 0) }]
      case 'thematicBreak':
        return [{ type: 'separator' }]
      case 'code':
        return [
          {
            type: 'code',
            text: restoredText(this.masked, node.value, this.rangeOf(node)[0]),
            language: node.lang ?? undefined,
            closed: isClosedCode(this.read(node)),
          },
        ]
      case 'table':
        return this.table(node) ?? asWritten()
      case 'blockquote':
        if (depth === MAX_DEPTH) return asWritten()
        return [{ type: 'quote', blocks: this.blocks(node.children, depth + 1) }]
      case 'list': {
        if (depth === MAX_DEPTH || isOnlyAMark(node)) return asWritten()
        const ordered = node.ordered === true
        const items = node.children.map((item): ListItem => {
          const written = /^\d+/.exec(this.read(item))
          return {
            number: ordered && written !== null ? Number(written[0]) : undefined,
            checked: item.checked ?? undefined,
            blocks: this.blocks(item.children, depth + 1),
          }
        })
        return [{ type: 'list', ordered, items }]
      }
      default:
        return asWritten()
    }
  }

  private blocks(nodes: readonly RootContent[], depth: number): Block[] {
    return nodes.flatMap((node) => this.block(node, depth))
  }

  /** `undefined` if a row has a cell without a column: shown elsewhere, it would mislead. */
  private table(node: Table): Block[] | undefined {
    const [header, ...lines] = node.children
    // The standard goes on with any line that follows: here, a text stuck below is a text.
    const last = lines.findIndex((row) => !this.read(row).includes('|'))
    const rows = last === -1 ? lines : lines.slice(0, last)
    const align = node.align ?? []
    if (rows.some((row) => row.children.length > align.length)) return undefined
    const cells = (row: TableRow) => row.children.map((cell) => this.inlines(cell.children, 0))
    const table: Block = {
      type: 'table',
      number: ++this.tables,
      line: this.lineAt(this.rangeOf(node)[0]),
      align,
      header: cells(header),
      rows: rows.map(cells),
    }
    if (last === -1) return [table]
    const below = lines
      .slice(last)
      .flatMap((row, i) => [...(i > 0 ? [LINE_END] : []), ...this.withoutCells(row)])
    return [table, { type: 'paragraph', children: below }]
  }

  /** A line that the standard cut into cells, as one text. */
  private withoutCells(row: TableRow): Inline[] {
    let [at, end] = this.rangeOf(row)
    const parts: Inline[] = []
    for (const node of row.children.flatMap((cell) => cell.children)) {
      const [start, after] = this.rangeOf(node)
      parts.push(...this.written(at, start), ...this.inline(node, 0))
      at = after
    }
    return [...parts, ...this.written(at, end)]
  }

  private inlines(nodes: readonly PhrasingContent[], depth: number): Inline[] {
    return nodes.flatMap((node) => this.inline(node, depth))
  }

  /** `**bold*`, while its last star arrives: not an italic after a star (FR-24). */
  private isHalfClosed(start: number, end: number): boolean {
    const { text } = this.masked
    return end === text.length && start > 0 && text[start - 1] === text[start]
  }

  /** `depth`: the emphases around. */
  private inline(node: PhrasingContent, depth: number): Inline[] {
    const [start, end] = this.rangeOf(node)
    switch (node.type) {
      case 'text':
        return withLineBreaks(restored(this.masked, node.value, start))
      case 'strong':
      case 'emphasis':
      case 'delete':
        if (depth === MAX_DEPTH || this.isHalfClosed(start, end)) return this.written(start, end)
        return [{ type: node.type, children: this.inlines(node.children, depth + 1) }]
      case 'inlineCode':
        return [{ type: 'code', text: restoredText(this.masked, node.value, start) }]
      case 'break':
        return [{ type: 'break' }]
      case 'link': {
        // A source inside stays one, and is never a link (FR-21).
        if (hasPart(this.masked, start, end)) return this.written(start, end)
        if (isInTag(this.masked.text, start)) return this.written(start, end)
        const address = safeAddress(node.url)
        const children = this.inlines(node.children, depth)
        if (address === undefined || NOT_A_LINK_TEXT.test(plainText(children))) {
          return this.written(start, end)
        }
        return [{ type: 'link', address, children }]
      }
      default:
        // An image: its text and its address, never a request (FR-4).
        return this.written(start, end)
    }
  }
}

/** From its first fence to one at least as long, alone on the last line. */
function isClosedCode(source: string): boolean {
  const fence = /^(?:`+|~+)/.exec(source)?.[0]
  const last = Math.max(source.lastIndexOf('\n'), source.lastIndexOf('\r')) + 1
  const line = source.slice(last).replace(/^[ \t>]+/, '').trimEnd()
  return fence !== undefined && last > 0 && line.startsWith(fence) && /^(?:`+|~+)$/.test(line)
}

/** `-` or `1.` alone: maybe the start of `-5` or `1.5` (FR-24). */
function isOnlyAMark({ children }: List): boolean {
  return children.length === 1 && children[0].children.length === 0
}

const LINE_ENDS = /\r\n|\r|\n/g

const LINE_END: Inline = { type: 'text', text: '\n' }

/** Texts already decoded, their `<br>` as line breaks. */
function withLineBreaks(children: Inline[]): Inline[] {
  return children.flatMap((node) => {
    if (node.type !== 'text') return [node]
    return node.text
      .replace(/\r\n?/g, '\n')
      .split(LINE_BREAK)
      .flatMap((part, i): Inline[] => [
        ...(i > 0 ? [{ type: 'break' } as const] : []),
        ...(part === '' ? [] : [{ type: 'text', text: part } as const]),
      ])
  })
}

/** Where a node is in the text given to Markdown: every node read from a text has a position. */
function rangeOf({ position }: Nodes): [start: number, end: number] {
  const start = position?.start.offset
  const end = position?.end.offset
  if (start === undefined || end === undefined) throw new Error('A node without a position')
  return [start, end]
}
