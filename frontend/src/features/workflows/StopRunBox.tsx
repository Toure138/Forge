import { ConfirmBox } from '../agents/ConfirmBox'

/** Asked before leaving a run at work (spec 018, FR-15): it goes on only with its page. */
export function StopRunBox({ onStay, onLeave }: { onStay: () => void; onLeave: () => void }) {
  return (
    <ConfirmBox
      title="Quitter et arrêter l'exécution ?"
      confirmLabel="Arrêter et quitter"
      cancelLabel="Rester"
      onConfirm={onLeave}
      onCancel={onStay}
    >
      L'exécution sera arrêtée : aucun résultat ne sera rédigé, et ce qui n'a pas été dépensé vous
      sera rendu.
    </ConfirmBox>
  )
}
