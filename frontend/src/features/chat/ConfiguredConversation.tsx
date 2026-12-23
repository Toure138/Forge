import type { ConfiguredAgentSummary, PartialAccess } from '../../lib/api'
import {
  NO_READABLE_BASE_TITLE,
  agentContactMessage,
  agentConversationTitle,
} from '../../lib/agents'
import { agentPartialAccessMessage, messageFor } from '../../lib/errors'
import { NoSharedAgent, Notice } from './ChatFrame'
import { ConversationLayout } from './ConversationLayout'
import { ModelPicker } from './ModelPicker'
import { useChat } from './useChat'
import { canStartConversation, useUsableModels } from './useUsableModels'

const NO_READABLE_BASE = 'no_readable_agent_knowledge_base'
/** When its owner described nothing. */
const DEFAULT_LEAD =
  "La réponse renvoie aux passages exacts. Si l'information n'est pas dans les documents, l'agent le dit."

interface Props {
  orgId: string
  /** What the list says of it. Its texts are untrusted: React text only. */
  agent: ConfiguredAgentSummary
  /** The original of a cited document may be downloaded (`knowledge_bases:use`). */
  canDownload: boolean
  /** Asks for the agents again: my access may have changed since. */
  onReload: () => void
}

/**
 * A conversation with a configured agent (spec 009). Its bases come from the agent, and only those
 * I can read are searched: the partial access is told by two numbers, never a name (FR-11). When I
 * can read none, nothing can be sent, and the message names whom to ask (Q6).
 */
export function ConfiguredConversation(props: Props) {
  const { agent } = props
  if (agent.readable_knowledge_bases === 0) {
    return <NoReadableBase agent={agent} />
  }
  return <OpenConversation {...props} />
}

function OpenConversation({ orgId, agent, canDownload, onReload }: Props) {
  const target = { kind: 'configured', id: agent.id } as const
  const chat = useChat(orgId, target)
  const usable = useUsableModels(orgId, target)

  if (chat.forbidden) return <NoSharedAgent />

  const started = chat.model !== null
  // Lost since the list was read.
  if (!started && usable.state.status === 'error' && usable.state.code === NO_READABLE_BASE) {
    return <NoReadableBase agent={agent} />
  }

  // Deleted or no longer shared: the server would refuse every other message (FR-18).
  const gone = chat.error === 'agent_not_found'
  const access: PartialAccess = {
    readable: agent.readable_knowledge_bases,
    total: agent.total_knowledge_bases,
  }

  return (
    <ConversationLayout
      orgId={orgId}
      chat={chat}
      title={agentConversationTitle(agent.name)}
      lead={agent.description === '' ? DEFAULT_LEAD : agent.description}
      setup={
        <ModelPicker
          state={usable.state}
          selected={usable.selected}
          onSelect={usable.select}
          mustChoose={usable.mustChoose}
          disabled={chat.isStreaming}
        />
      }
      // Then each answer says it, with the numbers of the server at that instant.
      scope={!started && access.readable < access.total && agentPartialAccessMessage(access)}
      footnote="Vous seul pouvez lire cette conversation."
      describeError={(code) =>
        code === NO_READABLE_BASE
          ? `${NO_READABLE_BASE_TITLE}. ${agentContactMessage(agent)}`
          : messageFor(code, { model: chat.model?.display_name })
      }
      describePartialAccess={agentPartialAccessMessage}
      canSend={!gone && (started || canStartConversation(usable.state, usable.selected))}
      canDownload={canDownload}
      onSend={(text) =>
        chat.send(text, started ? undefined : { modelId: usable.selected ?? undefined })
      }
      onNew={() => {
        chat.reset()
        usable.reload()
        onReload()
      }}
    />
  )
}

function NoReadableBase({ agent }: { agent: ConfiguredAgentSummary }) {
  return (
    <div className="mr-(--source) min-h-0 flex-1 overflow-y-auto">
      <Notice>
        <h2 className="text-[1.75rem] leading-tight font-bold text-balance split:pt-12">
          {NO_READABLE_BASE_TITLE}
        </h2>
        <p className="mt-2.5 max-w-[46ch] break-words text-pretty text-muted">
          {agentContactMessage(agent)}
        </p>
      </Notice>
    </div>
  )
}
