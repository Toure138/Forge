import { useEffect, useId, useRef } from 'react'

export const LEAVE_UPLOADS_WARNING =
  'Des dépôts sont en cours. Quitter maintenant annule les fichiers qui ne sont pas encore envoyés.'

interface Props {
  /** « Rester » (the default) and Escape: the caller gives the focus back to what asked. */
  onStay: () => void
  /** « Quitter quand même »: the screen is left, its transfers in progress are cancelled. */
  onLeave: () => void
}

/**
 * T083: asked before leaving a screen while files of an upload are still on their way (« Retour
 * à mes bases », another tab of the application). « Rester » has the focus; Escape is « Rester ».
 * The files the server already accepted are not concerned.
 */
export function LeaveUploadsDialog({ onStay, onLeave }: Props) {
  const textId = useId()
  const stay = useRef<HTMLButtonElement>(null)
  useEffect(() => stay.current?.focus(), [])

  return (
    <div
      role="alertdialog"
      aria-label="Dépôts en cours"
      aria-describedby={textId}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return
        e.stopPropagation()
        onStay()
      }}
      className="space-y-2 rounded border border-amber-200 bg-amber-50 p-3 text-sm"
    >
      <p id={textId} className="font-medium text-amber-900">
        {LEAVE_UPLOADS_WARNING}
      </p>
      <div className="flex gap-2">
        <button
          ref={stay}
          type="button"
          onClick={onStay}
          className="rounded bg-indigo-600 px-2 py-1 text-white"
        >
          Rester
        </button>
        <button
          type="button"
          onClick={onLeave}
          className="rounded border border-slate-300 px-2 py-1"
        >
          Quitter quand même
        </button>
      </div>
    </div>
  )
}
