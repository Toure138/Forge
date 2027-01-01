import type { ConfiguredAgentSummary, PartialAccess } from '../../lib/api'
import {
  NO_READABLE_BASE_TITLE,
  agentContactMessage,
  agentConversationTitle,
  worksOnFiles,
} from '../../lib/agents'
import { agentPartialAccessMessage } from '../../lib/errors'
import { AttachFile, Attachments } from './Attachments'
import { NoSharedAgent, Notice } from './ChatFrame'
import { ConversationLayout } from './ConversationLayout'
import { ModelPicker } from './ModelPicker'
import { useAttachments } from './useAttachments'
import { useChat } from './useChat'
import { canStartConversation, useUsableModels } from './useUsableModels'
import { usePickers } from './usePickers'

const NO_READABLE_BASE = 'no_readable_agent_knowledge_base'

interface Props {
  orgId: string
  /** What the list says of it. Its texts are untrusted: React text only. */
  agent: ConfiguredAgentSummary
  /** The original of a cited document may be downloaded (`knowledge_bases:use`). */
  canDownload: boolean
  /** A file may be attached (`attachments:add`, spec 017). */
  canAttach: boolean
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
  if (agent.readable_knowledge_bases === 0 && !worksOnFiles(agent)) {
    return <NoReadableBase agent={agent} />
  }
  return <OpenConversation {...props} />
}

function OpenConversation({ orgId, agent, canDownload, canAttach, onReload }: Props) {
  const target = { kind: 'configured', id: agent.id } as const
  const chat = useChat(orgId, target)
  const files = useAttachments(orgId, chat.conversationId, chat.begin)
  const usable = useUsableModels(orgId, target, undefined, undefined, files.confidential)
  const pickers = usePickers(files, canAttach)

  if (chat.forbidden) return <NoSharedAgent />

  const started = chat.model !== null
  // Lost since the list was read.
  if (!started && usable.state.status === 'error' && usable.state.code === NO_READABLE_BASE) {
    return <NoReadableBase agent={agent} />
  }

  // Deleted or no longer shared: the server would refuse every other message (FR-18).
  const gone = chat.error?.code === 'agent_not_found'
  const access: PartialAccess = {
    readable: agent.readable_knowledge_bases,
    total: agent.total_knowledge_bases,
  }

  // Without any base, nothing can be asked before a file is given (spec 049, FR-9).
  const needsFile =
    worksOnFiles(agent) &&
    files.chosen.length === 0 &&
    (files.list === null ? !started : files.list.attachments.length === 0)
  const hasModel = canStartConversation(usable.state, usable.selected)
  const onNew = () => {
    chat.reset()
    files.reset()
    usable.reload()
    onReload()
  }

  return (
    <ConversationLayout
      orgId={orgId}
      chat={chat}
      title={agentConversationTitle(agent.name)}
      lead={agent.description === '' ? undefined : agent.description}
      modelChoice={
        <ModelPicker
          state={usable.state}
          selected={usable.selected}
          onSelect={usable.select}
          mustChoose={usable.mustChoose}
          disabled={chat.isStreaming || files.isSending}
        />
      }
      // Then each answer says it, with the numbers of the server at that instant.
      scope={!started && access.readable < access.total && agentPartialAccessMessage(access)}
      suggestions={agent.suggested_questions}
      footnote="Vous seul pouvez lire cette conversation."
      describeError={(code) =>
        code === NO_READABLE_BASE
          ? `${NO_READABLE_BASE_TITLE}. ${agentContactMessage(agent)}`
          : null
      }
      describePartialAccess={agentPartialAccessMessage}
      canSend={!gone && !files.hasWaiting && !needsFile && (started || hasModel)}
      placeholder={needsFile ? 'Joignez votre fichier…' : undefined}
      attachments={
        <>
        {needsFile && canAttach && !gone && (
          <div className="mb-3 flex justify-center">
            <AttachFile onChoose={files.choose} isFirst />
          </div>
        )}
        <Attachments
          files={files}
          canAdd={canAttach && !gone}
          hasStarted={started}
          start={
            hasModel
              ? { kind: 'configured', agentId: agent.id, modelId: usable.selected ?? undefined }
              : null
          }
          isBusy={!started && chat.isStreaming}
          isAnswering={chat.isStreaming}
          onNew={onNew}
        />
        </>
      }
      attach={canAttach && !gone && !needsFile && <AttachFile onChoose={files.choose} />}
      onDropFiles={canAttach && !gone ? files.choose : undefined}
      canDownload={canDownload}
      otherModels={
        // A file stays in its conversation, whose model is fixed.
        !files.hasWaiting && (files.list?.attachments.length ?? 0) === 0
          ? {
              target,
              onChoose: (modelId, question) => {
                chat.reset()
                usable.select(modelId)
                return chat.send(question, { modelId })
              },
            }
          : null
      }
      offersTable
      pickers={gone ? undefined : pickers}
      onSend={(text, { asTable }) =>
        chat.send(text, { modelId: started ? undefined : (usable.selected ?? undefined), asTable })
      }
      onNew={onNew}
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
