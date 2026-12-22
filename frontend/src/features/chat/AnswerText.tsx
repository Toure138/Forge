import type { ReactNode } from 'react'

interface Props {
  /** The answer, untrusted (a model's text): rendered as React text only. */
  text: string
  /** The numbers of the verified citations: a marker `[n]` among them refers to citation n. */
  citationNumbers?: readonly number[]
  /** `marker`: the button activated, which gets the focus back when the citation closes (T085). */
  onCite?: (n: number, marker: HTMLButtonElement) => void
}

/** One marker per citation once verified (`[1][2]`, plan « Note après T049 »). */
const MARKER = /\[(\d+)\]/g

/**
 * An answer as plain text (FR-59, AC-74): no Markdown nor HTML is interpreted, so a remote image
 * is never loaded and a link is never clickable; their addresses stay visible as text. Never
 * `dangerouslySetInnerHTML`, never an `img` nor an `a`. Only the markers of verified citations
 * become buttons that open them; any other text in brackets stays text.
 */
export function AnswerText({ text, citationNumbers = [], onCite }: Props) {
  return <p className="whitespace-pre-wrap break-words">{withMarkers(text, citationNumbers, onCite)}</p>
}

function withMarkers(
  text: string,
  numbers: readonly number[],
  onCite: ((n: number, marker: HTMLButtonElement) => void) | undefined,
): ReactNode[] {
  if (onCite === undefined || numbers.length === 0) return [text]
  const parts: ReactNode[] = []
  let last = 0
  for (const match of text.matchAll(MARKER)) {
    const n = Number(match[1])
    if (!numbers.includes(n)) continue
    parts.push(text.slice(last, match.index))
    parts.push(
      <button
        key={match.index}
        type="button"
        aria-label={`Ouvrir la citation ${n}`}
        onClick={(e) => onCite(n, e.currentTarget)}
        className="mx-0.5 rounded px-0.5 align-super text-xs font-medium text-indigo-700 underline decoration-dotted hover:bg-indigo-50 focus:outline-indigo-500"
      >
        {match[0]}
      </button>,
    )
    last = match.index + match[0].length
  }
  parts.push(text.slice(last))
  return parts
}
