import { type ReactNode, useEffect, useId, useRef, useState } from 'react'
import { BUTTON, DANGER_BUTTON } from './styles'

interface Props {
  /** The question; a name in it is plain text. */
  title: string
  /** What the action does, when the question does not say it. */
  children?: ReactNode
  confirmLabel: string
  cancelLabel: string
  busy?: boolean
  onConfirm: () => void
  /** The cancel button (focused first) and Escape. */
  onCancel: () => void
}

/** No quotation mark alone at the end or at the start of a line; screen readers get plain spaces. */
const unbroken = (title: string) => title.replace(/(?<=«) | (?=[»?])/g, '\u00a0')

/**
 * The question asked before an action on an agent that cannot be undone. When it closes, the focus
 * goes back to what asked it, unless the caller has already placed it.
 */
export function ConfirmBox({
  title,
  children,
  confirmLabel,
  cancelLabel,
  busy = false,
  onConfirm,
  onCancel,
}: Props) {
  const textId = useId()
  const cancel = useRef<HTMLButtonElement>(null)
  const [opener] = useState(() => document.activeElement)
  useEffect(() => {
    cancel.current?.focus()
    return () => {
      const placed = document.activeElement
      if (placed !== null && placed !== document.body) return
      if (opener instanceof HTMLElement) opener.focus()
    }
  }, [opener])

  return (
    <div
      role="alertdialog"
      aria-label={title}
      aria-describedby={children === undefined ? undefined : textId}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return
        e.stopPropagation()
        onCancel()
      }}
      className="rounded-lg border border-warn bg-page p-4"
    >
      <p className="font-semibold wrap-anywhere">{unbroken(title)}</p>
      {children !== undefined && (
        <p id={textId} className="mt-1 text-sm text-pretty text-muted">
          {children}
        </p>
      )}
      <div className="mt-3.5 flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={onConfirm} className={DANGER_BUTTON}>
          {confirmLabel}
        </button>
        <button ref={cancel} type="button" onClick={onCancel} className={BUTTON}>
          {cancelLabel}
        </button>
      </div>
    </div>
  )
}
