import { type ReactNode, useState } from 'react'
import { messageFor } from '../../lib/errors'
import { ConfirmBox } from './ConfirmBox'
import { DANGER_BUTTON } from './styles'
import { codeOf } from './useConfiguredAgents'

interface Props {
  /** What the button says: « Supprimer l'assistant ». */
  label: string
  /** Of what would be deleted: plain text. */
  name: string
  /** Deletes it on the server; what it throws is told here. */
  onDelete: () => Promise<void>
  /** Asked from elsewhere: the question is there at once. */
  asked?: boolean
  /** What is lost, said before the answer. */
  children: ReactNode
}

/** Deletes an agent or a workflow of mine, once confirmed. */
export function Deletion({ label, name, onDelete, asked = false, children }: Props) {
  const [asking, setAsking] = useState(asked)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const remove = async () => {
    setBusy(true)
    setError(null)
    try {
      await onDelete()
    } catch (err) {
      setError(messageFor(codeOf(err)))
      setBusy(false)
    }
  }

  return (
    <div className="mt-14 border-t border-line pt-5.5">
      <button
        type="button"
        hidden={asking}
        onClick={() => setAsking(true)}
        className={DANGER_BUTTON}
      >
        {label}
      </button>
      {asking && (
        <ConfirmBox
          title={`Supprimer « ${name} » ?`}
          confirmLabel="Supprimer"
          cancelLabel="Garder"
          busy={busy}
          onConfirm={() => void remove()}
          onCancel={() => setAsking(false)}
        >
          {children}
        </ConfirmBox>
      )}
      {error !== null && (
        <p role="alert" className="mt-2 text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
