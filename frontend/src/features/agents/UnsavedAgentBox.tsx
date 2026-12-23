import { ConfirmBox } from './ConfirmBox'

/** Asked before leaving an agent that is not saved: back to the lists, or to another tab. */
export function UnsavedAgentBox({ onStay, onLeave }: { onStay: () => void; onLeave: () => void }) {
  return (
    <ConfirmBox
      title="Quitter sans enregistrer ?"
      confirmLabel="Quitter"
      cancelLabel="Rester"
      onConfirm={onLeave}
      onCancel={onStay}
    >
      Ce que vous avez saisi pour cet agent sera perdu.
    </ConfirmBox>
  )
}
