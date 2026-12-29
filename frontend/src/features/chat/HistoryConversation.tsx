import type { ReactNode } from 'react'
import type { ConversationView } from '../../lib/api'
import { modelRefLabel } from '../../lib/models'
import { AnalystConversation } from './AnalystConversation'
import { ConversationLayout } from './ConversationLayout'
import { useChat } from './useChat'
import { ChatFrame } from './ChatFrame'
import { PastExchanges } from './PastExchanges'
import { useConversationHistory } from './useConversationHistory'

export function HistoryConversation({ orgId, conversationId, canDownload, onNew }: {
  orgId: string; conversationId: string; canDownload: boolean; onNew: () => void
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
        : <ResumeChat orgId={orgId} view={view} canDownload={canDownload} onNew={onNew}
            past={<PastExchanges embedded orgId={orgId} conversationId={conversationId}
              exchanges={view.exchanges} hasOlder={view.has_older} olderLoading={history.olderLoading}
              olderError={history.olderError} onOlder={history.older} canDownload={canDownload} />} />
      : <div className="min-h-0 flex-1 overflow-y-auto">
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

function ResumeChat({ orgId, view, past, canDownload, onNew }: {
  orgId: string; view: ConversationView; past: ReactNode; canDownload: boolean; onNew: () => void
}) {
  const target = view.agent.kind === 'configured' && view.configured_agent_id
    ? { kind: 'configured' as const, id: view.configured_agent_id }
    : { kind: 'builtin' as const, name: view.agent.kind }
  const chat = useChat(orgId, target, view)
  return <ConversationLayout orgId={orgId} chat={chat} past={past}
    title="Conversation" setup={null} canSend={!chat.forbidden && chat.error?.code !== 'conversation_not_found' && chat.error?.code !== 'conversation_deleted'}
    canDownload={canDownload} onSend={chat.send} onNew={onNew} />
}
