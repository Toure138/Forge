import type { DriveFile, DriveNotice } from '../../lib/api'
import { FILE_STATUS_LABELS, formatDrivePath, isConnectionProblem } from '../../lib/drive'
import { SKIP_REASON_MESSAGES, messageFor } from '../../lib/errors'
import { ERROR_REASON_LABELS } from '../../lib/knowledgeBases'
import { OpenInDrive } from '../drive/OpenInDrive'
import { OpenMyDriveButton } from '../drive/OpenMyDriveButton'
import { MoreAbout } from '../layout/MoreAbout'
import { useDriveFiles } from './useDriveFiles'

interface Props {
  orgId: string
  kbId: string
  mountId: string
  /** Untrusted (FR-63): React text only. */
  folderName: string
  /** Changes with the mount: the page shown is read again. */
  version: string
  /** `kb:write`: how to remove a file of Drive is explained (FR-15). */
  canWrite: boolean
}

const cell = 'px-3 py-2 text-left align-top'
const button = 'rounded border border-slate-300 px-2 py-1 text-sm disabled:opacity-50'

/**
 * The files of a mounted folder that I can open in Drive now (FR-61): name, path, status and « open
 * in Drive ». The rule of what appears is said to everyone, always: nothing here ever tells that
 * a file was left out (FR-42), an empty page included. No deletion (FR-15). Names and paths come
 * from Drive (untrusted, FR-63): React text only.
 */
export function DriveFilesList({
  orgId,
  kbId,
  mountId,
  folderName,
  version,
  canWrite,
}: Props) {
  const { state, next, previous } = useDriveFiles(orgId, kbId, mountId, version)

  return (
    <div className="space-y-2">
      <MoreAbout about="les fichiers du dossier">
        <p>Seuls les fichiers que vous pouvez ouvrir dans Drive apparaissent ici.</p>
        {canWrite && (
          <p>
            Pour retirer un fichier de la base, retirez-le du dossier dans Drive puis
            resynchronisez, ou débranchez le dossier.
          </p>
        )}
      </MoreAbout>
      {state.status === 'loading' && <p className="text-slate-500">Chargement des fichiers…</p>}
      {state.status === 'error' && (
        <p role="alert" className="text-red-600">
          {messageFor(state.code)}
        </p>
      )}
      {state.status === 'ready' && state.page.drive_notice !== null && (
        <NoConnection notice={state.page.drive_notice} />
      )}
      {state.status === 'ready' &&
        state.page.drive_notice === null &&
        state.page.files.length === 0 && (
          <p className="text-slate-500">Aucun fichier à afficher ici.</p>
        )}
      {state.status === 'ready' && state.page.files.length > 0 && (
        <div className="overflow-x-auto">
          <table aria-label={`Fichiers de ${folderName}`} className="w-full">
            <thead className="border-b border-slate-200 text-slate-500">
              <tr>
                <th className={cell}>Nom</th>
                <th className={cell}>Chemin</th>
                <th className={cell}>Statut</th>
                <th className={cell}>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {state.page.files.map((file) => (
                <tr key={file.item_id} className="border-b border-slate-100">
                  <td className={`${cell} break-all`}>{file.name}</td>
                  <td className={`${cell} break-all`}>{formatDrivePath(file.path)}</td>
                  <td className={cell}>
                    <FileStatus file={file} />
                  </td>
                  <td className={cell}>
                    {file.document_id !== null && (
                      <OpenInDrive
                        orgId={orgId}
                        kbId={kbId}
                        documentId={file.document_id}
                        name={file.name}
                      />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(previous !== null || next !== null) && (
        <div className="flex gap-2">
          <button
            type="button"
            disabled={previous === null}
            onClick={previous ?? undefined}
            className={button}
          >
            Fichiers précédents
          </button>
          <button
            type="button"
            disabled={next === null}
            onClick={next ?? undefined}
            className={button}
          >
            Fichiers suivants
          </button>
        </div>
      )}
    </div>
  )
}

/** Without a usable connection, no name at all: why, and where to connect. */
function NoConnection({ notice }: { notice: DriveNotice }) {
  return (
    <div className="space-y-1">
      <p role="status" className="text-amber-800">
        {messageFor(notice)}
      </p>
      {isConnectionProblem(notice) && <OpenMyDriveButton />}
    </div>
  )
}

function FileStatus({ file }: { file: DriveFile }) {
  const reason =
    file.skip_reason !== null
      ? SKIP_REASON_MESSAGES[file.skip_reason]
      : file.error_reason !== null
        ? ERROR_REASON_LABELS[file.error_reason]
        : null
  return (
    <>
      <span className={file.status === 'error' ? 'font-medium text-red-700' : undefined}>
        {FILE_STATUS_LABELS[file.status]}
      </span>
      {reason !== null && <span className="block text-slate-600">{reason}</span>}
    </>
  )
}
