import { useContext, useState } from 'react'
import {
  type MissionView,
  type RegularOffer,
  type Rhythm,
  createRegularTask,
  getRegularOffer,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatSpending, modelRefLabel } from '../../lib/models'
import { here } from '../../lib/regularTasks'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import { ConversationChangedContext } from '../chat/chatDraft'
import { refusalOf } from '../chat/refusal'
import { RegularTaskList } from './RegularTaskList'
import { ScheduleFields } from './ScheduleFields'

type State =
  | { status: 'closed' }
  | { status: 'reading' }
  | { status: 'offered'; offer: RegularOffer; rhythm: Rhythm; sending: boolean }
  /** It is one of them. */
  | { status: 'listed' }

/**
 * Under a result: do the same again at regular dates (spec 063, US-2, FR-3). What each time may
 * cost and read is shown first, and the agreement names it. Under what is already regular, the list
 * where it is changed and stopped.
 */
export function RepeatMission({ orgId, mission }: { orgId: string; mission: MissionView }) {
  const [state, setState] = useState<State>({ status: 'closed' })
  const [error, setError] = useState<string | null>(null)
  // The panel « Activité » shows it at once (spec 064).
  const onChanged = useContext(ConversationChangedContext)
  if (!mission.can_be_regular && !mission.is_regular) return null

  const say = (failure: unknown) => setError(refusalOf(failure, 'network_error').code)
  const read = async () => {
    setError(null)
    if (mission.is_regular) {
      setState({ status: 'listed' })
      return
    }
    setState({ status: 'reading' })
    try {
      const offer = await getRegularOffer(orgId, mission.mission_id)
      setState({ status: 'offered', offer, rhythm: offer.rhythm, sending: false })
    } catch (failure) {
      say(failure)
      setState({ status: 'closed' })
    }
  }
  const repeat = async (asked: Extract<State, { status: 'offered' }>) => {
    setError(null)
    setState({ ...asked, sending: true })
    try {
      await createRegularTask(orgId, mission.mission_id, asked.offer.terms, here(asked.rhythm))
      setState({ status: 'listed' })
      onChanged()
    } catch (failure) {
      say(failure)
      // Another offer is to be read, or nothing can be done here.
      setState({ status: 'closed' })
    }
  }

  return (
    <div className={`space-y-3 ${state.status === 'offered' || state.status === 'listed' ? 'w-full' : ''}`}>
      {error !== null && (
        <p role="alert" className="text-pretty text-danger">
          {messageFor(error)}
        </p>
      )}
      {(state.status === 'closed' || state.status === 'reading') && (
        <button
          type="button"
          aria-disabled={state.status === 'reading'}
          onClick={() => state.status === 'closed' && void read()}
          className={BUTTON}
        >
          {mission.is_regular ? 'Voir la tâche régulière' : 'Refaire régulièrement'}
        </button>
      )}
      {state.status === 'offered' && (
        <form
          aria-label="Refaire régulièrement"
          className="space-y-4 rounded-lg border border-edge p-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (!state.sending) void repeat(state)
          }}
        >
          <ScheduleFields
            rhythm={state.rhythm}
            disabled={state.sending}
            onChange={(rhythm) => setState({ ...state, rhythm })}
          />
          <p className="wrap-anywhere">
            <span className="font-semibold">
              {formatSpending(state.offer.max_cost_usd)} au plus chaque fois
            </span>
            <span className="block text-sm text-muted">
              {[...state.offer.knowledge_bases, ...state.offer.models.map(modelRefLabel)].join(', ')}
            </span>
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="submit" aria-disabled={state.sending} className={DARK_BUTTON}>
              Répéter
            </button>
            <button
              type="button"
              aria-disabled={state.sending}
              onClick={() => !state.sending && setState({ status: 'closed' })}
              className={BUTTON}
            >
              Annuler
            </button>
          </div>
        </form>
      )}
      {state.status === 'listed' && <RegularTaskList orgId={orgId} />}
    </div>
  )
}
