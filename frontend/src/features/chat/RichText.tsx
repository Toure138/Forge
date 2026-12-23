import type { ReactNode } from 'react'
import { type CitationMarkers, CitedText, type TextRange } from './AnswerText'

interface Props extends CitationMarkers {
  /** The result of an analysis, untrusted (a model's text): only React elements and text. */
  text: string
}

/**
 * The result of the Analyst, formatted (spec 012, FR-10, AC-7). Four forms are known: headings,
 * lists, tables and bold. Anything else (link, image, HTML) stays text, as written: never
 * `dangerouslySetInnerHTML`, never an `img` nor an `a`. The analysis reads each line once or
 * twice, whatever the text.
 */
export function RichText({ text, ...markers }: Props) {
  const inline = (written: string) => <Inline written={written} {...markers} />
  return (
    <div className="space-y-4 break-words">
      {parseBlocks(text).map((block, i) => {
        switch (block.kind) {
          case 'heading':
            return (
              <Heading key={i} level={block.level}>
                {inline(block.text)}
              </Heading>
            )
          case 'list':
            return <List key={i} list={block} inline={inline} />
          case 'table':
            return <Table key={i} table={block} inline={inline} />
          case 'paragraph':
            return (
              <p key={i} className="whitespace-pre-wrap">
                {inline(block.text)}
              </p>
            )
        }
      })}
    </div>
  )
}

type RenderInline = (written: string) => ReactNode

function Inline({ written, ...markers }: CitationMarkers & { written: string }) {
  return <CitedText {...parseBold(written)} {...markers} />
}

/** The page has its title (h1) and each request is one (h2): those of the result come below. */
function Heading({ level, children }: { level: number; children: ReactNode }) {
  switch (level) {
    case 1:
      return <h3 className="pt-2 text-xl leading-snug font-bold text-pretty">{children}</h3>
    case 2:
      return <h4 className="pt-2 text-lg leading-snug font-bold text-pretty">{children}</h4>
    case 3:
      return <h5 className="pt-1 leading-snug font-bold text-pretty">{children}</h5>
    default:
      return <h6 className="pt-1 leading-snug font-semibold text-pretty">{children}</h6>
  }
}

function List({ list, inline }: { list: ListBlock; inline: RenderInline }) {
  const items = list.items.map((item, i) => (
    // The number written, never one counted again: « 3. » stays 3.
    <li key={i} value={item.number}>
      <span className="whitespace-pre-wrap">{inline(item.text)}</span>
      {item.lists.map((nested, j) => (
        <List key={j} list={nested} inline={inline} />
      ))}
    </li>
  ))
  return list.ordered ? (
    <ol className="list-decimal space-y-1 pl-8">{items}</ol>
  ) : (
    <ul className="list-disc space-y-1 pl-6">{items}</ul>
  )
}

const CELL = 'min-w-32 px-3 py-2 align-top'

function Table({ table, inline }: { table: TableBlock; inline: RenderInline }) {
  return (
    // Focusable: a wide table scrolls with the keyboard too.
    <div
      role="region"
      aria-label={`Tableau ${table.number}`}
      tabIndex={0}
      className="overflow-x-auto rounded-lg border border-line"
    >
      <table className="w-full text-left text-[0.9375rem] leading-normal">
        <thead className="border-b border-edge bg-control">
          <tr>
            {table.header.map((cell, i) =>
              // The corner of a comparison is often empty: it is the header of nothing.
              cell === '' ? (
                <td key={i} className={CELL} />
              ) : (
                <th key={i} scope="col" className={`${CELL} font-semibold`}>
                  {inline(cell)}
                </th>
              ),
            )}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, i) => (
            <tr key={i} className="border-b border-line last:border-b-0">
              {table.header.map((_, j) => (
                <td key={j} className={CELL}>
                  {inline(row[j] ?? '')}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

interface HeadingBlock {
  kind: 'heading'
  /** As written: 1 for `#`. */
  level: number
  text: string
}

interface ListItem {
  number: number | undefined
  text: string
  lists: ListBlock[]
}

interface ListBlock {
  kind: 'list'
  ordered: boolean
  items: ListItem[]
}

interface TableBlock {
  kind: 'table'
  /** Its place among the tables of the text, from 1: it names its zone. */
  number: number
  header: string[]
  /** At most as many cells as the header. */
  rows: string[][]
}

interface ParagraphBlock {
  kind: 'paragraph'
  text: string
}

type Block = HeadingBlock | ListBlock | TableBlock | ParagraphBlock

// The text is hostile: no expression below can match the same characters in two ways.
const HEADING = /^ {0,3}(#{1,6})[ \t]+(?=\S)/
const ITEM = /^([ \t]*)(?:[-*+]|(\d{1,9})[.)])[ \t]+(?=\S)/
const TABLE_RULE = /^:?-+:?$/

/** Deeper items join the last level: a text cannot ask for endless nesting. */
const MAX_LIST_DEPTH = 4

function parseBlocks(text: string): Block[] {
  const lines = text.replace(/\r\n?/g, '\n').split('\n')
  const blocks: Block[] = []
  let paragraph: string[] = []
  let list: ListBuilder | undefined
  let afterBlank = false
  let tables = 0

  const endParagraph = () => {
    if (paragraph.length > 0) blocks.push({ kind: 'paragraph', text: paragraph.join('\n') })
    paragraph = []
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (line.trim() === '') {
      endParagraph()
      afterBlank = true
      continue
    }
    const separated = afterBlank
    afterBlank = false

    const heading = HEADING.exec(line)
    if (heading !== null) {
      endParagraph()
      list = undefined
      const written = line.slice(heading[0].length).trimEnd()
      blocks.push({ kind: 'heading', level: heading[1].length, text: written })
      continue
    }

    const header = tableHeader(line, lines[i + 1])
    if (header !== undefined) {
      list = undefined
      const first = i
      const rows: string[][] = []
      i += 1
      while (i + 1 < lines.length && lines[i + 1].includes('|')) rows.push(cells(lines[++i]))
      if (rows.every((row) => row.length <= header.length)) {
        endParagraph()
        blocks.push({ kind: 'table', number: ++tables, header, rows })
      } else {
        // A cell without a column: shown elsewhere, it would be a false comparison.
        paragraph.push(...lines.slice(first, i + 1))
      }
      continue
    }

    const item = ITEM.exec(line)
    if (item !== null) {
      endParagraph()
      const number = item[2] === undefined ? undefined : Number(item[2])
      const added = { number, text: line.slice(item[0].length).trimEnd(), lists: [] }
      if (list === undefined || !list.add(added, width(item[1]))) {
        list = new ListBuilder(added, width(item[1]))
        blocks.push(list.root)
      }
      continue
    }

    if (list !== undefined && /^[ \t]/.test(line)) {
      list.last.text += `${separated ? '\n\n' : '\n'}${line.trim()}`
      continue
    }
    list = undefined
    paragraph.push(line)
  }
  endParagraph()
  return blocks
}

/** Puts each item at its depth, from its indentation. */
class ListBuilder {
  readonly root: ListBlock
  last: ListItem
  /** The lists still open, from the root to the current one. */
  private readonly open: { list: ListBlock; indent: number }[]

  constructor(item: ListItem, indent: number) {
    this.root = newList(item)
    this.last = item
    this.open = [{ list: this.root, indent }]
  }

  /** False if the item starts another list at the root. */
  add(item: ListItem, indent: number): boolean {
    while (this.open.length > 1 && this.open[this.open.length - 1].indent > indent) this.open.pop()
    const current = this.open[this.open.length - 1]
    const ordered = item.number !== undefined
    if (indent > current.indent && this.open.length < MAX_LIST_DEPTH) {
      const list = newList(item)
      current.list.items[current.list.items.length - 1].lists.push(list)
      this.open.push({ list, indent })
    } else if (current.list.ordered === ordered) {
      current.list.items.push(item)
    } else if (this.open.length === 1) {
      return false
    } else {
      // Bullets after numbers (or the reverse), under the same item.
      const parent = this.open[this.open.length - 2].list
      const list = newList(item)
      parent.items[parent.items.length - 1].lists.push(list)
      this.open[this.open.length - 1] = { list, indent }
    }
    this.last = item
    return true
  }
}

function newList(item: ListItem): ListBlock {
  return { kind: 'list', ordered: item.number !== undefined, items: [item] }
}

function width(indentation: string): number {
  let total = 0
  for (const char of indentation) total += char === '\t' ? 4 : 1
  return total
}

/** The headers, if `line` and the rule below it (`|---|---|`) start a table. */
function tableHeader(line: string, below: string | undefined): string[] | undefined {
  if (below === undefined || !line.includes('|') || !below.includes('|')) return undefined
  const rule = cells(below)
  if (!rule.every((cell) => TABLE_RULE.test(cell))) return undefined
  const header = cells(line)
  return header.length === rule.length ? header : undefined
}

/** The cells of a line, without its outer bars. `\|` is a bar written in a cell. */
function cells(line: string): string[] {
  const written = line.trim()
  const found: string[] = []
  let cell = ''
  for (let i = written.startsWith('|') ? 1 : 0; i < written.length; i++) {
    if (written[i] === '\\' && written[i + 1] === '|') {
      cell += '|'
      i++
    } else if (written[i] === '|') {
      found.push(cell.trim())
      cell = ''
      if (i === written.length - 1) return found
    } else {
      cell += written[i]
    }
  }
  found.push(cell.trim())
  return found
}

const BOLD = '**'
const STARS = /\*+/g

/** The text without the `**` of its bold parts, and where these parts are. */
function parseBold(written: string): { text: string; bold: TextRange[] } {
  const pairs: TextRange[] = []
  let opening: number | undefined
  for (const { 0: stars, index } of written.matchAll(STARS)) {
    if (stars !== BOLD) continue
    const before = written.charAt(index - 1)
    const after = written.charAt(index + BOLD.length)
    // `[**1**]` is not a marker the server has verified: without its stars, it would become one.
    if (/[[\d]/.test(before) && /[\]\d]/.test(after)) continue
    if (opening !== undefined && touches(before, after)) {
      pairs.push({ start: opening, end: index })
      opening = undefined
    } else if (touches(after, before)) {
      opening = index
    }
  }

  const bold: TextRange[] = []
  let text = ''
  let at = 0
  for (const { start, end } of pairs) {
    text += written.slice(at, start)
    const from = text.length
    text += written.slice(start + BOLD.length, end)
    bold.push({ start: from, end: text.length })
    at = end + BOLD.length
  }
  return { text: text + written.slice(at), bold }
}

/** Whether `**` holds to the word on its `inside` (CommonMark's rule), as in `f(**args)`. */
function touches(inside: string, outside: string): boolean {
  if (isSpace(inside)) return false
  return !PUNCTUATION.test(inside) || isSpace(outside) || PUNCTUATION.test(outside)
}

const PUNCTUATION = /[\p{P}\p{S}]/u

/** The ends of the text count as spaces. */
function isSpace(char: string): boolean {
  return char.trim() === ''
}
