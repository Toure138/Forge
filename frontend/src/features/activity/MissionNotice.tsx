import { useEffect } from 'react'
import type { Activity } from '../../lib/api'
import { BUTTON } from '../agents/styles'

interface Props {
  activity: Pick<Activity, 'running' | 'unseen'>
  /** The conversation on the screen, if it was opened again. */
  openedId: string | null
  onOpen: (conversationId: string) => void
  onSeen: (missionId: string) => void
  /** The panel already says it (spec 064): only what is on the screen becomes known. */
  isSaid?: boolean
}

/**
 * Above every screen (spec 059, FR-5): my Mission waits for my agreement, or ended without me. What
 * is on the screen is not told: opening its conversation is knowing. A request is what the person
 * wrote: React text only.
 */
export function MissionNotice({ activity: { running, unseen }, openedId, onOpen, onSeen, isSaid = false }: Props) {
  const shown = unseen.find((one) => one.conversation_id === openedId)?.mission_id
  useEffect(() => {
    if (shown !== undefined) onSeen(shown)
  }, [shown, onSeen])

  const asks = running !== null && running.asks && running.conversation_id !== openedId
  const told = [
    ...(asks ? [{ ...running, says: 'Votre mission attend votre accord', isOver: false }] : []),
    ...unseen
      .filter((one) => one.mission_id !== shown)
      .map((one) => ({
        ...one,
        says: one.completed ? 'Votre mission est terminée' : "Votre mission s'est arrêtée",
        isOver: true,
      })),
  ]
  return (
    // Always here: what appears in it is announced.
    <div role="status" className="shrink-0">
      {(isSaid ? [] : told).map(({ mission_id, conversation_id, request, says, isOver }) => (
        <div
          key={mission_id}
          className="flex items-center justify-between gap-x-4 border-b border-line px-4 py-2 split:px-7"
        >
          <p className="min-w-0">
            <span className="block font-medium">{says}</span>{' '}
            <span className="block truncate text-sm text-muted">{request}</span>
          </p>
          <span className="flex shrink-0 gap-2">
            <button type="button" onClick={() => onOpen(conversation_id)} className={BUTTON}>
              Voir
            </button>
            {isOver && (
              <button type="button" onClick={() => onSeen(mission_id)} className={BUTTON}>
                Fermer
              </button>
            )}
          </span>
        </div>
      ))}
    </div>
  )
}
