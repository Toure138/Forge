import { type FormEvent, useRef, useState } from 'react'
import { agentName } from '../../lib/agents'
import { FIELD, SMALL_BUTTON } from '../agents/styles'
import { useHistory } from './useHistory'
import { ConversationActions } from './ConversationActions'
import { byPeriod } from './periods'

const hour = new Intl.DateTimeFormat('fr-FR', { timeStyle: 'short' })
const day = new Intl.DateTimeFormat('fr-FR', { dateStyle: 'medium' })

/**
 * My conversations (spec 014), one per line and by period (spec 046, FR-5): the whole line opens
 * it, and what changes it is in its menu.
 */
export function HistoryPanel({ orgId, onOpen, onChanged }: {
  orgId: string
  onOpen?: (id: string) => void
  /** A conversation was renamed or deleted. */
  onChanged?: () => void
}) {
  const history = useHistory(orgId)
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const searchInput = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const onDone = async (message: string) => {
    onChanged?.()
    await history.search(history.words)
    setStatus(message)
    // Without its scroll, which would hide the message above the list.
    setTimeout(() => (list.current ?? searchInput.current)?.focus({ preventScroll: true }), 0)
  }
  const more = async () => {
    const first = history.page?.entries.length ?? 0
    await history.more()
    // The first new conversation: « Afficher plus » may have gone with the last page.
    setTimeout(() => list.current?.querySelectorAll('li')[first]?.focus(), 0)
  }
  const [now] = useState(() => new Date())
  const today = now.toDateString()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void history.search(query)
  }
  return (
    <div className="space-y-6">
      <form onSubmit={submit} className="flex gap-2">
        <label htmlFor="history-search" className="sr-only">Rechercher dans les titres</label>
        <input
          ref={searchInput}
          id="history-search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          maxLength={100}
          placeholder="Rechercher dans les titres"
          className={FIELD}
        />
        <button type="submit" className={`${SMALL_BUTTON} min-h-11`}>Rechercher</button>
      </form>
      {status && <p role="status" className="text-sm text-ok">{status}</p>}
      {history.loading && <p role="status" className="text-sm text-muted">Chargement...</p>}
      {history.error && (
        <div role="alert" className="space-y-3">
          <p className="text-danger">Impossible de charger l'historique.</p>
          <button type="button" className={SMALL_BUTTON} onClick={() => void history.search(history.words)}>
            Réessayer
          </button>
        </div>
      )}
      {!history.loading && history.page?.entries.length === 0 && (
        <p className="text-muted">Aucune conversation.</p>
      )}
      {history.page && history.page.entries.length > 0 && (
        <div ref={list} tabIndex={-1} role="group" aria-label="Conversations" className="space-y-6 outline-none">
          {byPeriod(history.page.entries, now).map(({ label, entries }) => (
            <section key={label}>
              <h2 className="px-3 pb-1 text-sm text-muted">{label}</h2>
              <ul aria-label={label}>
                {entries.map((entry) => {
                  const at = new Date(entry.last_message_at)
                  return (
                    <li
                      key={entry.id}
                      tabIndex={-1}
                      className="relative flex items-center gap-3 rounded-lg px-3 py-2 hover:bg-control/60"
                    >
                      <div className="min-w-0 flex-1">
                        {onOpen ? (
                          <button
                            type="button"
                            title={entry.title}
                            onClick={() => onOpen(entry.id)}
                            // The whole line opens it.
                            className="block max-w-full cursor-pointer truncate text-left font-medium after:absolute after:inset-0 after:rounded-lg"
                          >
                            {entry.title}
                          </button>
                        ) : (
                          <p className="truncate font-medium">{entry.title}</p>
                        )}
                        <p className="truncate text-sm text-muted">
                          {agentName(entry.agent)}
                          {' · '}
                          <time dateTime={entry.last_message_at}>
                            {(at.toDateString() === today ? hour : day).format(at)}
                          </time>
                        </p>
                      </div>
                      <ConversationActions orgId={orgId} entry={entry} onDone={onDone} />
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}
        </div>
      )}
      {history.page?.next && (
        <button
          type="button"
          aria-disabled={history.moreLoading}
          onClick={() => void more()}
          className={SMALL_BUTTON}
        >
          {history.moreLoading ? 'Chargement...' : 'Afficher plus'}
        </button>
      )}
      {history.page && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
          <p className="text-sm text-muted">
            Supprimées après {history.page.retention_days} jours sans message.
          </p>
          {history.page.deletable_count > 0 && (
            <ConversationActions orgId={orgId} count={history.page.deletable_count} onDone={onDone} />
          )}
        </div>
      )}
    </div>
  )
}
