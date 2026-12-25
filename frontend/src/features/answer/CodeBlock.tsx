import { useMemo, useState } from 'react'
import { BUTTON } from '../agents/styles'
import { CopyButton } from '../chat/CopyButton'
import { saveBlob } from '../chat/useCitationViewer'
import { BlockActions } from './BlockActions'
import type { Color, Colored } from './highlight'
import { hiddenMadeVisible } from './invisible'
import { languageOf } from './languages'
import { onDemand } from './onDemand'
import { ShowAllButton } from './ShowAllButton'

const useHighlight = onDemand(() => import('./highlight'))

interface Props {
  /** The code, untrusted, as the model wrote it: copied and saved without any change. */
  code: string
  /** The language written above the code. */
  language?: string | null
  /** The block is still being written: its colour comes once, when it is closed. */
  growing?: boolean
}

const COLORS: Record<Color, string> = {
  comment: 'text-muted italic',
  keyword: 'text-code-keyword',
  string: 'text-code-string',
  number: 'text-code-number',
  name: 'text-code-name',
}

/** Beyond it, a code is reduced to its first lines (spec 025, « Performance »). */
const LINES_SHOWN = 30

/**
 * A block of code (FR-10, FR-12 to FR-14): its language, its text and what can be done with it. It
 * scrolls in its own zone, always from left to right. The colour of a known language comes after
 * the text, without moving it (FR-11). A hidden character is shown by its number: it could make the
 * code say something else than what it does.
 */
export function CodeBlock({ code, language: written, growing = false }: Props) {
  const [expanded, setExpanded] = useState(false)
  const language = languageOf(written)
  /** Ends the accessible name of each button: « Copier le code SQL ». */
  const subject = language === undefined ? 'code' : `code ${language.name}`
  // Windows line ends are ordinary: only a lone `\r` is a hidden character.
  const text = code.replaceAll('\r\n', '\n')
  const lines = text.split('\n')
  const long = lines.length > LINES_SHOWN
  const shown = long && !expanded ? lines.slice(0, LINES_SHOWN).join('\n') : text

  const grammar = growing ? undefined : language?.grammar
  const highlight = useHighlight(grammar !== undefined)?.highlight
  // The whole code: a comment may open before the first line shown.
  const colored = useMemo(
    () => (grammar === undefined ? undefined : highlight?.(text, grammar)),
    [highlight, text, grammar],
  )

  return (
    <div dir="ltr" className="overflow-hidden rounded-lg border border-line text-left">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line px-3 py-1.5">
        <p className="min-w-0 text-sm font-semibold wrap-anywhere">{language?.name ?? 'Code'}</p>
        <BlockActions>
          <CopyButton text={code} subject={`le ${subject}`} />
          <button
            type="button"
            onClick={() =>
              saveBlob(
                new Blob([code], { type: 'text/plain;charset=utf-8' }),
                `code.${language?.extension ?? 'txt'}`,
              )
            }
            className={`${BUTTON} relative`}
          >
            <span>
              Télécharger <span className="sr-only">le {subject}</span>
            </span>
          </button>
        </BlockActions>
      </div>
      {hasHidden(code) && (
        <p className="border-b border-line px-3 py-2 text-sm text-warn">
          Ce code contient des caractères invisibles. Chacun est montré par son numéro, comme U+202E.
        </p>
      )}
      {/* Focusable: a wide code scrolls with the keyboard too. */}
      <pre
        role="region"
        aria-label={language === undefined ? 'Code' : `Code ${language.name}`}
        tabIndex={0}
        className="overflow-x-auto px-3 py-3 font-mono text-sm leading-relaxed whitespace-pre focus-visible:-outline-offset-2"
      >
        {colored === undefined ? (
          <CodeText text={shown} />
        ) : (
          startOf(colored, shown.length).map((part, i) =>
            part.color === undefined ? (
              <CodeText key={i} text={part.text} />
            ) : (
              <span key={i} className={COLORS[part.color]}>
                <CodeText text={part.text} />
              </span>
            ),
          )
        )}
      </pre>
      {long && (
        <div className="border-t border-line px-3 py-1.5">
          <ShowAllButton
            expanded={expanded}
            onToggle={() => setExpanded(!expanded)}
            lines={lines.length}
            subject={subject}
          />
        </div>
      )}
    </div>
  )
}

/** The parts that make the first `length` signs of a code. */
function startOf(parts: readonly Colored[], length: number): Colored[] {
  const start: Colored[] = []
  let left = length
  for (const part of parts) {
    if (left <= 0) break
    start.push(part.text.length <= left ? part : { ...part, text: part.text.slice(0, left) })
    left -= part.text.length
  }
  return start
}

/** A code as React text, its hidden characters shown by their number. */
function CodeText({ text }: { text: string }) {
  return hiddenMadeVisible(text).map((piece, i) =>
    piece.hidden ? (
      <span key={i} className="rounded-sm border border-warn px-0.5 text-xs text-warn">
        {piece.text}
      </span>
    ) : (
      piece.text
    ),
  )
}

function hasHidden(code: string): boolean {
  return hiddenMadeVisible(code.replaceAll('\r\n', '\n')).some((piece) => piece.hidden)
}
