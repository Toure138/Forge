import { type MouseEvent, useState } from 'react'
import { BUTTON } from '../agents/styles'
import { CopyButton } from '../chat/CopyButton'
import { saveBlob } from '../chat/useCitationViewer'
import { hiddenMadeVisible } from './invisible'
import { languageOf } from './languages'

interface Props {
  /** The code, untrusted, as the model wrote it: copied and saved without any change. */
  code: string
  /** The language written above the code. */
  language?: string | null
}

/** Beyond it, a code is reduced to its first lines (spec 025, « Performance »). */
const LINES_SHOWN = 30

/**
 * A block of code (FR-10, FR-12 to FR-14): its language, its text and what can be done with it. It
 * scrolls in its own zone, always from left to right. A hidden character is shown by its number:
 * it could make the code say something else than what it does.
 */
export function CodeBlock({ code, language: written }: Props) {
  const [expanded, setExpanded] = useState(false)
  const language = languageOf(written)
  /** Ends the accessible name of each button: « Copier le code SQL ». */
  const subject = language === undefined ? 'code' : `code ${language.name}`
  // Windows line ends are ordinary: only a lone `\r` is a hidden character.
  const lines = code.replaceAll('\r\n', '\n').split('\n')
  const long = lines.length > LINES_SHOWN
  const shown = (long && !expanded ? lines.slice(0, LINES_SHOWN) : lines).join('\n')

  const toggle = (e: MouseEvent<HTMLButtonElement>) => {
    const button = e.currentTarget
    setExpanded(!expanded)
    // Once reduced, the button is far above. `scrollIntoView` is absent from jsdom.
    if (expanded) requestAnimationFrame(() => button.scrollIntoView?.({ block: 'nearest' }))
  }

  return (
    <div dir="ltr" className="overflow-hidden rounded-lg border border-line text-left">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line px-3 py-1.5">
        <p className="min-w-0 text-sm font-semibold wrap-anywhere">{language?.name ?? 'Code'}</p>
        <div className="flex flex-wrap items-center gap-2">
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
        </div>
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
        <CodeText text={shown} />
      </pre>
      {long && (
        <div className="border-t border-line px-3 py-1.5">
          <button
            type="button"
            aria-expanded={expanded}
            onClick={toggle}
            className={`${BUTTON} relative`}
          >
            <span>
              {expanded ? 'Réduire' : `Tout afficher (${lines.length} lignes)`}{' '}
              <span className="sr-only">
                {expanded ? 'le ' : 'du '}
                {subject}
              </span>
            </span>
          </button>
        </div>
      )}
    </div>
  )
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
