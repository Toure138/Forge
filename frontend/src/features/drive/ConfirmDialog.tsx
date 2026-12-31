import { type ReactNode, useEffect, useId, useRef } from 'react'
import { CONFIRM_DANGER, SMALL_BUTTON } from '../agents/styles'

interface Props {
  /** Accessible name; a name that comes from Drive stays React text (FR-63). */
  label: string
  /** What the action does, said before it is confirmed. */
  children: ReactNode
  confirmLabel: string
  busy: boolean
  onConfirm: () => void
  /** « Annuler » (focused first) and Escape: the caller gives the focus back to what asked. */
  onCancel: () => void
}

/** The confirmation of an action on Drive that cannot be undone (FR-9, FR-14). */
export function ConfirmDialog({ label, children, confirmLabel, busy, onConfirm, onCancel }: Props) {
  const textId = useId()
  const cancel = useRef<HTMLButtonElement>(null)
  useEffect(() => cancel.current?.focus(), [])

  return (
    <div
      role="alertdialog"
      aria-label={label}
      aria-describedby={textId}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return
        e.stopPropagation()
        onCancel()
      }}
      className="space-y-3 rounded-lg border border-danger bg-page p-4 text-sm"
    >
      <p id={textId} className="break-words">
        {children}
      </p>
      <div className="flex gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={onConfirm}
          className={CONFIRM_DANGER}
        >
          {confirmLabel}
        </button>
        <button
          ref={cancel}
          type="button"
          onClick={onCancel}
          className={SMALL_BUTTON}
        >
          Annuler
        </button>
      </div>
    </div>
  )
}
