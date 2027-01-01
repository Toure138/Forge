import { type ReactNode, useState } from 'react'
import type { ConversationView, HistoryExchange } from '../../lib/api'
import { agentName } from '../../lib/agents'
import { isWaiting } from '../../lib/missions'
import { modelRefLabel } from '../../lib/models'
import { AnalystConversation } from './AnalystConversation'
import { AttachFile, Attachments } from './Attachments'
import { ConversationLayout } from './ConversationLayout'
import { useChat } from './useChat'
import { ChatFrame } from './ChatFrame'
import { ForgeConversation } from './ForgeConversation'
import type { WaitingMission } from './useMission'
import { MissionConversation } from './MissionConversation'
import { PastExchanges } from './PastExchanges'
import { useAgents } from './useAgents'
import { useAttachments } from './useAttachments'
import { useConversationHistory } from './useConversationHistory'
import { usePickers } from './usePickers'

export function HistoryConversation({ orgId, conversationId, canDownload, canAttach = false, canMakeAgent = false, onNew }: {
  orgId: string; conversationId: string; canDownload: boolean; canAttach?: boolean; canMakeAgent?: boolean; onNew: () => void
}) {
  const history = useConversationHistory(orgId, conversationId)
  const view = history.view
  const again = history.reload
  const canContinue = view?.continuation.possible === true &&
    (view.agent.kind !== 'configured' || view.configured_agent_id !== null)
  return <ChatFrame title={view?.title ?? 'Conversation'}>
    {/* The same room as the exchanges, whose scroll bar has its own. */}
    <div className="shrink-0 overflow-hidden [scrollbar-gutter:stable]"><div className="mx-auto w-full max-w-180 px-4 pt-4 split:px-7">
      {!canContinue && <button type="button" onClick={onNew} className="min-h-11 rounded-lg border border-line px-4">
        Nouvelle conversation
      </button>}
      {history.loading && <p role="status">Chargement...</p>}
      {history.error && <div role="alert">
        <p>Cette conversation est introuvable. Commencez-en une nouvelle.</p>
        <button type="button" onClick={() => void history.reload()}>Réessayer</button>
      </div>}
      {view && <div className="space-y-1 py-4 text-sm text-muted">
        <p>Assistant : {agentName(view.agent)}</p>
        {/* With « Forge », each message has its own, and the bases are chosen under it. */}
        {view.agent.kind !== 'forge' && <p>Modèle : {modelRefLabel(view.model)}</p>}
        {view.knowledge_bases && view.agent.kind !== 'forge' && !isPageOnly(view) && <p className="break-words">{basesOf(view.knowledge_bases)}</p>}
      </div>}
    </div></div>
    {view && (canContinue
      ? view.agent.kind === 'forge'
        ? <ResumeForge orgId={orgId} view={view} canUseBases={canDownload} canAttach={canAttach} canMakeAgent={canMakeAgent} onNew={onNew} onOver={again}
            past={(exchanges) => <PastExchanges embedded orgId={orgId} conversationId={conversationId}
              exchanges={exchanges} hasOlder={view.has_older} olderLoading={history.olderLoading}
              olderError={history.olderError} onOlder={history.older} canDownload={canDownload} />} />
        : view.agent.kind === 'analyst'
        ? <AnalystConversation orgId={orgId} initial={view} onNewConversation={onNew}
            past={<PastExchanges embedded orgId={orgId} conversationId={conversationId}
              exchanges={view.exchanges} hasOlder={view.has_older} olderLoading={history.olderLoading}
              olderError={history.olderError} onOlder={history.older} canDownload={canDownload} givesResults />} />
        : view.agent.kind === 'mission'
        ? <ResumeMission orgId={orgId} view={view} onNew={onNew} onOver={again} past={(exchanges) =>
            <PastExchanges embedded orgId={orgId} conversationId={conversationId}
              exchanges={exchanges} hasOlder={view.has_older} olderLoading={history.olderLoading}
              olderError={history.olderError} onOlder={history.older} canDownload={canDownload} givesResults />} />
        : <ResumeChat orgId={orgId} view={view} canDownload={canDownload} canAttach={canAttach} onNew={onNew}
            past={<PastExchanges embedded orgId={orgId} conversationId={conversationId}
              exchanges={view.exchanges} hasOlder={view.has_older} olderLoading={history.olderLoading}
              olderError={history.olderError} onOlder={history.older} canDownload={canDownload} />} />
      : <div className="min-h-0 flex-1 overflow-y-auto">
          {takesFiles(view) && !isPageOnly(view) && <ClosedFiles orgId={orgId} view={view} onNew={onNew} />}
          <p role="status" className="mx-auto max-w-180 px-4 py-3 text-warn">
            Cette conversation peut être relue, mais plus poursuivie : {CLOSED[view.continuation.reason ?? 'agent_unavailable']}
          </p>
          <PastExchanges orgId={orgId} conversationId={conversationId} exchanges={view.exchanges}
            hasOlder={view.has_older} olderLoading={history.olderLoading} olderError={history.olderError}
            onOlder={history.older} canDownload={canDownload}
            givesResults={view.agent.kind === 'analyst' || view.agent.kind === 'mission'} />
        </div>)}
  </ChatFrame>
}

function basesOf({ names, readable, total }: NonNullable<ConversationView['knowledge_bases']>): string {
  if (total === 0) return 'Aucune base : seuls vos fichiers joints sont lus.'
  const lost = total - readable
  const hidden = lost === 0 ? '' : ` ${lost} non accessible${lost === 1 ? '' : 's'}.`
  return `Bases accessibles : ${names?.join(', ') || (readable === 0 ? 'aucune' : readable)}.${hidden}`
}

const CLOSED = {
  model_unavailable: "son modèle n'est plus disponible.",
  agent_unavailable: "cet assistant n'est plus accessible.",
  page_only: "ses pages n'ont pas été gardées.",
} as const

/** Spec 042: only about the pages of a browser, on no base and with no file. */
function isPageOnly(view: ConversationView): boolean {
  return view.continuation.reason === 'page_only'
}

/** Only a conversation with `rag` or a configured agent may have files (spec 017, FR-1). */
function takesFiles(view: ConversationView): boolean {
  return view.agent.kind === 'rag' || view.agent.kind === 'configured' || view.agent.kind === 'forge'
}

/** The last Mission of a conversation, if it still waits or works. */
function waitingIn(view: ConversationView, onOver: () => void): WaitingMission | null {
  const last = view.exchanges.at(-1)
  return last?.mission && (isWaiting(last.mission) || last.mission.status === 'running')
    ? { missionId: last.mission.mission_id, request: last.question, onOver } : null
}

/** A discussion with « Forge » (spec 040): its next message may go to any agent offered now. */
function ResumeForge({ orgId, view, past, canUseBases, canAttach, canMakeAgent, onNew, onOver }: {
  orgId: string; view: ConversationView; past: (exchanges: HistoryExchange[]) => ReactNode
  canUseBases: boolean; canAttach: boolean; canMakeAgent: boolean; onNew: () => void; onOver: () => void
}) {
  const { state } = useAgents(orgId, { configured: false, builtin: true })
  // Only that of the opening: the older pages come before it.
  const [waiting] = useState(() => waitingIn(view, onOver))
  if (state.status === 'loading') return <p role="status" className="px-4 split:px-7">Chargement...</p>
  const agents = state.status === 'ready' ? (state.builtin ?? []).map((agent) => agent.name) : []
  return <ForgeConversation orgId={orgId} canAttach={canAttach} canMakeAgent={canMakeAgent} onNewConversation={onNew}
    // A permission, never a role: as in the list of the chat.
    agents={canUseBases ? agents : agents.filter((name) => name === 'assistant')}
    initial={{ view, waiting }}
    past={past(waiting === null ? view.exchanges : view.exchanges.slice(0, -1))} />
}

/** Its last Mission goes on where it is: waiting, with its offer of now (spec 033), or at work (059). */
function ResumeMission({ orgId, view, past, onNew, onOver }: {
  orgId: string; view: ConversationView; past: (exchanges: HistoryExchange[]) => ReactNode
  onNew: () => void; onOver: () => void
}) {
  // Only that of the opening: the older pages come before it.
  const [waiting] = useState(() => waitingIn(view, onOver))
  return <MissionConversation orgId={orgId} initial={{ id: view.id, model: view.model, automatic: view.automatic, waiting }}
    past={past(waiting === null ? view.exchanges : view.exchanges.slice(0, -1))} onNewConversation={onNew} />
}

const never = () => {}

/** A conversation that no longer goes on keeps its files: to see and to delete, not to add. */
function ClosedFiles({ orgId, view, onNew }: {
  orgId: string; view: ConversationView; onNew: () => void
}) {
  const files = useAttachments(orgId, view.id, never, true)
  return <div className="mx-auto max-w-180 px-4 split:px-7">
    <Attachments files={files} canAdd={false} hasStarted onNew={onNew} />
  </div>
}

function ResumeChat({ orgId, view, past, canDownload, canAttach, onNew }: {
  orgId: string; view: ConversationView; past: ReactNode; canDownload: boolean; canAttach: boolean
  onNew: () => void
}) {
  const target = view.agent.kind === 'configured' && view.configured_agent_id
    ? { kind: 'configured' as const, id: view.configured_agent_id }
    : { kind: 'builtin' as const, name: view.agent.kind }
  const chat = useChat(orgId, target, view)
  const hasFiles = takesFiles(view)
  const files = useAttachments(orgId, chat.conversationId, chat.begin, hasFiles)
  const isOpen = !chat.forbidden && chat.error?.code !== 'conversation_not_found' && chat.error?.code !== 'conversation_deleted'
  const canAdd = hasFiles && canAttach && isOpen
  const pickers = usePickers(files, canAdd)
  return <ConversationLayout orgId={orgId} chat={chat} past={past}
    attachments={hasFiles && <Attachments files={files} canAdd={canAdd} hasStarted
      isAnswering={chat.isStreaming} onNew={onNew} />}
    onDropFiles={canAdd ? files.choose : undefined}
    pickers={pickers}
    title="Conversation" attach={canAdd && <AttachFile onChoose={files.choose} />} canSend={isOpen && !files.hasWaiting}
    canDownload={canDownload} onSend={chat.send} onNew={onNew} />
}
