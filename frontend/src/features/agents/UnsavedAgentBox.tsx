import type { ReactNode } from 'react'
import { ConfirmBox } from './ConfirmBox'

/** Asked before leaving an agent or a workflow not saved: back to the lists, or to another tab. */
export function UnsavedAgentBox({
  onStay,
  onLeave,
  children = 'Ce que vous avez saisi sera perdu.',
}: {
  onStay: () => void
  onLeave: () => void
  /** What leaving loses. */
  children?: ReactNode
}) {
  return (
    <ConfirmBox
      title="Quitter sans enregistrer ?"
      confirmLabel="Quitter"
      cancelLabel="Rester"
      onConfirm={onLeave}
      onCancel={onStay}
    >
      {children}
    </ConfirmBox>
  )
}
