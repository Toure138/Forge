import { useId, useRef, useState } from 'react'
import type { DriveMount, DriveMountCounts, KnowledgeBasePermission } from '../../lib/api'
import { LIMIT_LABELS, MOUNT_STATUS_LABELS, SKIP_REASON_LABELS } from '../../lib/drive'
import { SUSPENSION_MESSAGES, messageFor } from '../../lib/errors'
import { formatCalendarDate, formatDateTime } from '../../lib/format'
import { ConfirmDialog } from '../drive/ConfirmDialog'
import { DriveErrorAlert } from '../drive/DriveErrorAlert'
import { DriveFilesList } from './DriveFilesList'
import { MountFolderDialog } from './MountFolderDialog'
import { type DriveMountNotice, useDriveMounts } from './useDriveMounts'

interface Props {
  orgId: string
  kbId: string
  /** Mine in this base (`KnowledgeBaseDetail.permissions`): never a role. */
  permissions: KnowledgeBasePermission[]
}

const button = 'rounded border border-slate-300 px-2 py-1 text-sm disabled:opacity-50'

const NOTICES: Readonly<Record<DriveMountNotice, string>> = {
  sync_requested: 'Synchronisation demandée.',
  sync_already_pending: 'Une synchronisation est déjà demandée ou en cours.',
  taken_over: 'Vous êtes maintenant titulaire de ce branchement.',
  mounted: 'Le dossier est branché.',
  unmounted: 'Le dossier est débranché.',
}

/**
 * The Drive folders of a base (FR-60, FR-24): for every member, the name of the folder, its
 * holder, status, last synchronization and counters; a suspended one says why, and when it will be
 * deleted. The actions come with `kb:write` only. Names come from Drive (untrusted, FR-63): React
 * text only, never markup, a link nor an image.
 */
export function DriveMountsSection({ orgId, kbId, permissions }: Props) {
  const drive = useDriveMounts(orgId, kbId)
  const { state, busy, actionError, notice } = drive
  const canWrite = permissions.includes('kb:write')
  const [mounting, setMounting] = useState(false)
  const headingId = useId()
  const headingRef = useRef<HTMLHeadingElement>(null)
  const mountRef = useRef<HTMLButtonElement>(null)

  return (
    <section aria-labelledby={headingId} className="space-y-3">
      <h3
        id={headingId}
        ref={headingRef}
        tabIndex={-1}
        className="font-semibold focus:outline-none"
      >
        Dossiers Drive
      </h3>
      {actionError !== null && <DriveErrorAlert error={actionError} />}
      {notice !== null && (
        <p role="status" className="text-sm text-green-700">
          {NOTICES[notice]}
        </p>
      )}
      {state.status === 'loading' && (
        <p className="text-sm text-slate-500">Chargement des dossiers Drive…</p>
      )}
      {state.status === 'error' && <DriveErrorAlert error={state.error} />}
      {state.status === 'ready' && (
        <>
          {canWrite &&
            (state.list.mounts.length < state.list.max_mounts ? (
              <button
                ref={mountRef}
                type="button"
                aria-expanded={mounting}
                onClick={() => setMounting(true)}
                className={button}
              >
                Brancher un dossier
              </button>
            ) : (
              <p className="text-sm text-slate-600">{messageFor('drive_mount_limit')}</p>
            ))}
          {canWrite && mounting && (
            <MountFolderDialog
              onMount={drive.mountFolder}
              onClose={() => {
                setMounting(false)
                // The button is gone when the last place was just taken.
                const target = mountRef.current ?? headingRef.current
                target?.focus()
              }}
            />
          )}
          {state.stale && (
            <p role="alert" className="text-sm text-amber-700">
              L'état des dossiers ne peut pas être mis à jour pour le moment. Nouvel essai dans
              quelques secondes.
            </p>
          )}
          {state.list.mounts.length === 0 ? (
            <p className="text-sm text-slate-500">Aucun dossier branché.</p>
          ) : (
            <ul aria-labelledby={headingId} className="space-y-3">
              {state.list.mounts.map((mount) => (
                <Mount
                  key={mount.id}
                  orgId={orgId}
                  kbId={kbId}
                  mount={mount}
                  canWrite={canWrite}
                  busy={busy}
                  onSync={() => void drive.sync(mount.id)}
                  onTakeOver={() => void drive.takeOver(mount.id)}
                  onUnmount={() => {
                    headingRef.current?.focus()
                    void drive.unmount(mount.id)
                  }}
                />
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  )
}

function Mount({
  orgId,
  kbId,
  mount,
  canWrite,
  busy,
  onSync,
  onTakeOver,
  onUnmount,
}: {
  orgId: string
  kbId: string
  mount: DriveMount
  canWrite: boolean
  busy: boolean
  onSync: () => void
  onTakeOver: () => void
  onUnmount: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  // Each page of files is checked live in Drive (FR-61): asked only when it is opened.
  const [showFiles, setShowFiles] = useState(false)
  const unmountRef = useRef<HTMLButtonElement>(null)
  const headingId = useId()
  const filesId = useId()
  const { folder_name: name, counts } = mount
  const suspended = mount.status === 'suspended'

  return (
    <li
      aria-labelledby={headingId}
      className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm"
    >
      {/* Untrusted (FR-63): React text only. */}
      <h4 id={headingId} className="font-medium break-all">
        {name}
      </h4>
      <p className="text-slate-600">{`Titulaire : ${mount.holder.name}`}</p>
      <p aria-live="polite" className={suspended ? 'font-medium text-amber-800' : undefined}>
        {`Statut : ${MOUNT_STATUS_LABELS[mount.status]}`}
      </p>
      {suspended && mount.suspension_reason !== null && (
        <p className="text-amber-800">{SUSPENSION_MESSAGES[mount.suspension_reason]}</p>
      )}
      {suspended && mount.purge_on !== null && (
        <p className="text-amber-800">
          {`Sans reprise, ce branchement et ses documents seront supprimés le ${formatCalendarDate(mount.purge_on)}.`}
        </p>
      )}
      {mount.retry_at !== null && (
        <p className="text-slate-600">
          {`Google Drive n'a pas répondu comme prévu. Nouvel essai prévu le ${formatDateTime(mount.retry_at)}.`}
        </p>
      )}
      <p className="text-slate-600">
        {mount.last_success_at === null
          ? 'Jamais synchronisé'
          : `Dernière synchronisation réussie : ${formatDateTime(mount.last_success_at)}`}
      </p>
      <p className="text-slate-600">{countsText(counts)}</p>
      {mount.limit_reached !== null && (
        <p className="text-amber-800">{LIMIT_LABELS[mount.limit_reached]}</p>
      )}
      <button
        type="button"
        aria-expanded={showFiles}
        aria-controls={showFiles ? filesId : undefined}
        aria-label={`${showFiles ? 'Fermer' : 'Voir'} les fichiers de ${name}`}
        onClick={() => setShowFiles((shown) => !shown)}
        className={button}
      >
        {showFiles ? 'Fermer les fichiers' : 'Voir les fichiers'}
      </button>
      {showFiles && (
        <div id={filesId}>
          <DriveFilesList
            orgId={orgId}
            kbId={kbId}
            mountId={mount.id}
            folderName={name}
            version={`${mount.last_success_at}:${counts.indexed}:${counts.pending}:${counts.error}`}
            canWrite={canWrite}
          />
        </div>
      )}
      {canWrite && (
        <div className="flex flex-wrap gap-2">
          {suspended ? (
            <button
              type="button"
              disabled={busy}
              onClick={onTakeOver}
              aria-label={`Reprendre ${name}`}
              className={button}
            >
              Reprendre
            </button>
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={onSync}
              aria-label={`Resynchroniser ${name}`}
              className={button}
            >
              Resynchroniser
            </button>
          )}
          <button
            ref={unmountRef}
            type="button"
            disabled={busy}
            onClick={() => setConfirming(true)}
            aria-label={`Débrancher ${name}`}
            className="rounded border border-red-300 px-2 py-1 text-sm text-red-700 disabled:opacity-50"
          >
            Débrancher
          </button>
        </div>
      )}
      {confirming && (
        <ConfirmDialog
          label={`Débrancher ${name}`}
          confirmLabel="Confirmer le débranchement"
          busy={busy}
          onConfirm={() => {
            setConfirming(false)
            onUnmount()
          }}
          onCancel={() => {
            setConfirming(false)
            unmountRef.current?.focus()
          }}
        >
          {`Les documents venus de ce dossier seront supprimés définitivement de cette base : « ${name} ». Rien n'est modifié dans Drive.`}
        </ConfirmDialog>
      )}
    </li>
  )
}

/** « Indexés : 4 · En attente : 0 · En erreur : 0 · Ignorés : 2 (trop volumineux : 2) » (FR-24). */
function countsText({ indexed, pending, error, ignored }: DriveMountCounts): string {
  let total = 0
  const reasons: string[] = []
  for (const reason of Object.keys(SKIP_REASON_LABELS) as (keyof typeof SKIP_REASON_LABELS)[]) {
    const count = ignored[reason] ?? 0
    total += count
    if (count > 0) reasons.push(`${SKIP_REASON_LABELS[reason]} : ${count}`)
  }
  const detail = reasons.length === 0 ? '' : ` (${reasons.join(', ')})`
  return `Indexés : ${indexed} · En attente : ${pending} · En erreur : ${error} · Ignorés : ${total}${detail}`
}
