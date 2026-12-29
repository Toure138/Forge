import type { ReactNode } from 'react'
import type { ConversationView } from '../../lib/api'
import { modelRefLabel } from '../../lib/models'
import { AnalystConversation } from './AnalystConversation'
import { Attachments } from './Attachments'
import { ConversationLayout } from './ConversationLayout'
import { useChat } from './useChat'
import { ChatFrame } from './ChatFrame'
import { PastExchanges } from './PastExchanges'
import { useAttachments } from './useAttachments'
import { useConversationHistory } from './useConversationHistory'

export function HistoryConversation({ orgId, conversationId, canDownload, canAttach = false, onNew }: {
  orgId: string; conversationId: string; canDownload: boolean; canAttach?: boolean; onNew: () => void
}) {
  const history = useConversationHistory(orgId, conversationId)
  const view = history.view
  const canContinue = view?.continuation.possible === true &&
    (view.agent.kind !== 'configured' || view.configured_agent_id !== null)
  return <ChatFrame title={view?.title ?? 'Conversation'}>
    <div className="mx-auto w-full max-w-180 px-4 pt-4 split:px-7">
      <button type="button" onClick={onNew} className="min-h-11 rounded-lg border border-line px-4">
        Nouvelle conversation
      </button>
      {history.loading && <p role="status">Chargement...</p>}
      {history.error && <div role="alert">
        <p>Cette conversation est introuvable. Commencez-en une nouvelle.</p>
        <button type="button" onClick={() => void history.reload()}>Réessayer</button>
      </div>}
      {view && <div className="space-y-1 py-4 text-sm text-muted">
        <p>Agent : {view.agent.kind === 'configured' ? view.agent.name ?? 'Agent non accessible' : view.agent.kind}</p>
        <p>Modèle : {modelRefLabel(view.model)}</p>
        {view.knowledge_bases && <p>Bases accessibles : {view.knowledge_bases.names?.join(', ') || 'aucune'}.
          {' '}{view.knowledge_bases.total - view.knowledge_bases.readable} non accessibles.</p>}
      </div>}
    </div>
    {view && (canContinue
      ? view.agent.kind === 'analyst'
        ? <AnalystConversation orgId={orgId} initial={view} onNewConversation={onNew}
            past={<PastExchanges embedded orgId={orgId} conversationId={conversationId}
              exchanges={view.exchanges} hasOlder={view.has_older} olderLoading={history.olderLoading}
              olderError={history.olderError} onOlder={history.older} canDownload={canDownload} />} />
        : <ResumeChat orgId={orgId} view={view} canDownload={canDownload} canAttach={canAttach} onNew={onNew}
            past={<PastExchanges embedded orgId={orgId} conversationId={conversationId}
              exchanges={view.exchanges} hasOlder={view.has_older} olderLoading={history.olderLoading}
              olderError={history.olderError} onOlder={history.older} canDownload={canDownload} />} />
      : <div className="min-h-0 flex-1 overflow-y-auto">
          {takesFiles(view) && <ClosedFiles orgId={orgId} view={view} onNew={onNew} />}
          <p role="status" className="mx-auto max-w-180 px-4 py-3 text-warn">
            {view.continuation.reason === 'model_unavailable'
              ? "Cette conversation peut être relue, mais plus poursuivie : son modèle n'est plus disponible."
              : "Cette conversation peut être relue, mais plus poursuivie : cet agent n'est plus accessible."}
          </p>
          <PastExchanges orgId={orgId} conversationId={conversationId} exchanges={view.exchanges}
            hasOlder={view.has_older} olderLoading={history.olderLoading} olderError={history.olderError}
            onOlder={history.older} canDownload={canDownload} />
        </div>)}
  </ChatFrame>
}

/** Only a conversation with `rag` or a configured agent may have files (spec 017, FR-1). */
function takesFiles(view: ConversationView): boolean {
  return view.agent.kind === 'rag' || view.agent.kind === 'configured'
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
  return <ConversationLayout orgId={orgId} chat={chat} past={past}
    attachments={hasFiles && <Attachments files={files} canAdd={canAdd} hasStarted onNew={onNew} />}
    onDropFiles={canAdd ? files.choose : undefined}
    title="Conversation" setup={null} canSend={isOpen && !files.hasWaiting}
    canDownload={canDownload} onSend={chat.send} onNew={onNew} />
}
