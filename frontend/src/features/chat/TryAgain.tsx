import { PROVIDER_LABELS } from '../../lib/models'
import { BUTTON } from '../agents/styles'
import type { AgentTarget } from './useChat'
import { useUsableModels } from './useUsableModels'

/** What may succeed if it is simply asked again (spec 058, FR-4). */
const MAY_PASS: readonly string[] = [
  'model_unavailable',
  'mission_not_planned',
  'guide_failed',
  'agent_error',
  'network_error',
  'embedding_model_unavailable',
]
/** What another model may do better. */
const OF_THE_MODEL: readonly string[] = ['model_unavailable', 'mission_not_planned', 'guide_failed']
const OTHERS = 3

export interface OtherModels {
  orgId: string
  target: AgentTarget
  /** As for `useUsableModels`: what decides which models are permitted. */
  knowledgeBaseIds?: readonly string[]
  toolServerId?: string
  confidentialFile?: boolean
  /** The one that failed. */
  failed: string | null
  onChoose: (modelId: string) => void
}

interface Props {
  /** Why it failed. */
  code: string
  onAgain: () => void
  /** None: the model cannot change here. */
  others?: OtherModels | null
}

/** Under a failure: the same request again, or with another model. Nothing is sent without a click:
 * another model has another price, and sends the data elsewhere. */
export function TryAgain({ code, onAgain, others = null }: Props) {
  if (!MAY_PASS.includes(code)) return null
  return (
    <div className="mt-3 flex flex-wrap gap-2">
      <button type="button" onClick={onAgain} className={BUTTON}>
        Réessayer
      </button>
      {others !== null && OF_THE_MODEL.includes(code) && <Others {...others} />}
    </div>
  )
}

function Others({ orgId, target, knowledgeBaseIds, toolServerId, confidentialFile, failed, onChoose }: OtherModels) {
  const { state } = useUsableModels(orgId, target, knowledgeBaseIds, toolServerId, confidentialFile)
  if (state.status !== 'ready') return null
  return state.models
    .filter((model) => model.id !== failed)
    .slice(0, OTHERS)
    .map((model) => (
      <button key={model.id} type="button" onClick={() => onChoose(model.id)} className={`${BUTTON} max-w-full`}>
        <span className="truncate">
          Essayer avec {model.display_name} · {PROVIDER_LABELS[model.provider]}
        </span>
      </button>
    ))
}
