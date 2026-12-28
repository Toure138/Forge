import { type FormEvent, useRef, useState } from 'react'
import type { HistoryEntry } from '../../lib/api'
import { PageHeader } from '../layout/PageHeader'
import { useHistory } from './useHistory'
import { ConversationActions } from './ConversationActions'

const names: Record<HistoryEntry['agent']['kind'], string> = {
  assistant: 'Assistant', rag: 'Recherche', analyst: 'Analyste', configured: 'Agent',
}

export function HistoryPanel({ orgId, onOpen }: { orgId: string; onOpen?: (id: string) => void }) {
  const history = useHistory(orgId)
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const searchInput = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const onDone = async (message: string) => {
    await history.search(history.words)
    setStatus(message)
    setTimeout(() => (list.current ?? searchInput.current)?.focus(), 0)
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void history.search(query)
  }
  return <div className="flex h-full flex-col bg-page text-ink">
    <PageHeader><h1 tabIndex={-1} className="text-xl font-bold">Historique</h1></PageHeader>
    <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6 split:px-7">
      <div className="mx-auto max-w-3xl space-y-5">
        <form onSubmit={submit} className="flex flex-wrap gap-2">
          <label htmlFor="history-search" className="sr-only">Rechercher dans les titres</label>
          <input ref={searchInput} id="history-search" value={query} onChange={(event) => setQuery(event.target.value)}
            maxLength={100} placeholder="Rechercher dans les titres"
            className="min-h-11 min-w-0 flex-1 rounded-lg border border-line bg-page px-3" />
          <button type="submit" className="min-h-11 rounded-lg bg-brand px-4 font-semibold text-white">Rechercher</button>
        </form>
        {history.page && <p className="text-sm text-muted">Les conversations sans nouveau message depuis {history.page.retention_days} jours sont supprimées automatiquement.</p>}
        {status && <p role="status">{status}</p>}
        {history.loading && <p role="status">Chargement...</p>}
        {history.error && <div role="alert">
          <p>Impossible de charger l'historique.</p>
          <button type="button" className="min-h-11 underline" onClick={() => void history.search(history.words)}>Réessayer</button>
        </div>}
        {!history.loading && history.page?.entries.length === 0 && <p>Aucune conversation.</p>}
        {history.page && <ul ref={list} tabIndex={-1} aria-label="Conversations" className="space-y-2">{history.page.entries.map((entry) =>
          <li key={entry.id} className="rounded-xl border border-line p-4">
            <p className="break-words font-semibold">{entry.title}</p>
            <p className="text-sm text-muted">
              {entry.agent.kind === 'configured' ? entry.agent.name ?? 'Agent non accessible' : names[entry.agent.kind]}
              {' - '}
              <time dateTime={entry.last_message_at}>{new Intl.DateTimeFormat('fr-FR', { dateStyle: 'medium' }).format(new Date(entry.last_message_at))}</time>
            </p>
            {onOpen && <button type="button" className="min-h-11 underline" onClick={() => onOpen(entry.id)}>Ouvrir</button>}
            <ConversationActions orgId={orgId} entry={entry} onDone={onDone} />
          </li>)}</ul>}
        {history.page && history.page.deletable_count > 0 && <ConversationActions orgId={orgId} count={history.page.deletable_count} onDone={onDone} />}
        {history.page?.next && <button type="button" disabled={history.moreLoading}
          onClick={() => void history.more()} className="min-h-11 rounded-lg border border-line px-4">
          {history.moreLoading ? 'Chargement...' : 'Afficher plus'}
        </button>}
      </div>
    </div>
  </div>
}
