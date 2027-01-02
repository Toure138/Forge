import { type ReactNode, type RefObject, useId } from 'react'
import { Icon } from '../layout/Icon'
import { passageParts } from './passageParts'

interface Props {
  n: number
  /** « Source n », which takes the focus. */
  titleRef: RefObject<HTMLParagraphElement | null>
  /** Alone in its panel: back to the list, and close it all. Under its line, neither. */
  onBack?: () => void
  onClose?: () => void
  /** What the source is; then what can be done with it. */
  about: ReactNode
  actions?: ReactNode
  /** Between the title and the passage. */
  notices?: ReactNode
  children: ReactNode
}

/** A source opened from an answer: that of a document, or a page of the web. */
export function PassageFrame({
  n,
  titleRef,
  onBack,
  onClose,
  about,
  actions,
  notices,
  children,
}: Props) {
  const titleId = useId()
  return (
    <section aria-labelledby={titleId} className="flex min-h-0 flex-1 flex-col bg-desk">
      {onBack !== undefined && (
        <button
          type="button"
          onClick={onBack}
          className="mx-4 mt-2 -mb-1 inline-flex min-h-11 shrink-0 cursor-pointer items-center gap-2 self-start rounded-lg text-[0.9375rem] font-medium hover:underline"
        >
          <Icon name="back" />
          Toutes les sources
        </button>
      )}
      <div className="flex min-h-19 shrink-0 items-center gap-3 border-b border-line px-4 py-3 split:px-6">
        <div className="min-w-0 flex-1">
          <p
            id={titleId}
            ref={titleRef}
            tabIndex={-1}
            // On a phone, its focus brings the start of the passage on the screen too.
            className="-mx-1 w-fit rounded-sm px-1 text-[0.8125rem] leading-snug text-muted outline-offset-0 max-split:scroll-mb-80"
          >
            {`Source ${n}`}
          </p>
          {about}
        </div>
        {actions}
        {onClose !== undefined && (
          <button
            type="button"
            onClick={onClose}
            aria-label={`Fermer la source ${n}`}
            className="min-h-11 shrink-0 cursor-pointer rounded-full bg-control px-4 text-[0.9375rem] font-medium hover:bg-control-hover"
          >
            Fermer
          </button>
        )}
      </div>
      {notices}
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-4 split:px-6 split:py-7">
        {children}
      </div>
    </section>
  )
}

/** The words of a source, as on a page: React text only. */
export function PassagePaper({ text }: { text: string }) {
  return (
    <div className="mx-auto max-w-150 bg-paper px-6 py-8 font-serif text-base leading-[1.75] text-paper-ink shadow-md split:min-h-120 split:px-14 split:py-13">
      {passageParts(text).map((part, n) =>
        'text' in part ? (
          <p key={n} className="break-words whitespace-pre-wrap not-first:mt-4">
            <span className="highlighter motion-safe:animate-mark">{part.text}</span>
          </p>
        ) : (
          <SheetRows key={n} {...part} />
        ),
      )}
    </div>
  )
}

function SheetRows({ header, rows }: { header: readonly string[]; rows: readonly string[][] }) {
  return (
    // Out of the margins of the page: a sheet is wide.
    <div
      tabIndex={0}
      role="region"
      aria-label="Lignes du passage"
      className="-mx-4 overflow-x-auto font-sans text-sm leading-snug not-first:mt-4 split:-mx-10"
    >
      <table className="w-full border-collapse text-left">
        <thead>
          <tr className="border-b border-current">
            {header.map((cell, n) => (
              <th key={n} scope="col" className="px-2 py-2 font-semibold">
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, n) => (
            <tr key={n} className="border-b border-current/20">
              {row.map((cell, m) => (
                <td key={m} className="px-2 py-2 align-top">
                  <span className="highlighter">{cell}</span>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
