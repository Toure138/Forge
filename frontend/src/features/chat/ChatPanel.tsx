import { type ReactNode, useContext, useEffect, useRef, useState } from 'react'
import { agentOwnerLine, builtinAgentLabel, configuredAgentLabel } from '../../lib/agents'
import {
  ANALYST_AGENT,
  MISSION_AGENT,
  type AgentInfo,
  type ConfiguredAgentSummary,
  type Permission,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { FacedSelect } from '../layout/FacedSelect'
import { BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { AnalystConversation } from './AnalystConversation'
import { AttachFile, Attachments } from './Attachments'
import { AUTOMATIC_AGENT, AutomaticConversation } from './AutomaticConversation'
import { BasesChoice, ModelChoice } from './BasesAndModel'
import { ChatFrame, NoSharedAgent, Notice } from './ChatFrame'
import { type AgentChoice, type Arrival, ChatDraftContext, createDraftMemory } from './chatDraft'
import { ConfiguredConversation } from './ConfiguredConversation'
import { ConversationLayout } from './ConversationLayout'
import { HistoryConversation } from './HistoryConversation'
import { MissionConversation } from './MissionConversation'
import type { Opening } from './opening'
import { ToolServerPicker } from './ToolServerPicker'
import { useToolServerChoices } from './useToolServerChoices'
import { ModelPicker } from './ModelPicker'
import { CanManageSpendingContext } from './refusal'
import { useAgents } from './useAgents'
import { useAttachments } from './useAttachments'
import { useBasesAndModel } from './useBasesAndModel'
import { RAG_AGENT, useChat } from './useChat'
import { canStartConversation, useUsableModels } from './useUsableModels'

interface Props {
  orgId: string
  permissions: readonly Permission[]
  /** The agent to open with (« Discuter »), if it is in the list; by default, the usual one. */
  initialAgent?: string | null
  initialConversationId?: string | null
  onNewConversation?: () => void
}

/**
 * Chat with the agents of the active organization, in two groups (spec 009): those configured and
 * shared (`configured_agents:use`, Guests included), and those of Forge (`agents:use`). A group
 * without its permission is neither shown nor asked for; without any, or when the server refuses
 * with 403, a clear message instead of an error (FR-45). The agents that read my bases (`rag` and
 * the Analyst, and « Mission ») are offered only with `knowledge_bases:use` (T086, a permission, never a role); the
 * server stays the only protection.
 */
export function ChatPanel(props: Props) {
  const { permissions } = props
  if (props.initialConversationId) return <HistoryConversation key={props.initialConversationId}
    orgId={props.orgId} conversationId={props.initialConversationId}
    canDownload={permissions.includes('knowledge_bases:use')}
    canAttach={permissions.includes('attachments:add')}
    onNew={props.onNewConversation ?? (() => {})} />
  if (!permissions.includes('agents:use') && !permissions.includes('configured_agents:use')) {
    return (
      <ChatFrame title="Chat">
        <NoSharedAgent />
      </ChatFrame>
    )
  }
  return (
    <CanManageSpendingContext value={permissions.includes('spending:manage')}>
      <AgentChat {...props} />
    </CanManageSpendingContext>
  )
}

/** An agent of the list; `key` is its value in the select: an id, never the name of a shared one. */
type Choice =
  | { kind: 'configured'; key: string; agent: ConfiguredAgentSummary }
  | { kind: 'builtin'; key: string; agent: AgentInfo }

const TITLE = 'Que voulez-vous savoir ?'

/** The agents of Forge that answer from my bases: chosen for each conversation, then cited. */
const READS_BASES: readonly string[] = [RAG_AGENT, ANALYST_AGENT, MISSION_AGENT]

/** Not an agent of the server: Forge chooses one for the request (spec 038). */
const AUTOMATIC: AgentInfo = { name: AUTOMATIC_AGENT, description: '' }

function AgentChat({ orgId, permissions, initialAgent = null }: Props) {
  const canUseBuiltin = permissions.includes('agents:use')
  const canUseConfigured = permissions.includes('configured_agents:use')
  const canUseBases = permissions.includes('knowledge_bases:use')
  const canAttach = permissions.includes('attachments:add')
  const { state, reload } = useAgents(orgId, {
    configured: canUseConfigured,
    builtin: canUseBuiltin,
  })
  const [selected, setSelected] = useState(initialAgent)
  const selectRef = useRef<HTMLSelectElement>(null)

  // Without its permission, an agent is neither offered nor opened, even if it was chosen.
  const ready = state.status === 'ready' ? state : null
  const builtin = (canUseBuiltin && ready?.builtin) || null
  const shared: Choice[] = ((canUseConfigured && ready?.configured) || []).map((agent) => ({
    kind: 'configured',
    key: agent.id,
    agent,
  }))
  const offered = (builtin ?? []).filter(
    (agent) => canUseBases || !READS_BASES.includes(agent.name),
  )
  // It always has at least « Assistant » to choose.
  const own: Choice[] = (
    offered.some((agent) => agent.name === 'assistant') ? [AUTOMATIC, ...offered] : offered
  ).map((agent) => ({ kind: 'builtin', key: agent.name, agent }))
  const choices = [...shared, ...own]
  const hasDocuments = own.some((c) => c.key === RAG_AGENT)
  // `assistant` is the default of spec 000.
  const current =
    choices.find((c) => c.key === selected) ??
    own.find((c) => c.key === 'assistant') ??
    choices.at(0)
  const currentKey = current?.key

  // Changing agent keeps what is typed, however it is done (spec 016, FR-9).
  const [memory] = useState(createDraftMemory)
  const change = (key: string, arrival: Arrival | null) => {
    memory.arriveAt(arrival)
    setSelected(key)
  }
  const draft = {
    memory,
    agents: choices.map(choiceOf),
    current: currentKey ?? '',
    choose: change,
  }

  // The agent shown left the list: its conversation is gone, with the button that had the focus.
  const shownKey = useRef(currentKey)
  useEffect(() => {
    const replaced = shownKey.current !== undefined && shownKey.current !== currentKey
    shownKey.current = currentKey
    if (replaced && document.activeElement === document.body) selectRef.current?.focus()
  }, [currentKey])

  if (state.status === 'loading') {
    return (
      <ChatFrame title="Chat">
        <Notice>
          <p className="text-muted">Chargement des agents…</p>
        </Notice>
      </ChatFrame>
    )
  }
  if (state.status === 'error') {
    return (
      <ChatFrame title="Chat">
        <Notice>
          <p role="alert" className="text-danger">
            {messageFor(state.code)}
          </p>
        </Notice>
      </ChatFrame>
    )
  }
  if (current === undefined) {
    return (
      <ChatFrame title="Chat">
        {builtin === null ? (
          <NoSharedAgent />
        ) : (
          <Notice>
            <p className="text-muted">Aucun agent disponible.</p>
          </Notice>
        )}
      </ChatFrame>
    )
  }

  return (
    <ChatFrame
      title={
        <FacedSelect
          ref={selectRef}
          aria-label="Agent"
          value={current.key}
          onChange={(e) => change(e.target.value, null)}
          className="-ml-2 w-fit max-w-[calc(100%+0.5rem)] hover:bg-control"
          face={<AgentFace choice={current} />}
        >
          <Group label="Agents partagés" choices={shared} />
          <Group label="Agents intégrés" choices={own} />
        </FacedSelect>
      }
    >
      <ChatDraftContext value={draft}>
      {/* Another agent: another conversation (the thread id is per agent on the server). */}
      {current.kind === 'configured' ? (
        <ConfiguredConversation
          key={current.key}
          orgId={orgId}
          agent={current.agent}
          canDownload={canUseBases}
          canAttach={canAttach}
          onReload={reload}
        />
      ) : current.key === AUTOMATIC_AGENT ? (
        <AutomaticConversation
          key={current.key}
          orgId={orgId}
          agents={offered.map((agent) => agent.name)}
          conversation={(agent, opening) => (
            <BuiltinConversation {...{ orgId, agent, canAttach, opening }} hasDocuments={false} />
          )}
        />
      ) : (
        <BuiltinConversation
          key={current.key}
          agent={current.key}
          {...{ orgId, canAttach, hasDocuments }}
        />
      )}
      </ChatDraftContext>
    </ChatFrame>
  )
}

/** `opening`: what « Automatique » chose, and the request to send. */
function BuiltinConversation({ orgId, agent, canAttach, hasDocuments, opening }: {
  orgId: string
  agent: string
  canAttach: boolean
  hasDocuments: boolean
  opening?: Opening
}) {
  switch (agent) {
    case ANALYST_AGENT:
      return <AnalystConversation orgId={orgId} opening={opening} />
    case MISSION_AGENT:
      return <MissionConversation orgId={orgId} opening={opening} />
    case RAG_AGENT:
      return <RagConversation {...{ orgId, agent, canAttach, opening }} />
    default:
      return (
        <Conversation
          {...{ orgId, agent, opening }}
          toDocuments={agent === 'assistant' && hasDocuments ? { canAttach } : null}
        />
      )
  }
}

function Group({ label, choices }: { label: string; choices: readonly Choice[] }): ReactNode {
  if (choices.length === 0) return null
  return (
    <optgroup label={label}>
      {choices.map((c) => (
        <option key={c.key} value={c.key} title={c.agent.description}>
          {c.kind === 'configured' ? configuredAgentLabel(c.agent) : builtinAgentLabel(c.key)}
        </option>
      ))}
    </optgroup>
  )
}

function AgentFace({ choice }: { choice: Choice }) {
  const owner = choice.kind === 'configured' ? agentOwnerLine(choice.agent) : null
  return (
    <div className="flex min-h-11 items-center gap-1 px-2 text-lg split:gap-2 split:text-xl">
      <div className="min-w-0">
        <p className="truncate">
          {choice.kind === 'configured' ? choice.agent.name : builtinAgentLabel(choice.key)}
        </p>
        {owner !== null && (
          <p className="truncate text-sm leading-snug font-normal text-muted">{owner}</p>
        )}
      </div>
      <Icon name="down" />
    </div>
  )
}

/** An agent, as « @ » names it. */
function choiceOf(choice: Choice): AgentChoice {
  return choice.kind === 'configured'
    ? { key: choice.key, name: choice.agent.name, note: agentOwnerLine(choice.agent) }
    : { key: choice.key, name: builtinAgentLabel(choice.key), note: null }
}

/** `toDocuments`: « Documents » is in the list, and takes over once a base or a file is wanted. */
function Conversation({
  orgId,
  agent,
  toDocuments,
  opening,
}: {
  orgId: string
  agent: string
  toDocuments: { canAttach: boolean } | null
  opening?: Opening
}) {
  const chat = useChat(orgId, { kind: 'builtin', name: agent })
  const tools = useToolServerChoices(orgId, agent === 'assistant')
  const usable = useUsableModels(orgId, { kind: 'builtin', name: agent }, undefined, tools.selected?.id)

  if (chat.forbidden) return <NoSharedAgent />

  // Started once the server gave the conversation its model; a refused first message does not
  // start it, so another model may still be chosen.
  const started = chat.model !== null
  const canSend =
    started || opening !== undefined || canStartConversation(usable.state, usable.selected)

  const onNew = () => {
    if (opening !== undefined) {
      opening.onNew()
      return
    }
    chat.reset()
    tools.reset()
    usable.reload()
  }

  return (
    <ConversationLayout
      orgId={orgId}
      chat={chat}
      title={TITLE}
      first={opening?.request}
      add={
        opening === undefined && (toDocuments !== null || tools.servers.length > 0) && (
          <>
            {toDocuments !== null && <ToDocuments canAttach={toDocuments.canAttach} />}
            <ToolServerPicker
              servers={tools.servers}
              selected={tools.selected}
              onSelect={tools.select}
              disabled={chat.isStreaming}
            />
          </>
        )
      }
      chosen={
        tools.selected === null
          ? []
          : [
              `Serveur externe : ${tools.selected.name} (${tools.selected.host})`,
              'Vos messages peuvent lui être envoyés.',
            ]
      }
      modelChoice={
        opening === undefined && (
          <ModelPicker
            state={usable.state}
            selected={usable.selected}
            onSelect={usable.select}
            disabled={chat.isStreaming}
          />
        )
      }
      scope={opening !== undefined ? opening.line : started && tools.selected && <p className="break-all">Serveur externe : {tools.selected.name} ({tools.selected.host})</p>}
      canSend={canSend}
      canDownload={false}
      onSend={(text) => chat.send(text, started ? undefined : opening?.start ?? { modelId: usable.selected ?? undefined, toolServerId: tools.selected?.id })}
      onNew={onNew}
    />
  )
}

/** From the assistant, which reads neither a base nor a file (spec 016, FR-7). */
function ToDocuments({ canAttach }: { canAttach: boolean }) {
  const draft = useContext(ChatDraftContext)
  if (draft === null) return null
  return (
    <div className="flex flex-wrap gap-2">
      <button type="button" onClick={() => draft.choose(RAG_AGENT, 'add')} className={BUTTON}>
        Mes bases
      </button>
      {canAttach && (
        <AttachFile
          onChoose={(files) => {
            draft.memory.giveFiles(files)
            draft.choose(RAG_AGENT, 'add')
          }}
        />
      )}
    </div>
  )
}

/**
 * A conversation with the RAG agent (spec 004, FR-46, FR-70): its bases are chosen among mine
 * before the first message, then the model among those usable for these bases; both stay fixed
 * for the whole conversation. « Nouveau » asks for both again. A file may start it too (spec 017,
 * FR-3), with or without a base.
 */
function RagConversation({
  orgId,
  agent,
  canAttach,
  opening,
}: {
  orgId: string
  agent: string
  canAttach: boolean
  opening?: Opening
}) {
  const chat = useChat(orgId, { kind: 'builtin', name: agent })
  const files = useAttachments(orgId, chat.conversationId, chat.begin)
  const choice = useBasesAndModel(orgId, agent, files.confidential)
  const memory = useContext(ChatDraftContext)?.memory
  const { choose } = files

  // Those chosen from the assistant: they wait for their level here.
  useEffect(() => {
    const given = memory?.takeFiles() ?? []
    if (given.length > 0) choose(given)
  }, [memory, choose])

  if (chat.forbidden) return <NoSharedAgent />

  const started = chat.model !== null
  const mayAttach = canAttach && (opening === undefined || started)

  const onNew = () => {
    if (opening !== undefined) {
      opening.onNew()
      return
    }
    chat.reset()
    files.reset()
    choice.reset()
  }

  return (
    <ConversationLayout
      orgId={orgId}
      chat={chat}
      title="Que cherchez-vous dans vos documents ?"
      {...(opening === undefined
        ? {
            add: <BasesChoice choice={choice} disabled={chat.isStreaming || files.isSending} />,
            needsChoice: true,
            chosen: choice.summary,
            modelChoice: (
              <ModelChoice choice={choice} disabled={chat.isStreaming || files.isSending} />
            ),
            scope: started && (
              <p className="break-all">
                {choice.names.length === 0
                  ? 'Aucune base : seuls vos fichiers joints sont lus.'
                  : `Bases : ${choice.names.join(', ')}`}
              </p>
            ),
          }
        : { first: opening.request, scope: opening.line })}
      // Its first message leaves alone; the files come then.
      attach={mayAttach && <AttachFile onChoose={files.choose} />}
      canSend={!files.hasWaiting && (started || opening !== undefined || choice.canStart)}
      attachments={
        <Attachments
          files={files}
          canAdd={mayAttach}
          hasStarted={started}
          start={
            opening === undefined && choice.canStartWithFile
              ? {
                  kind: 'rag',
                  knowledgeBaseIds: choice.chosen,
                  modelId: choice.usable.selected ?? undefined,
                }
              : null
          }
          isBusy={!started && chat.isStreaming}
          onNew={onNew}
        />
      }
      onDropFiles={mayAttach ? files.choose : undefined}
      canDownload // this agent is offered only with `knowledge_bases:use`
      offersTable
      onSend={(text, { asTable }) => chat.send(text, { ...(started ? {} : (opening?.start ?? choice.start)), asTable })}
      onNew={onNew}
    />
  )
}
