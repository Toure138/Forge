/**
 * Google Drive as shown in the UI (spec 006): French labels of the contract's closed lists, and
 * the only link ever built from a Drive datum. The Records are exhaustive over the contract's
 * types (`api.ts`); the longer messages live in `lib/errors.ts`. Names and paths come from Google
 * (untrusted, FR-63): render them as React text only.
 */
import type {
  DriveConnectionState,
  DriveFile,
  DriveId,
  DriveLimit,
  DriveMountStatus,
  DriveSkipReason,
  DriveSuspensionReason,
  ResultExportKind,
  SearchHit,
} from './api'
import { DOCUMENT_STATUS_LABELS, formatAddress } from './knowledgeBases'

/** FR-8. */
export const CONNECTION_STATE_LABELS: Readonly<Record<DriveConnectionState, string>> = {
  connected: 'Connecté',
  reconnect_required: 'À renouveler',
  not_connected: 'Non connecté',
}

/** The codes (of a refusal or of a notice) that « Mon Drive » solves: connect, or renew. */
export function isConnectionProblem(code: string): boolean {
  return code === 'drive_not_connected' || code === 'drive_reconnect_required'
}

/** FR-24. */
export const MOUNT_STATUS_LABELS: Readonly<Record<DriveMountStatus, string>> = {
  syncing: 'Synchronisation en cours',
  up_to_date: 'À jour',
  delayed: 'Retardé',
  suspended: 'Suspendu',
}

/** FR-17: in a few words; what to do about it is in `SUSPENSION_MESSAGES`. */
export const SUSPENSION_LABELS: Readonly<Record<DriveSuspensionReason, string>> = {
  holder_connection_unusable: 'connexion Drive du titulaire inutilisable',
  holder_not_editor: 'titulaire sans droit de dépôt sur la base',
  holder_left_organization: "titulaire absent de l'organisation ou devenu Invité",
  holder_lost_folder_access: 'titulaire sans accès au dossier',
}

/** FR-30: what is left out beyond the limits of a mounted folder. */
export const LIMIT_LABELS: Readonly<Record<DriveLimit, string>> = {
  files: 'Ce dossier contient trop de fichiers : une partie seulement est prise en compte.',
  depth:
    'Ce dossier contient trop de niveaux de sous-dossiers : les plus profonds ne sont pas pris en compte.',
}

/** FR-25. */
export const SKIP_REASON_LABELS: Readonly<Record<DriveSkipReason, string>> = {
  unsupported_format: 'format non pris en charge',
  file_type_mismatch: "contenu différent de l'extension",
  file_too_large: 'trop volumineux',
  export_failed: 'conversion refusée par Google',
}

export const FILE_STATUS_LABELS: Readonly<Record<DriveFile['status'], string>> = {
  ...DOCUMENT_STATUS_LABELS,
  ignored: 'Ignoré',
}

/** « Contrats partagés › Archives »: the folders of a file, from the mounted one. */
export function formatDrivePath(path: readonly string[]): string {
  return path.join(' › ')
}

/**
 * Where a passage is (FR-52): for a Drive document, its path in the mounted folder first, then the
 * address of the spec 004 (« Contrats partagés › Archives · Article 9 › page 4 »).
 */
export function formatPassageSource({
  drive_path: path,
  address,
}: Pick<SearchHit, 'drive_path' | 'address'>): string {
  return [path === null ? '' : formatDrivePath(path), formatAddress(address)]
    .filter((part) => part !== '')
    .join(' · ')
}

const DRIVE_ID = /^[A-Za-z0-9_-]{10,128}$/

/** The pattern of `DriveId`, checked here again whatever the server answered (P13). */
export function isDriveId(value: unknown): value is DriveId {
  return typeof value === 'string' && DRIVE_ID.test(value)
}

/**
 * « Open in Drive » (FR-49, ADR-0007): the fixed address of Drive and a validated identifier, its
 * only variable part. Null, so no link at all, for anything that is not an identifier.
 */
export function driveOpenUrl(id: string): URL | null {
  if (!isDriveId(id)) return null
  const url = new URL('https://drive.google.com/open')
  url.searchParams.set('id', id)
  return url
}

/** Where Google puts a file of each kind (spec 022). */
const EXPORT_PATHS = { document: 'document', spreadsheet: 'spreadsheets' } as const
const EXPORT_ADDRESS = /^https:\/\/docs\.google\.com\/(document|spreadsheets)\/d\/([^/?#]+)(?:\/edit)?(?:[?#].*)?$/

/**
 * « Ouvrir dans Google Docs / Sheets » (spec 022, FR-5): the address of the file just created,
 * built again from the fixed address of Google and a validated identifier, for the kind that was
 * asked. Anything else (another host, another kind, an identifier out of the pattern) gives no link.
 */
export function exportFileUrl(url: string, kind: ResultExportKind): URL | null {
  const match = EXPORT_ADDRESS.exec(url)
  if (match === null || match[1] !== EXPORT_PATHS[kind] || !isDriveId(match[2])) return null
  return new URL(`https://docs.google.com/${match[1]}/d/${match[2]}/edit`)
}

const FOLDER_PATH = /^\/drive\/(?:u\/\d+\/)?folders\/([^/]+)\/?$/

/**
 * The folder identifier of a pasted text: the identifier itself, or the link of a folder in
 * Google Drive. Only what matches `DriveId` ever comes out; the rest of the text is dropped.
 */
export function parseFolderInput(text: string): DriveId | null {
  const trimmed = text.trim()
  if (isDriveId(trimmed)) return trimmed
  let url: URL
  try {
    url = new URL(trimmed)
  } catch {
    return null
  }
  if (url.origin !== 'https://drive.google.com') return null
  const id =
    url.pathname === '/open' ? url.searchParams.get('id') : FOLDER_PATH.exec(url.pathname)?.[1]
  return id !== undefined && id !== null && isDriveId(id) ? id : null
}
