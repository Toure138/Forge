import { useState } from 'react'
import type {
  Document,
  DocumentPage,
  DocumentStatus,
  KnowledgeBasePermission,
} from '../../lib/api'
import { PROCESSING_ERROR_MESSAGES, messageFor } from '../../lib/errors'
import { formatBytes, formatDateTime } from '../../lib/format'
import { DOCUMENT_STATUS_LABELS, MEDIA_TYPE_LABELS } from '../../lib/knowledgeBases'
import { useDocuments } from './useDocuments'

interface Props {
  orgId: string
  kbId: string
  /** Mine in this base (`KnowledgeBaseDetail.permissions`): never a role. */
  permissions: KnowledgeBasePermission[]
  /** Changed by the parent after an upload: the newest page is read again. */
  refreshToken?: number
}

const cell = 'px-3 py-2 text-left align-top'
const button = 'rounded border border-slate-300 px-2 py-1 text-sm disabled:opacity-50'

/** Order of the counts: done first, then what is still coming, then the failures. */
const COUNT_ORDER: readonly DocumentStatus[] = ['indexed', 'processing', 'pending', 'error']

/**
 * The documents of a base (FR-28, FR-34, FR-69): name, type, size, status and the reason of an
 * error, newest first, page by page, refreshed without any action while some are being read.
 * Names come from the users' files (untrusted, AC-27, AC-75): React text only, never markup, a
 * link nor an image. Deletion (`kb:write`) asks for a confirmation.
 */
export function DocumentList({ orgId, kbId, permissions, refreshToken = 0 }: Props) {
  const { state, busy, actionError, older, newer, remove } = useDocuments(
    orgId,
    kbId,
    refreshToken,
  )
  const canDelete = permissions.includes('kb:write')

  return (
    <section className="space-y-3">
      <h3 className="font-semibold">Documents</h3>
      {actionError !== null && (
        <p role="alert" className="text-sm text-red-600">
          {messageFor(actionError)}
        </p>
      )}
      {state.status === 'loading' && (
        <p className="text-sm text-slate-500">Chargement des documents…</p>
      )}
      {state.status === 'error' && (
        <p role="alert" className="text-sm text-red-600">
          {messageFor(state.code)}
        </p>
      )}
      {state.status === 'ready' && (
        <>
          <Counts page={state.page} />
          {state.refreshError !== null && (
            <p role="alert" className="text-sm text-amber-700">
              Les statuts ne peuvent pas être mis à jour pour le moment. Nouvel essai dans quelques
              secondes.
            </p>
          )}
          {state.page.items.length === 0 ? (
            <p className="text-sm text-slate-500">Aucun document dans cette base.</p>
          ) : (
            <div className="overflow-x-auto">
              <table aria-label="Documents" className="w-full text-sm">
                <thead className="border-b border-slate-200 text-slate-500">
                  <tr>
                    <th className={cell}>Nom</th>
                    <th className={cell}>Type</th>
                    <th className={cell}>Taille</th>
                    <th className={cell}>Statut</th>
                    <th className={cell}>Ajouté le</th>
                    <th className={cell}>Origine</th>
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
                className={button}
              >
                Documents plus récents
              </button>
              <button
                type="button"
                disabled={state.page.next_before === null}
                onClick={older}
                className={button}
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

/** Spec 006, FR-61: the documents of Drive are listed under their folder (`DriveFilesList`). */
const SOURCE_LABELS: Readonly<Record<Document['source'], string>> = { upload: 'Déposé' }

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
      className="text-sm text-slate-600"
    >
      {[total === 1 ? '1 document' : `${total} documents`, ...parts].join(' · ')}
    </p>
  )
}

function DocumentRow({
  document,
  canDelete,
  busy,
  onDelete,
}: {
  document: Document
  canDelete: boolean
  busy: boolean
  onDelete: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  const { name } = document

  return (
    <tr className="border-b border-slate-100">
      {/* Untrusted (FR-19): plain React text, never a path nor markup. */}
      <td className={`${cell} break-all`}>{name}</td>
      <td className={cell}>{MEDIA_TYPE_LABELS[document.media_type]}</td>
      <td className={`${cell} whitespace-nowrap`}>{formatBytes(document.size_bytes)}</td>
      <td className={cell}>
        <span className={document.status === 'error' ? 'font-medium text-red-700' : undefined}>
          {DOCUMENT_STATUS_LABELS[document.status]}
        </span>
        {document.status === 'error' && document.error_reason !== null && (
          <span className="block text-slate-600">
            {PROCESSING_ERROR_MESSAGES[document.error_reason]}
          </span>
        )}
      </td>
      <td className={`${cell} whitespace-nowrap`}>
        <time dateTime={document.created_at}>{formatDateTime(document.created_at)}</time>
      </td>
      <td className={cell}>{SOURCE_LABELS[document.source]}</td>
      {canDelete && (
        <td className={cell}>
          {confirming ? (
            <div
              role="alertdialog"
              aria-label={`Supprimer ${name}`}
              className="space-y-2 rounded border border-red-200 bg-red-50 p-2"
            >
              <p>{`Le document « ${name} », son original et ses passages seront supprimés définitivement.`}</p>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setConfirming(false)
                    onDelete()
                  }}
                  className="rounded bg-red-600 px-2 py-1 text-white disabled:opacity-50"
                >
                  Confirmer la suppression
                </button>
                <button type="button" onClick={() => setConfirming(false)} className={button}>
                  Annuler
                </button>
              </div>
            </div>
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={() => setConfirming(true)}
              aria-label={`Supprimer ${name}`}
              className="rounded border border-red-300 px-2 py-1 text-red-700 disabled:opacity-50"
            >
              Supprimer
            </button>
          )}
        </td>
      )}
    </tr>
  )
}
