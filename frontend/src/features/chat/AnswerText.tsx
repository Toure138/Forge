import type { ReactNode } from 'react'

interface Props {
  /** The answer, untrusted (a model's text): rendered as React text only. */
  text: string
  /** The numbers of the verified citations: a marker `[n]` among them refers to citation n. */
  citationNumbers?: readonly number[]
  /** The citation opened now: its markers, and the sentence before each, are highlighted. */
  openNumber?: number
  /** `marker`: the button activated, which gets the focus back when the citation closes (T085). */
  onCite?: (n: number, marker: HTMLButtonElement) => void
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
export function AnswerText({ text, citationNumbers = [], openNumber, onCite }: Props) {
  return (
    <p className="break-words whitespace-pre-wrap">
      {withMarkers(text, citationNumbers, openNumber, onCite)}
    </p>
  )
}

function withMarkers(
  text: string,
  numbers: readonly number[],
  openNumber: number | undefined,
  onCite: ((n: number, marker: HTMLButtonElement) => void) | undefined,
): ReactNode[] {
  if (onCite === undefined || numbers.length === 0) return [text]
  const parts: ReactNode[] = []
  let last = 0
  /** Where the text before the markers stands in `parts`: `[1][2]` share the same one. */
  let sentence = -1
  for (const match of text.matchAll(MARKER)) {
    const n = Number(match[1])
    if (!numbers.includes(n)) continue
    const before = text.slice(last, match.index)
    parts.push(before)
    if (before.trim() !== '') sentence = parts.length - 1
    const opened = n === openNumber
    const cited = parts[sentence]
    if (opened && typeof cited === 'string') parts[sentence] = underlined(cited, sentence)
    parts.push(
      <button
        key={match.index}
        type="button"
        aria-label={`Ouvrir la citation ${n}`}
        onClick={(e) => onCite(n, e.currentTarget)}
        className={`relative mx-0.5 inline-flex h-6.5 min-w-6.5 cursor-pointer items-center justify-center rounded border px-1.5 align-[1px] text-sm leading-none font-semibold ${
          opened
            ? 'border-brand bg-brand text-on-brand'
            : 'border-edge hover:ring-1 hover:ring-ink'
        }`}
      >
        {/* The brackets stay in the text, for whoever copies the answer. */}
        <span className="sr-only">[</span>
        {n}
        <span className="sr-only">]</span>
      </button>,
    )
    last = match.index + match[0].length
  }
  parts.push(text.slice(last))
  return parts
}

/** The last sentence of `text` underlined: the one that the opened citation supports. */
function underlined(text: string, key: number): ReactNode {
  const start = BEFORE_LAST_SENTENCE.exec(text)?.[0].length ?? 0
  const end = text.trimEnd().length
  return (
    <span key={`sentence-${key}`}>
      {text.slice(0, start)}
      <span className="underline decoration-brand decoration-2 underline-offset-5">
        {text.slice(start, end)}
      </span>
      {text.slice(end)}
    </span>
  )
}
