import { modelRefLabel } from '../../lib/models'
import { ChatFrame } from './ChatFrame'
import { PastExchanges } from './PastExchanges'
import { useConversationHistory } from './useConversationHistory'

export function HistoryConversation({ orgId, conversationId, canDownload, onNew }: {
  orgId: string; conversationId: string; canDownload: boolean; onNew: () => void
}) {
  const history = useConversationHistory(orgId, conversationId)
  const view = history.view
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
    {view && <PastExchanges orgId={orgId} conversationId={conversationId}
      exchanges={view.exchanges} hasOlder={view.has_older} olderLoading={history.olderLoading}
      olderError={history.olderError} onOlder={history.older} canDownload={canDownload} />}
  </ChatFrame>
}
