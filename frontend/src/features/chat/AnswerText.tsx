import type { ReactNode } from 'react'

/** What makes the markers `[n]` of a text open the citations of the answer. */
export interface CitationMarkers {
  /** The numbers of the verified citations: a marker `[n]` among them refers to citation n. */
  citationNumbers?: readonly number[]
  /** The citation opened now: its markers, and the sentence before each, are highlighted. */
  openNumber?: number
  /** `marker`: the button activated, which gets the focus back when the citation closes (T085). */
  onCite?: (n: number, marker: HTMLButtonElement) => void
}

interface Props extends CitationMarkers {
  /** The answer, untrusted (a model's text): rendered as React text only. */
  text: string
}

/** A part of a text, `end` excluded. */
export interface TextRange {
  start: number
  end: number
}

/** One marker per citation once verified (`[1][2]`, plan « Note après T049 »). */
const MARKER = /\[(\d+)\]/g

/** Everything up to the start of the last sentence (its own final point does not count). */
const BEFORE_LAST_SENTENCE = /^[\s\S]*(?:[.!?…]\s+|\n)(?=\S)/

/**
 * An answer as plain text (FR-59, AC-74): no Markdown nor HTML is interpreted, so a remote image
 * is never loaded and a link is never clickable; their addresses stay visible as text. Never
 * `dangerouslySetInnerHTML`, never an `img` nor an `a`. Only the markers of verified citations
 * become buttons that open them; any other text in brackets stays text.
 */
export function AnswerText({ text, ...markers }: Props) {
  return (
    <p className="break-words whitespace-pre-wrap">
      <CitedText text={text} {...markers} />
    </p>
  )
}

type Piece =
  | { kind: 'text'; start: number; end: number; opened: boolean }
  | { kind: 'marker'; start: number; n: number }

/**
 * The text of an answer, its verified markers as buttons: shared by `AnswerText` and `RichText`,
 * so both follow the same rule. `bold`: the parts in bold, in order and apart from each other.
 */
export function CitedText({
  text,
  bold = [],
  citationNumbers = [],
  openNumber,
  onCite,
}: Props & { bold?: readonly TextRange[] }) {
  const slice = slicer(text, bold)
  if (onCite === undefined || citationNumbers.length === 0) return slice(0, text.length)
  return splitAtMarkers(text, citationNumbers, openNumber).map((piece) => {
    if (piece.kind === 'text') {
      return piece.opened ? underlined(text, piece, slice) : slice(piece.start, piece.end)
    }
    const { n, start } = piece
    return (
      <button
        key={start}
        type="button"
        aria-label={`Ouvrir la citation ${n}`}
        onClick={(e) => onCite(n, e.currentTarget)}
        className={`relative mx-0.5 inline-flex h-6.5 min-w-6.5 cursor-pointer items-center justify-center rounded border px-1.5 align-[1px] text-sm leading-none font-semibold ${
          n === openNumber
            ? 'border-brand bg-brand text-on-brand'
            : 'border-edge hover:ring-1 hover:ring-ink'
        }`}
      >
        {/* The brackets stay in the text, for whoever copies the answer. */}
        <span className="sr-only">[</span>
        {n}
        <span className="sr-only">]</span>
      </button>
    )
  })
}

function splitAtMarkers(
  text: string,
  numbers: readonly number[],
  openNumber: number | undefined,
): Piece[] {
  const pieces: Piece[] = []
  let last = 0
  /** The text before the markers: `[1][2]` share the same one. */
  let sentence: Extract<Piece, { kind: 'text' }> | undefined
  for (const match of text.matchAll(MARKER)) {
    const n = Number(match[1])
    if (!numbers.includes(n)) continue
    const before = { kind: 'text' as const, start: last, end: match.index, opened: false }
    pieces.push(before)
    if (text.slice(before.start, before.end).trim() !== '') sentence = before
    if (n === openNumber && sentence !== undefined) sentence.opened = true
    pieces.push({ kind: 'marker', start: match.index, n })
    last = match.index + match[0].length
  }
  pieces.push({ kind: 'text', start: last, end: text.length, opened: false })
  return pieces
}

type Slice = (start: number, end: number) => ReactNode

/** Parts of `text` with their bold. To be asked in order: the bold already passed is skipped. */
function slicer(text: string, bold: readonly TextRange[]): Slice {
  if (bold.length === 0) return (start, end) => text.slice(start, end)
  let next = 0
  return (start, end) => {
    const parts: ReactNode[] = []
    let at = start
    while (next < bold.length && bold[next].end <= start) next++
    for (let i = next; i < bold.length && bold[i].start < end; i++) {
      const from = Math.max(bold[i].start, start)
      const to = Math.min(bold[i].end, end)
      parts.push(text.slice(at, from), <strong key={from}>{text.slice(from, to)}</strong>)
      at = to
    }
    parts.push(text.slice(at, end))
    return parts
  }
}

/** The last sentence of `part` underlined: the one that the opened citation supports. */
function underlined(text: string, part: TextRange, slice: Slice): ReactNode {
  const written = text.slice(part.start, part.end)
  const start = part.start + (BEFORE_LAST_SENTENCE.exec(written)?.[0].length ?? 0)
  const end = part.start + written.trimEnd().length
  return (
    <span key={`sentence-${part.start}`}>
      {slice(part.start, start)}
      <span className="underline decoration-brand decoration-2 underline-offset-5">
        {slice(start, end)}
      </span>
      {slice(end, part.end)}
    </span>
  )
}
