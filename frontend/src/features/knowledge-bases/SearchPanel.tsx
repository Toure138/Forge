import { type FormEvent, useId, useState } from 'react'
import type { SearchHit } from '../../lib/api'
import { formatPassageSource } from '../../lib/drive'
import { messageFor } from '../../lib/errors'
import { passageParts } from '../chat/passageParts'
import { SheetRows } from '../chat/SheetRows'
import { DriveNoticeBanner } from '../drive/DriveNoticeBanner'
import { type SearchState, useSearch } from './useSearch'
import { MAIN_BUTTON } from '../agents/styles'

interface Props {
  orgId: string
  /** The bases searched (1 to 10), each readable by me (`kb:read`); the server checks each one. */
  knowledgeBaseIds: string[]
}

/** Same bound as `SearchRequest.query` (backend). */
export const SEARCH_QUERY_MAX = 2000

const SCORE = new Intl.NumberFormat('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

/**
 * Direct search in one or more bases (FR-40): the passages found, most relevant first (the hybrid
 * order with optional reranking), each with its rank, its
 * proximity by the sense, its document, its address and its text. Everything that comes
 * from the documents (names, titles, passages) is untrusted (FR-59, AC-75): React text only,
 * never markup, a link nor an image.
 */
export function SearchPanel({ orgId, knowledgeBaseIds }: Props) {
  const { state, search } = useSearch(orgId)
  const [query, setQuery] = useState('')
  const [error, setError] = useState<string | null>(null)
  const headingId = useId()
  const inputId = useId()
  const errorId = useId()

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const trimmed = query.trim()
    if (trimmed === '') {
      setError('Saisissez votre recherche.')
      return
    }
    setError(null)
    void search(trimmed, knowledgeBaseIds)
  }

  return (
    <section aria-labelledby={headingId} className="space-y-3">
      <h3 id={headingId} className="font-semibold">
        Recherche directe
      </h3>
      <form
        role="search"
        aria-labelledby={headingId}
        noValidate
        onSubmit={onSubmit}
        className="space-y-1"
      >
        <label htmlFor={inputId} className="block text-sm font-medium">
          Rechercher dans les documents
        </label>
        <div className="flex gap-2">
          <input
            id={inputId}
            type="search"
            value={query}
            maxLength={SEARCH_QUERY_MAX}
            autoComplete="off"
            onChange={(e) => setQuery(e.target.value)}
            aria-invalid={error !== null}
            aria-describedby={error !== null ? errorId : undefined}
            className="w-full max-w-xl rounded-lg border border-edge px-3 py-2 text-sm"
          />
          <button type="submit" className={MAIN_BUTTON}>
            Rechercher
          </button>
        </div>
        {error !== null && (
          <p id={errorId} role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
      </form>
      {state.status === 'error' && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(state.code)}
        </p>
      )}
      <p role="status" aria-live="polite" aria-label="Recherche" className="text-sm text-muted">
        {summary(state)}
      </p>
      {state.status === 'ready' && state.driveNotice !== null && (
        <DriveNoticeBanner notice={state.driveNotice} />
      )}
      {state.status === 'ready' && state.hits.length > 0 && (
        <>
          {/* Spec 007 (QP2): the order is the fusion's, not the proximity's (FR-10). */}
          <ol aria-label="Résultats de la recherche" className="space-y-3">
            {state.hits.map((hit) => (
              <Hit key={hit.chunk_id} hit={hit} />
            ))}
          </ol>
        </>
      )}
    </section>
  )
}

function summary(state: SearchState): string {
  switch (state.status) {
    case 'idle':
    case 'error':
      return ''
    case 'loading':
      return 'Recherche en cours…'
    case 'ready':
      if (state.hits.length === 0) return 'Aucun passage ne correspond à votre recherche.'
      return state.hits.length === 1 ? '1 passage trouvé.' : `${state.hits.length} passages trouvés.`
  }
}

function Hit({ hit }: { hit: SearchHit }) {
  const address = formatPassageSource(hit)
  return (
    <li className="space-y-1 rounded-lg border border-line p-3">
      <p className="flex flex-wrap gap-2 text-sm">
        <span className="font-medium">{`Résultat ${hit.rank}`}</span>
        {/* Untrusted (FR-19, FR-59): React text only. */}
        <span className="break-all">{hit.document_name}</span>
      </p>
      {address !== '' && <p className="text-xs break-words text-muted">{address}</p>}
      <p className="text-xs text-muted">{`Proximité de sens : ${SCORE.format(hit.score)}`}</p>
      {passageParts(hit.text).map((part, n) =>
        'text' in part ? (
          <p key={n} className="text-sm whitespace-pre-wrap">
            {part.text}
          </p>
        ) : (
          <SheetRows key={n} {...part} className="-mx-1" />
        ),
      )}
    </li>
  )
}
