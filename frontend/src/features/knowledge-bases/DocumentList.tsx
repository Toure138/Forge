import { useState } from 'react'
import type {
  Document,
  DocumentPage,
  DocumentStatus,
  KnowledgeBasePermission,
} from '../../lib/api'
import { PROCESSING_ERROR_MESSAGES, messageFor } from '../../lib/errors'
import { intoView } from '../layout/intoView'
import { formatBytes, formatDateTime } from '../../lib/format'
import { DOCUMENT_STATUS_LABELS, MEDIA_TYPE_LABELS } from '../../lib/knowledgeBases'
import { Icon } from '../layout/Icon'
import { useDocuments } from './useDocuments'
import { BADGE, CONFIRM_DANGER, SMALL_BUTTON } from '../agents/styles'

interface Props {
  orgId: string
  kbId: string
  /** Mine in this base (`KnowledgeBaseDetail.permissions`): never a role. */
  permissions: KnowledgeBasePermission[]
  /** Changed by the parent after an upload: the newest page is read again. */
  refreshToken?: number
}

const cell = 'px-3 py-2.5 text-left align-middle'
/** On a phone, the name, the status and the actions only. */
const wideCell = `${cell} max-split:hidden`

/** Order of the counts: done first, then what is still coming, then the failures. */
const COUNT_ORDER: readonly DocumentStatus[] = ['indexed', 'processing', 'pending', 'error']

/**
 * The documents of a base (FR-28, FR-34, FR-69): name, type, size, status and the reason of an
 * error, newest first, page by page, refreshed without any action while some are being read.
 * Names come from the users' files (untrusted, AC-27, AC-75): React text only, never markup, a
 * link nor an image. Deletion (`kb:write`) asks for a confirmation.
 */
export function DocumentList({ orgId, kbId, permissions, refreshToken = 0 }: Props) {
  const { state, busy, actionError, older, newer, remove, download } = useDocuments(
    orgId,
    kbId,
    refreshToken,
  )
  const canDelete = permissions.includes('kb:write')

  return (
    <section className="space-y-3">
      <h3 className="font-semibold">Documents</h3>
      {actionError !== null && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(actionError)}
        </p>
      )}
      {state.status === 'loading' && (
        <p className="text-sm text-muted">Chargement des documents…</p>
      )}
      {state.status === 'error' && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(state.code)}
        </p>
      )}
      {state.status === 'ready' && (
        <>
          <Counts page={state.page} />
          {state.refreshError !== null && (
            <p role="alert" className="text-sm text-warn">
              Les statuts ne peuvent pas être mis à jour pour le moment. Nouvel essai dans quelques
              secondes.
            </p>
          )}
          {state.page.items.length === 0 ? (
            <p className="text-sm text-muted">Aucun document dans cette base.</p>
          ) : (
            <div className="overflow-x-auto">
              <table aria-label="Documents" className="w-full text-sm">
                <thead className="border-b border-line text-muted">
                  <tr>
                    <th className={cell}>Nom</th>
                    <th className={wideCell}>Type</th>
                    <th className={wideCell}>Taille</th>
                    <th className={cell}>Statut</th>
                    <th className={wideCell}>Ajouté le</th>
                    {canDelete && (
                      <th className={cell}>
                        <span className="sr-only">Actions</span>
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {state.page.items.map((document) => (
                    <DocumentRow
                      key={document.id}
                      document={document}
                      canDelete={canDelete}
                      busy={busy}
                      onDelete={() => void remove(document.id)}
                      onDownload={() => void download(document)}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {(state.page.next_before !== null || state.newer.length > 0) && (
            <div className="flex gap-2">
              <button
                type="button"
                disabled={state.newer.length === 0}
                onClick={newer}
                className={SMALL_BUTTON}
              >
                Documents plus récents
              </button>
              <button
                type="button"
                disabled={state.page.next_before === null}
                onClick={older}
                className={SMALL_BUTTON}
              >
                Documents plus anciens
              </button>
            </div>
          )}
        </>
      )}
    </section>
  )
}

/** The counts of the whole base, announced politely when a status changes (screen readers). */
function Counts({ page }: { page: DocumentPage }) {
  const total = COUNT_ORDER.reduce((sum, status) => sum + page.counts[status], 0)
  const parts = COUNT_ORDER.filter((status) => page.counts[status] > 0).map(
    (status) => `${DOCUMENT_STATUS_LABELS[status]} : ${page.counts[status]}`,
  )
  if (total === 0) return null
  return (
    <p
      role="status"
      aria-live="polite"
      aria-label="Statuts des documents"
      className="text-sm text-muted"
    >
      {[total === 1 ? '1 document' : `${total} documents`, ...parts].join(' · ')}
    </p>
  )
}

const STATUS_COLOURS: Readonly<Record<DocumentStatus, string>> = {
  indexed: 'text-ok',
  processing: 'text-warn',
  pending: 'text-muted',
  error: 'text-danger',
}

function DocumentRow({
  document,
  canDelete,
  busy,
  onDelete,
  onDownload,
}: {
  document: Document
  canDelete: boolean
  busy: boolean
  onDelete: () => void
  onDownload: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  const { name } = document

  return (
    <>
    <tr className={confirming ? '' : 'border-b border-line'}>
      {/* Untrusted (FR-19): plain React text, never a path nor markup. */}
      <td className={`${cell} min-w-40 font-medium break-words`}>
        {document.status === 'indexed' ? (
          <button
            type="button"
            onClick={onDownload}
            aria-label={`Télécharger ${name}`}
            title="Télécharger"
            className="min-h-9 cursor-pointer text-left underline-offset-4 wrap-anywhere hover:underline"
          >
            {name}
          </button>
        ) : (
          name
        )}
      </td>
      <td className={`${wideCell} text-muted`}>{MEDIA_TYPE_LABELS[document.media_type]}</td>
      <td className={`${wideCell} whitespace-nowrap text-muted`}>{formatBytes(document.size_bytes)}</td>
      <td className={cell}>
        <span className={`${BADGE} ${STATUS_COLOURS[document.status]}`}>
          {DOCUMENT_STATUS_LABELS[document.status]}
        </span>
        {document.status === 'error' && document.error_reason !== null && (
          <span className="mt-1 block text-pretty text-muted">
            {PROCESSING_ERROR_MESSAGES[document.error_reason]}
          </span>
        )}
      </td>
      <td className={`${wideCell} whitespace-nowrap text-muted`}>
        <time dateTime={document.created_at}>{formatDateTime(document.created_at)}</time>
      </td>
      {canDelete && (
        <td className={`${cell} text-right`}>
          <button
            type="button"
            disabled={busy || confirming}
            onClick={() => setConfirming(true)}
            aria-label={`Supprimer ${name}`}
            title="Supprimer"
            className="inline-grid size-9 cursor-pointer place-items-center rounded-full text-muted hover:bg-control hover:text-danger disabled:cursor-default disabled:opacity-50 pointer-coarse:size-11"
          >
            <Icon name="remove" />
          </button>
        </td>
      )}
    </tr>
    {confirming && (
      <tr className="border-b border-line">
        <td colSpan={6} className="p-3">
          <div
            ref={intoView}
            role="alertdialog"
            aria-label={`Supprimer ${name}`}
            className="space-y-3 rounded-lg border border-danger p-4"
          >
            <p>{`Le document « ${name} », son original et ses passages seront supprimés définitivement.`}</p>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setConfirming(false)
                  onDelete()
                }}
                className={CONFIRM_DANGER}
              >
                Confirmer la suppression
              </button>
              <button type="button" onClick={() => setConfirming(false)} className={SMALL_BUTTON}>
                Annuler
              </button>
            </div>
          </div>
        </td>
      </tr>
    )}
    </>
  )
}
