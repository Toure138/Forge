import { CitationButton } from '../answer/CitationButton'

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

function CitedText({ text, citationNumbers = [], openNumber, onCite }: Props) {
  if (onCite === undefined || citationNumbers.length === 0) return text
  return splitAtMarkers(text, citationNumbers, openNumber).map((piece) => {
    if (piece.kind === 'text') {
      const written = text.slice(piece.start, piece.end)
      return piece.opened ? <Underlined key={piece.start} text={written} /> : written
    }
    const { n, start } = piece
    return <CitationButton key={start} n={n} opened={n === openNumber} onCite={onCite} />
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

/** The last sentence of `text` underlined: the one that the opened citation supports. */
function Underlined({ text }: { text: string }) {
  const start = BEFORE_LAST_SENTENCE.exec(text)?.[0].length ?? 0
  const end = text.trimEnd().length
  return (
    <span>
      {text.slice(0, start)}
      <span className="underline decoration-brand decoration-2 underline-offset-5">
        {text.slice(start, end)}
      </span>
      {text.slice(end)}
    </span>
  )
}
