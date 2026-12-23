import { type FormEvent, type ReactNode, useState } from 'react'
import type { AgentInfo, Permission, RagFinal, RagStep } from '../../lib/api'
import { OUTCOME_MESSAGES, messageFor, partialAccessMessage } from '../../lib/errors'
import { modelRefLabel } from '../../lib/models'
import { DriveNoticeBanner } from '../drive/DriveNoticeBanner'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { FacedSelect } from '../layout/FacedSelect'
import { Icon } from '../layout/Icon'
import { PageHeader } from '../layout/PageHeader'
import { AnswerText } from './AnswerText'
import { Citations } from './Citations'
import { KnowledgeBasePicker } from './KnowledgeBasePicker'
import { ModelPicker } from './ModelPicker'
import { useAgents } from './useAgents'
import { type ChatMessage, RAG_AGENT, type RagAnswer, useChat } from './useChat'
import { useCitationViewer } from './useCitationViewer'
import { useFollowEnd } from './useFollowEnd'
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
  if (!permissions.includes('agents:use')) {
    return (
      <ChatFrame title="Chat">
        <NoSharedAgent />
      </ChatFrame>
    )
  }
  return <AgentChat orgId={orgId} canUseBases={permissions.includes('knowledge_bases:use')} />
}

/**
 * The header and the conversation. With `sources`, the right part of a large screen (`--source`
 * of its width) is kept for the opened citation: `Citations` lays it there, over this frame.
 */
function ChatFrame({
  title,
  sources = false,
  children,
}: {
  title: ReactNode
  sources?: boolean
  children: ReactNode
}) {
  return (
    <div
      className={`relative isolate flex h-full flex-col [--source:0%] ${sources ? 'split:[--source:51%]' : ''}`}
    >
      <PageHeader className="mr-(--source) pr-34 split:pr-36">
        <div className="min-w-0 text-xl leading-tight font-bold">{title}</div>
      </PageHeader>
      {children}
      {sources && (
        <div className="absolute inset-y-0 right-0 hidden w-(--source) items-center justify-center border-l border-line bg-desk p-6 text-center text-muted split:flex">
          <p>Le passage cité s'affichera ici.</p>
        </div>
      )}
    </div>
  )
}

/** What the chat says instead of a conversation. */
function Notice({ children }: { children: ReactNode }) {
  return <div className="mx-auto w-full max-w-180 px-4 py-6 split:px-7">{children}</div>
}

function NoSharedAgent() {
  return (
    <Notice>
      <p className="text-muted">{NO_SHARED_AGENT}</p>
    </Notice>
  )
}

function AgentChat({ orgId, canUseBases }: { orgId: string; canUseBases: boolean }) {
  const state = useAgents(orgId)
  const [selected, setSelected] = useState<string | null>(null)

  if (state.status === 'loading') {
    return (
      <ChatFrame title="Chat">
        <Notice>
          <p className="text-muted">Chargement des agents…</p>
        </Notice>
      </ChatFrame>
    )
  }
  if (state.status === 'forbidden') {
    return (
      <ChatFrame title="Chat">
        <NoSharedAgent />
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
  // Without the permission, the RAG agent is neither offered nor opened, even if it was chosen.
  const agents = canUseBases ? state.agents : state.agents.filter((a) => a.name !== RAG_AGENT)
  if (agents.length === 0) {
    return (
      <ChatFrame title="Chat">
        <Notice>
          <p className="text-muted">Aucun agent disponible.</p>
        </Notice>
      </ChatFrame>
    )
  }
  const agent = pickAgent(agents, selected)

  return (
    <ChatFrame
      sources={agent === RAG_AGENT}
      title={
        <FacedSelect
          aria-label="Agent"
          value={agent}
          onChange={(e) => setSelected(e.target.value)}
          className="-ml-2 w-fit max-w-[calc(100%+0.5rem)] hover:bg-control"
          face={
            <div className="flex min-h-11 items-center gap-2 px-2">
              <span className="truncate">{agent}</span>
              <Icon name="down" />
            </div>
          }
        >
          {agents.map((a) => (
            <option key={a.name} value={a.name} title={a.description}>
              {a.name}
            </option>
          ))}
        </FacedSelect>
      }
    >
      {/* Another agent: another conversation (the thread id is per agent on the server). */}
      {agent === RAG_AGENT ? (
        <RagConversation key={agent} orgId={orgId} agent={agent} />
      ) : (
        <Conversation key={agent} orgId={orgId} agent={agent} />
      )}
    </ChatFrame>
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
      setup={
        <ModelPicker
          state={usable.state}
          selected={usable.selected}
          onSelect={usable.select}
          disabled={chat.isStreaming}
        />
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
      scope={<p className="break-all">Bases : {names.join(', ')}</p>}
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
  /** The choices of a new conversation, until the server has started it. */
  setup: ReactNode
  /** What a started conversation covers, fixed. */
  scope?: ReactNode
  canSend: boolean
  onSend: (text: string) => Promise<void>
  onNew: () => void
}

function ConversationLayout({
  orgId,
  agent,
  chat,
  setup,
  scope,
  canSend,
  onSend,
  onNew,
}: LayoutProps) {
  const { messages, isStreaming, error, model } = chat
  const [input, setInput] = useState('')
  const thread = useFollowEnd(messages, error)

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const text = input.trim()
    if (!text || isStreaming || !canSend) return
    setInput('')
    void onSend(text)
  }

  return (
    <div className="mr-(--source) flex min-h-0 flex-1 flex-col">
      <button
        type="button"
        onClick={onNew}
        className="absolute top-4 right-[calc(var(--source)+1rem)] inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full bg-control px-4 text-[0.9375rem] font-medium hover:bg-control-hover split:right-[calc(var(--source)+1.75rem)]"
      >
        <Icon name="add" />
        Nouveau
      </button>
      <div ref={thread} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-180 px-4 pt-6 pb-8 split:px-7">
          {model !== null && scope !== undefined && (
            <div className="mb-6.5 text-sm text-muted">{scope}</div>
          )}
          {messages.length === 0 && (
            <h2 className="mb-7 pt-4 text-[1.75rem] leading-tight font-bold text-balance split:pt-12">
              Envoie un message à l'agent « {agent} ».
            </h2>
          )}
          {model === null && <div className="mb-8 space-y-6">{setup}</div>}
          <div aria-live="polite">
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
            <p role="alert" className="text-danger">
              {messageFor(error, { model: model?.display_name })}
            </p>
          )}
        </div>
      </div>
      <form onSubmit={onSubmit} className="mx-auto w-full max-w-180 px-4 pb-5 split:px-7">
        <div className="rounded-lg border border-edge bg-field has-[input:focus-visible]:outline-2 has-[input:focus-visible]:-outline-offset-1 has-[input:focus-visible]:outline-ink">
          <input
            className="w-full bg-transparent px-4 pt-3.5 pb-2 outline-none"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ton message…"
            aria-label="Message"
          />
          <div className="flex items-center justify-between gap-3 pr-2 pb-2 pl-4">
            <div className="min-w-0 text-sm text-muted">
              {model !== null && <p className="truncate">Modèle : {modelRefLabel(model)}</p>}
            </div>
            <button
              type="submit"
              disabled={isStreaming || !input.trim() || !canSend}
              className="min-h-11 shrink-0 cursor-pointer rounded-full bg-brand px-4 text-[0.9375rem] font-semibold text-on-brand hover:bg-brand-hover disabled:cursor-default disabled:bg-control disabled:text-muted"
            >
              Envoyer
            </button>
          </div>
        </div>
      </form>
    </div>
  )
}

const ANSWER = 'mb-9 text-[1.0625rem] leading-[1.75]'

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
      return (
        <h2
          className={`mb-3 break-words whitespace-pre-wrap ${
            // A long text pasted as a question is not a title.
            message.content.length > 200
              ? 'font-medium'
              : 'text-[1.3125rem] leading-snug font-bold text-pretty'
          }`}
        >
          {message.content}
        </h2>
      )
    case 'assistant':
      return (
        <div className={ANSWER}>
          {message.tools.length > 0 && (
            <p className="mb-2 flex items-center gap-2 text-sm text-muted">
              <Icon name="tool" />
              <span className="min-w-0 break-words">{message.tools.join(', ')}</span>
            </p>
          )}
          <p className="break-words whitespace-pre-wrap">
            {message.content || (pending ? '…' : '')}
          </p>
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
        <div className={`${ANSWER} space-y-3`}>
          {message.steps.length > 0 && (
            <Steps steps={message.steps} running={message.answer.status === 'streaming'} />
          )}
          {message.partialAccess !== null && (
            <p role="status" className="text-sm text-warn">
              {partialAccessMessage(message.partialAccess)}
            </p>
          )}
          {message.driveNotice !== null && <DriveNoticeBanner notice={message.driveNotice} />}
          <RagAnswerView orgId={orgId} answer={message.answer} />
        </div>
      )
  }
}

/** The steps of a run (FR-50): one per line while it lasts, then on a discreet line. */
function Steps({ steps, running }: { steps: readonly RagStep[]; running: boolean }) {
  return (
    <ol
      aria-label="Étapes"
      className={`flex text-muted ${
        running ? 'flex-col gap-1.5 text-[0.9375rem]' : 'flex-wrap gap-x-4 gap-y-0.5 text-[0.8125rem]'
      }`}
    >
      {steps.map((step, i) => {
        const now = running && i === steps.length - 1
        return (
          <li
            key={i}
            className={`flex min-w-0 items-center leading-normal ${running ? 'gap-2.5' : 'gap-1.5'} ${now ? 'text-ink' : ''}`}
          >
            <Icon
              name={now ? 'running' : 'check'}
              className={`${running ? 'size-4' : 'size-3.5'} ${now ? 'motion-safe:animate-spin' : ''}`}
            />
            <span className="min-w-0 break-words">{stepLabel(step)}</span>
          </li>
        )
      })}
    </ol>
  )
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
      return (
        <div className="text-muted">
          {answer.draft === '' ? <p>…</p> : <AnswerText text={answer.draft} />}
        </div>
      )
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
        openNumber={viewer.opened?.n}
        // T085: the citation takes the focus; closing it gives the focus back to this marker.
        onCite={(n, marker) => viewer.open(n, { returnTo: marker, moveFocus: true })}
      />
      {final.citations.length > 0 && (
        <>
          <p className="mt-4 mb-1 text-sm text-muted">
            {final.citations.length > 1
              ? `${final.citations.length} citations vérifiées`
              : 'Citation vérifiée'}
          </p>
          <Citations orgId={orgId} citations={final.citations} viewer={viewer} />
        </>
      )}
    </div>
  )
}
