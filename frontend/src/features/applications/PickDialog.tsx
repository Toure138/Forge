import { type KeyboardEvent, type ReactNode, type Ref, useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { BUTTON } from '../agents/styles'

const STOPS =
  'button:not(:disabled), input:not(:disabled), select, textarea, summary, a[href], [tabindex="0"]'

/** Something asked to the server: on its way, refused, or there. */
export type Asked<Found> =
  | { status: 'asking' }
  | { status: 'refused'; message: string }
  | { status: 'found'; found: Found }

/**
 * To take something into a discussion (specs 051 and 052), over it: the discussion keeps what is
 * typed. The whole screen on a phone. What it holds sets the first focus.
 */
export function PickDialog({
  label,
  onClose,
  footer,
  children,
}: {
  label: string
  onClose: () => void
  /** The decision, always in sight; false: nothing to decide yet. */
  footer: ReactNode
  children: ReactNode
}) {
  const box = useRef<HTMLDivElement>(null)
  // A button that did its work and is gone leaves the focus in the window.
  useEffect(() => {
    if (document.activeElement === document.body) box.current?.focus()
  })
  const onKeyDown = (e: KeyboardEvent) => {
    // The screen behind has its own keys.
    e.stopPropagation()
    if (e.key === 'Escape') onClose()
    if (e.key !== 'Tab') return
    const stops = [...(box.current?.querySelectorAll<HTMLElement>(STOPS) ?? [])]
    const at = stops.findIndex((stop) => stop === document.activeElement)
    const isLast = e.shiftKey ? at <= 0 : at === stops.length - 1
    if (!isLast) return
    e.preventDefault()
    stops.at(e.shiftKey ? -1 : 0)?.focus()
  }
  return createPortal(
    <div
      className="fixed inset-0 z-40 grid place-items-center bg-black/55 split:p-6"
      onMouseDown={(e) => e.target === e.currentTarget && e.preventDefault()}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal
        aria-label={label}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className="flex h-full max-h-full w-full min-w-0 flex-col overflow-hidden bg-page text-base leading-normal text-ink outline-none split:h-[80dvh] split:max-w-3xl split:rounded-lg split:border split:border-line"
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-2">
          <h2 className="font-semibold">{label}</h2>
          <button type="button" onClick={onClose} className={BUTTON}>
            Fermer
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">{children}</div>
        {footer !== false && (
          <div className="shrink-0 space-y-2 border-t border-line px-4 py-3">{footer}</div>
        )}
      </div>
    </div>,
    document.body,
  )
}

export function StepTitle({
  titleRef,
  text,
  detail,
}: {
  titleRef: Ref<HTMLHeadingElement>
  text: string
  detail: string | null
}) {
  return (
    <div className="leading-snug wrap-anywhere">
      <h3 ref={titleRef} tabIndex={-1} className="text-lg font-semibold outline-none">
        {text}
      </h3>
      {detail !== null && <p className="text-sm text-muted">{detail}</p>}
    </div>
  )
}

/** On its way, refused with « Réessayer », or there. */
export function Shown<Found>({
  asked,
  waiting,
  onRetry,
  children,
}: {
  asked: Asked<Found>
  waiting: string
  onRetry: () => void
  children: (found: Found) => ReactNode
}) {
  switch (asked.status) {
    case 'asking':
      return (
        <p role="status" className="text-muted">
          {waiting}
        </p>
      )
    case 'refused':
      return (
        <div className="space-y-3">
          <p role="alert" className="text-danger">
            {asked.message}
          </p>
          <button type="button" onClick={onRetry} className={BUTTON}>
            Réessayer
          </button>
        </div>
      )
    case 'found':
      return children(asked.found)
  }
}

/** The first rows of some data: untrusted text. */
export function FirstRows({ columns, rows }: { columns: readonly string[]; rows: readonly string[][] }) {
  return (
    <div
      role="region"
      aria-label="Premières lignes"
      tabIndex={0}
      className="overflow-x-auto rounded-lg border border-line"
    >
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-line">
            {columns.map((column, at) => (
              <th key={at} scope="col" className="px-3 py-2 font-semibold whitespace-nowrap">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((row, line) => (
            <tr key={line}>
              {row.map((cell, at) => (
                <td key={at} className="max-w-72 min-w-24 px-3 py-2 align-top wrap-break-word">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
