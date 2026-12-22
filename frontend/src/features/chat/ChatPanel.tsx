import { type FormEvent, type ReactNode, useState } from 'react'
import type { AgentInfo, Permission, RagFinal, RagStep } from '../../lib/api'
import { OUTCOME_MESSAGES, messageFor, partialAccessMessage } from '../../lib/errors'
import { modelRefLabel } from '../../lib/models'
import { DriveNoticeBanner } from '../drive/DriveNoticeBanner'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { AnswerText } from './AnswerText'
import { Citations } from './Citations'
import { KnowledgeBasePicker } from './KnowledgeBasePicker'
import { ModelPicker } from './ModelPicker'
import { useAgents } from './useAgents'
import { type ChatMessage, RAG_AGENT, type RagAnswer, useChat } from './useChat'
import { useCitationViewer } from './useCitationViewer'
import { canStartConversation, useUsableModels } from './useUsableModels'

const NO_SHARED_AGENT = "Aucun agent ne vous est partagé pour l'instant."

interface Props {
  orgId: string
  permissions: readonly Permission[]
}

/**
 * Chat with the agents of the active organization. Without `agents:use` (Guest, FR-45), or when
 * the server refuses with 403, a clear message instead of an error, and no call to the server.
 * The RAG agent is offered only with `knowledge_bases:use` (T086, a permission, never a role);
 * the server stays the only protection.
 */
export function ChatPanel({ orgId, permissions }: Props) {
  if (!permissions.includes('agents:use')) return <NoSharedAgent />
  return <AgentChat orgId={orgId} canUseBases={permissions.includes('knowledge_bases:use')} />
}

function NoSharedAgent() {
  return <p className="text-slate-600">{NO_SHARED_AGENT}</p>
}

function AgentChat({ orgId, canUseBases }: { orgId: string; canUseBases: boolean }) {
  const state = useAgents(orgId)
  const [selected, setSelected] = useState<string | null>(null)

  if (state.status === 'loading') {
    return <p className="text-sm text-slate-500">Chargement des agents…</p>
  }
  if (state.status === 'forbidden') return <NoSharedAgent />
  if (state.status === 'error') {
    return (
      <p role="alert" className="text-sm text-red-600">
        {messageFor(state.code)}
      </p>
    )
  }
  // Without the permission, the RAG agent is neither offered nor opened, even if it was chosen.
  const agents = canUseBases ? state.agents : state.agents.filter((a) => a.name !== RAG_AGENT)
  if (agents.length === 0) {
    return <p className="text-sm text-slate-500">Aucun agent disponible.</p>
  }
  const agent = pickAgent(agents, selected)

  return (
    <div className="flex h-full flex-col gap-4">
      <select
        aria-label="Agent"
        className="self-start rounded border border-slate-300 bg-white px-2 py-1"
        value={agent}
        onChange={(e) => setSelected(e.target.value)}
      >
        {agents.map((a) => (
          <option key={a.name} value={a.name} title={a.description}>
            {a.name}
          </option>
        ))}
      </select>
      {/* Another agent: another conversation (the thread id is per agent on the server). */}
      {agent === RAG_AGENT ? (
        <RagConversation key={agent} orgId={orgId} agent={agent} />
      ) : (
        <Conversation key={agent} orgId={orgId} agent={agent} />
      )}
    </div>
  )
}

/** The chosen agent, else `assistant` (spec 000's default), else the first one. */
function pickAgent(agents: AgentInfo[], selected: string | null): string {
  const names = agents.map((a) => a.name)
  if (selected !== null && names.includes(selected)) return selected
  return names.includes('assistant') ? 'assistant' : names[0]
}

function Conversation({ orgId, agent }: { orgId: string; agent: string }) {
  const chat = useChat(orgId, agent)
  const usable = useUsableModels(orgId, agent)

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
      agent={agent}
      chat={chat}
      header={
        chat.model !== null ? (
          <p className="text-sm text-slate-600">Modèle : {modelRefLabel(chat.model)}</p>
        ) : (
          <ModelPicker
            state={usable.state}
            selected={usable.selected}
            onSelect={usable.select}
            disabled={chat.isStreaming}
          />
        )
      }
      canSend={canSend}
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
  const chat = useChat(orgId, agent)
  const bases = useKnowledgeBases(orgId)
  const [chosen, setChosen] = useState<string[]>([])
  const usable = useUsableModels(orgId, agent, chosen)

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
      agent={agent}
      chat={chat}
      header={
        chat.model !== null ? (
          <div className="space-y-0.5 text-sm text-slate-600">
            <p className="break-all">Bases : {names.join(', ')}</p>
            <p>Modèle : {modelRefLabel(chat.model)}</p>
          </div>
        ) : (
          <div className="space-y-2">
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
          </div>
        )
      }
      canSend={canSend}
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

interface LayoutProps {
  orgId: string
  agent: string
  chat: ReturnType<typeof useChat>
  header: ReactNode
  canSend: boolean
  onSend: (text: string) => Promise<void>
  onNew: () => void
}

function ConversationLayout({ orgId, agent, chat, header, canSend, onSend, onNew }: LayoutProps) {
  const { messages, isStreaming, error, model } = chat
  const [input, setInput] = useState('')

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const text = input.trim()
    if (!text || isStreaming || !canSend) return
    setInput('')
    void onSend(text)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      {header}
      <div className="min-h-64 flex-1 space-y-3 overflow-y-auto" aria-live="polite">
        {messages.length === 0 && (
          <p className="text-sm text-slate-400">Envoie un message à l'agent « {agent} ».</p>
        )}
        {messages.map((m, i) => (
          <Message
            key={i}
            orgId={orgId}
            message={m}
            pending={isStreaming && i === messages.length - 1}
          />
        ))}
      </div>
      {error !== null && (
        <p role="alert" className="text-sm text-red-600">
          {messageFor(error, { model: model?.display_name })}
        </p>
      )}
      <form onSubmit={onSubmit} className="flex gap-2">
        <input
          className="flex-1 rounded-lg border border-slate-300 px-3 py-2 focus:outline-indigo-500"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ton message…"
          aria-label="Message"
        />
        <button
          type="submit"
          disabled={isStreaming || !input.trim() || !canSend}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-white disabled:opacity-50"
        >
          Envoyer
        </button>
        <button type="button" onClick={onNew} className="rounded-lg border px-3 py-2 text-sm">
          Nouveau
        </button>
      </form>
    </div>
  )
}

const BUBBLE = 'max-w-[80%] rounded-lg px-4 py-2 whitespace-pre-wrap'

function Message({
  orgId,
  message,
  pending,
}: {
  orgId: string
  message: ChatMessage
  pending: boolean
}) {
  switch (message.kind) {
    case 'user':
      return <div className={`${BUBBLE} ml-auto bg-indigo-600 text-white`}>{message.content}</div>
    case 'assistant':
      return (
        <div className={`${BUBBLE} bg-slate-100 text-slate-900`}>
          {message.tools.length > 0 && (
            <div className="mb-1 text-xs text-slate-500">🔧 {message.tools.join(', ')}</div>
          )}
          {message.content || (pending ? '…' : '')}
        </div>
      )
    case 'rag':
      // A run refused before its stream, or failed without any step: nothing to show.
      if (
        message.answer.status === 'failed' &&
        message.steps.length === 0 &&
        message.partialAccess === null &&
        message.driveNotice === null
      ) {
        return null
      }
      return (
        <div className={`${BUBBLE} space-y-2 bg-slate-100 text-slate-900`}>
          {message.steps.length > 0 && (
            <ol aria-label="Étapes" className="space-y-0.5 text-xs text-slate-500">
              {message.steps.map((step, i) => (
                <li key={i}>{stepLabel(step)}</li>
              ))}
            </ol>
          )}
          {message.partialAccess !== null && (
            <p role="status" className="text-sm text-amber-700">
              {partialAccessMessage(message.partialAccess)}
            </p>
          )}
          {message.driveNotice !== null && <DriveNoticeBanner notice={message.driveNotice} />}
          <RagAnswerView orgId={orgId} answer={message.answer} />
        </div>
      )
  }
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count > 1 ? many : one}`
}

/** FR-50: what the run is doing, in French (« 6 passages trouvés dans 2 documents »). */
function stepLabel(step: RagStep): string {
  switch (step.name) {
    case 'retrieval':
      if (step.status === 'start') {
        return step.query === undefined
          ? 'Recherche dans les documents…'
          : `Recherche : ${step.query}`
      }
      if (step.passages === 0) return 'Aucun passage trouvé'
      return `${plural(step.passages, 'passage trouvé', 'passages trouvés')} dans ${plural(step.documents, 'document', 'documents')}`
    case 'contextualization':
      return 'Compréhension de la question…'
    case 'rephrasing':
      return 'Nouvelle formulation…'
    case 'generation':
      return 'Génération de la réponse…'
    case 'verification':
      return 'Vérification des citations…'
  }
}

/**
 * The answer as the user may see it: the draft while it streams (plain text, its raw markers
 * included), then ONLY the verified answer (AC-60); nothing of the draft after a failure.
 */
function RagAnswerView({ orgId, answer }: { orgId: string; answer: RagAnswer }) {
  switch (answer.status) {
    case 'streaming':
      return answer.draft === '' ? <p>…</p> : <AnswerText text={answer.draft} />
    case 'failed':
      return null
    case 'verified':
      return (
        <VerifiedAnswer orgId={orgId} final={answer.final} conversationId={answer.conversationId} />
      )
  }
}

function VerifiedAnswer({
  orgId,
  final,
  conversationId,
}: {
  orgId: string
  final: RagFinal
  conversationId: string
}) {
  const viewer = useCitationViewer(orgId, conversationId, final.message_id)
  // FR-45, FR-48: no answer at all, its message instead ("" from the server).
  if (final.outcome === 'no_source' || final.outcome === 'no_documents') {
    return <p>{OUTCOME_MESSAGES[final.outcome]}</p>
  }
  if (final.text.trim() === '') return <p>{OUTCOME_MESSAGES.not_found}</p>
  return (
    <div>
      <AnswerText
        text={final.text}
        citationNumbers={final.citations.map((c) => c.n)}
        // T085: the citation takes the focus; closing it gives the focus back to this marker.
        onCite={(n, marker) => viewer.open(n, { returnTo: marker, moveFocus: true })}
      />
      {final.citations.length > 0 && (
        <Citations orgId={orgId} citations={final.citations} viewer={viewer} />
      )}
    </div>
  )
}
