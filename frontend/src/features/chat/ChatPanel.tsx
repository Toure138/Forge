import { type ReactNode, useEffect, useRef, useState } from 'react'
import { agentOwnerLine, builtinAgentLabel, configuredAgentLabel } from '../../lib/agents'
import type { AgentInfo, ConfiguredAgentSummary, Permission } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { FacedSelect } from '../layout/FacedSelect'
import { Icon } from '../layout/Icon'
import { ChatFrame, NoSharedAgent, Notice } from './ChatFrame'
import { ConfiguredConversation } from './ConfiguredConversation'
import { ConversationLayout } from './ConversationLayout'
import { KnowledgeBasePicker } from './KnowledgeBasePicker'
import { ModelPicker } from './ModelPicker'
import { useAgents } from './useAgents'
import { RAG_AGENT, useChat } from './useChat'
import { canStartConversation, useUsableModels } from './useUsableModels'

interface Props {
  orgId: string
  permissions: readonly Permission[]
  /** The agent to open with (« Discuter »), if it is in the list; by default, the usual one. */
  initialAgent?: string | null
}

/**
 * Chat with the agents of the active organization, in two groups (spec 009): those configured and
 * shared (`configured_agents:use`, Guests included), and those of Forge (`agents:use`). A group
 * without its permission is neither shown nor asked for; without any, or when the server refuses
 * with 403, a clear message instead of an error (FR-45). The RAG agent is offered only with
 * `knowledge_bases:use` (T086, a permission, never a role); the server stays the only protection.
 */
export function ChatPanel(props: Props) {
  const { permissions } = props
  if (!permissions.includes('agents:use') && !permissions.includes('configured_agents:use')) {
    return (
      <ChatFrame title="Chat">
        <NoSharedAgent />
      </ChatFrame>
    )
  }
  return <AgentChat {...props} />
}

/** An agent of the list; `key` is its value in the select: an id, never the name of a shared one. */
type Choice =
  | { kind: 'configured'; key: string; agent: ConfiguredAgentSummary }
  | { kind: 'builtin'; key: string; agent: AgentInfo }

function AgentChat({ orgId, permissions, initialAgent = null }: Props) {
  const canUseBuiltin = permissions.includes('agents:use')
  const canUseConfigured = permissions.includes('configured_agents:use')
  const canUseBases = permissions.includes('knowledge_bases:use')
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
  const own: Choice[] = (builtin ?? [])
    .filter((agent) => canUseBases || agent.name !== RAG_AGENT)
    .map((agent) => ({ kind: 'builtin', key: agent.name, agent }))
  const choices = [...shared, ...own]
  // `assistant` is the default of spec 000.
  const current =
    choices.find((c) => c.key === selected) ??
    own.find((c) => c.key === 'assistant') ??
    choices.at(0)
  const currentKey = current?.key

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
      sources={sourcesHint(current)}
      title={
        <FacedSelect
          ref={selectRef}
          aria-label="Agent"
          value={current.key}
          onChange={(e) => setSelected(e.target.value)}
          className="-ml-2 w-fit max-w-[calc(100%+0.5rem)] hover:bg-control"
          face={<AgentFace choice={current} />}
        >
          <Group label="Agents partagés" choices={shared} />
          <Group label="Agents intégrés" choices={own} />
        </FacedSelect>
      }
    >
      {/* Another agent: another conversation (the thread id is per agent on the server). */}
      {current.kind === 'configured' ? (
        <ConfiguredConversation
          key={current.key}
          orgId={orgId}
          agent={current.agent}
          canDownload={canUseBases}
          onReload={reload}
        />
      ) : current.key === RAG_AGENT ? (
        <RagConversation key={current.key} orgId={orgId} agent={current.key} />
      ) : (
        <Conversation key={current.key} orgId={orgId} agent={current.key} />
      )}
    </ChatFrame>
  )
}

/** What the place of the cited passage says before a citation is opened; none without citations. */
function sourcesHint(choice: Choice): string | undefined {
  if (choice.kind === 'configured' && choice.agent.readable_knowledge_bases === 0) {
    return 'Aucun document à afficher.'
  }
  return choice.kind === 'configured' || choice.key === RAG_AGENT
    ? "Le passage cité s'affichera ici."
    : undefined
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
    <div className="flex min-h-11 items-center gap-2 px-2">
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

function Conversation({ orgId, agent }: { orgId: string; agent: string }) {
  const chat = useChat(orgId, { kind: 'builtin', name: agent })
  const usable = useUsableModels(orgId, { kind: 'builtin', name: agent })

  if (chat.forbidden) return <NoSharedAgent />

  // Started once the server gave the conversation its model; a refused first message does not
  // start it, so another model may still be chosen.
  const started = chat.model !== null
  const canSend = started || canStartConversation(usable.state, usable.selected)

  const onNew = () => {
    chat.reset()
    usable.reload()
  }

  return (
    <ConversationLayout
      orgId={orgId}
      chat={chat}
      title={`Envoyez un message à l'agent « ${builtinAgentLabel(agent)} ».`}
      setup={
        <ModelPicker
          state={usable.state}
          selected={usable.selected}
          onSelect={usable.select}
          disabled={chat.isStreaming}
        />
      }
      canSend={canSend}
      canDownload={false}
      onSend={(text) => chat.send(text, started ? undefined : { modelId: usable.selected ?? undefined })}
      onNew={onNew}
    />
  )
}

/**
 * A conversation with the RAG agent (spec 004, FR-46, FR-70): its bases are chosen among mine
 * before the first message, then the model among those usable for these bases; both stay fixed
 * for the whole conversation. « Nouveau » asks for both again.
 */
function RagConversation({ orgId, agent }: { orgId: string; agent: string }) {
  const chat = useChat(orgId, { kind: 'builtin', name: agent })
  const bases = useKnowledgeBases(orgId)
  const [chosen, setChosen] = useState<string[]>([])
  const usable = useUsableModels(orgId, { kind: 'builtin', name: agent }, chosen)

  if (chat.forbidden) return <NoSharedAgent />

  const started = chat.model !== null
  const canSend =
    started || (chosen.length > 0 && canStartConversation(usable.state, usable.selected))

  const onNew = () => {
    chat.reset()
    setChosen([])
    usable.reload()
    void bases.reload()
  }

  // The names of the chosen bases, in the order of my bases (plain text).
  const names =
    bases.state.status === 'ready'
      ? bases.state.bases.filter((b) => chosen.includes(b.id)).map((b) => b.name)
      : []

  return (
    <ConversationLayout
      orgId={orgId}
      chat={chat}
      title={`Envoyez un message à l'agent « ${builtinAgentLabel(agent)} ».`}
      setup={
        <>
          <KnowledgeBasePicker
            state={bases.state}
            selected={chosen}
            onChange={setChosen}
            disabled={chat.isStreaming}
          />
          <ModelPicker
            state={usable.state}
            selected={usable.selected}
            onSelect={usable.select}
            disabled={chat.isStreaming}
          />
        </>
      }
      scope={started && <p className="break-all">Bases : {names.join(', ')}</p>}
      canSend={canSend}
      canDownload // this agent is offered only with `knowledge_bases:use`
      onSend={(text) =>
        chat.send(
          text,
          started ? undefined : { modelId: usable.selected ?? undefined, knowledgeBaseIds: chosen },
        )
      }
      onNew={onNew}
    />
  )
}
