import { useState } from 'react'
import {
  NO_READABLE_BASE_TITLE,
  agentContactMessage,
  agentConversationTitle,
  agentOwnerLine,
} from '../../lib/agents'
import { agentPartialAccessMessage } from '../../lib/errors'
import { SuggestedQuestions } from '../chat/SuggestedQuestions'
import { SidePane } from './SidePane'
import { FIELD } from './styles'

const SITUATIONS = [
  ['full', 'Accès à toutes les bases'],
  ['partial', 'Accès partiel'],
  ['none', 'Aucun accès'],
] as const

type Situation = (typeof SITUATIONS)[number][0]

interface Props {
  name: string
  description: string
  questions: readonly string[]
  ownerName: string
  /** How many bases are plugged. */
  bases: number
  /** The model that a conversation would start with, when it is known. */
  modelName: string | null
  open: boolean
  onClose: () => void
}

/**
 * What the others will see of the agent, with the very words of the chat, for each situation. Only
 * the form is read: no model is called and nothing is asked to the server. The texts typed are
 * plain text; the instructions are never shown to anyone else, so not here either.
 */
export function AgentPreview(props: Props) {
  const { name, description, questions, ownerName, modelName } = props
  const [situation, setSituation] = useState<Situation>('full')
  const owned = { is_owner: false, owner_name: ownerName }
  const total = Math.max(props.bases, 1)
  // The only base of an agent is read, or not: there is nothing partial.
  const none = situation === 'none' || (situation === 'partial' && total === 1)

  return (
    <SidePane
      label="Aperçu"
      open={props.open}
      onClose={props.onClose}
      header={
        <>
          <div>
            <h2 className="font-semibold">Aperçu</h2>
            <p className="text-sm text-muted">Ce que verront les autres</p>
          </div>
          <select
            aria-label="Situation de la personne"
            value={situation}
            onChange={(e) => {
              const chosen = SITUATIONS.find(([id]) => id === e.target.value)
              if (chosen !== undefined) setSituation(chosen[0])
            }}
            className={`${FIELD} max-w-60`}
          >
            {SITUATIONS.map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </>
      }
    >
      <div className="mx-auto flex max-w-130 flex-col rounded-lg bg-page shadow-md split:min-h-120">
        <div className="border-b border-line px-5.5 py-4">
          <p className="truncate text-lg font-bold">{name}</p>
          <p className="truncate text-sm text-muted">{agentOwnerLine(owned)}</p>
        </div>
        <div className="flex-1 px-5.5 py-6">
          {situation === 'partial' && !none && (
            <p className="mb-8 text-sm text-pretty text-muted">
              {agentPartialAccessMessage({ readable: total - 1, total })}
            </p>
          )}
          <p className="text-2xl leading-tight font-bold text-balance wrap-anywhere">
            {none ? NO_READABLE_BASE_TITLE : agentConversationTitle(name)}
          </p>
          <p className="mt-2 text-pretty wrap-anywhere whitespace-pre-line text-muted">
            {none ? agentContactMessage(owned) : description}
          </p>
        </div>
        {!none && (
          <div className="mx-5.5 mb-5.5">
            <div className="rounded-lg border border-edge bg-field px-3.5 py-3">
              <p className="text-muted">Votre message…</p>
              {modelName !== null && <p className="mt-6 text-sm">Modèle : {modelName}</p>}
            </div>
            {questions.length > 0 && <SuggestedQuestions questions={questions} />}
          </div>
        )}
      </div>
    </SidePane>
  )
}
