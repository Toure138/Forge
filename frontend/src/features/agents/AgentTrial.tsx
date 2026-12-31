import { useState } from 'react'
import { type ConfiguredAgentDraft, deleteTrial } from '../../lib/api'
import {
  NO_READABLE_BASE_TITLE,
  agentContactMessage,
  agentConversationTitle,
} from '../../lib/agents'
import { agentPartialAccessMessage, messageFor } from '../../lib/errors'
import { ChatFrame } from '../chat/ChatFrame'
import { ConversationLayout } from '../chat/ConversationLayout'
import { ModelPicker } from '../chat/ModelPicker'
import { CanManageSpendingContext } from '../chat/refusal'
import { useArrival } from '../chat/useArrival'
import { useChat } from '../chat/useChat'
import { canStartConversation, useUsableModels } from '../chat/useUsableModels'
import { Icon } from '../layout/Icon'
import { ROUND_BUTTON } from './styles'
import { codeOf } from './useConfiguredAgents'

interface Props {
  orgId: string
  agentId: string
  /** As it is saved. */
  draft: ConfiguredAgentDraft
  permissions: readonly string[]
  onBack: () => void
}

const RESTART = { text: 'Recommencer', name: "Recommencer l'essai" }

/**
 * A conversation with my draft (spec 015, FR-11): a single one, outside the history, that takes no
 * file. The server deletes it at the next save, or when it is started again.
 */
export function AgentTrial({ orgId, agentId, draft, permissions, onBack }: Props) {
  const target = { kind: 'trial', id: agentId } as const
  const chat = useChat(orgId, target)
  const usable = useUsableModels(orgId, target)
  const [failure, setFailure] = useState<string | null>(null)
  const title = useArrival<HTMLHeadingElement>()
  const started = chat.model !== null

  const restart = () => {
    chat.reset()
    usable.reload()
    setFailure(null)
    deleteTrial(orgId, agentId).catch((error: unknown) => setFailure(messageFor(codeOf(error))))
  }

  return (
    <CanManageSpendingContext value={permissions.includes('spending:manage')}>
      <ChatFrame
        actionRoom="pr-44 split:pr-46"
        title={
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Retour à l'assistant"
              onClick={onBack}
              className={ROUND_BUTTON}
            >
              <Icon name="back" />
            </button>
            <h1 ref={title} tabIndex={-1} className="truncate outline-none">
              Essai
            </h1>
          </div>
        }
      >
        <ConversationLayout
          orgId={orgId}
          chat={chat}
          title={agentConversationTitle(draft.name)}
          lead={draft.description === '' ? undefined : draft.description}
          suggestions={draft.suggested_questions}
          modelChoice={
            <ModelPicker
              state={usable.state}
              selected={usable.selected}
              onSelect={usable.select}
              mustChoose={usable.mustChoose}
              disabled={chat.isStreaming}
            />
          }
          scope={
            failure !== null && (
              <p role="alert" className="text-danger">
                {failure}
              </p>
            )
          }
          footnote="Essai du brouillon : visible par vous seul, non conservé."
          describeError={(code) =>
            code === 'no_readable_agent_knowledge_base'
              ? `${NO_READABLE_BASE_TITLE}. ${agentContactMessage({ is_owner: true, owner_name: null })}`
              : null
          }
          describePartialAccess={agentPartialAccessMessage}
          canSend={started || canStartConversation(usable.state, usable.selected)}
          canDownload={permissions.includes('knowledge_bases:use')}
          offersTable
          onSend={(text, { asTable }) =>
            chat.send(text, {
              modelId: started ? undefined : (usable.selected ?? undefined),
              asTable,
            })
          }
          newButton={RESTART}
          onNew={restart}
        />
      </ChatFrame>
    </CanManageSpendingContext>
  )
}
