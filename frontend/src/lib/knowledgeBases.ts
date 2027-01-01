/**
 * Knowledge bases as shown in the UI (spec 004): French labels of the contract's closed lists, the
 * accepted formats (FR-15) and the readable address of a passage (FR-44, R3). The Records are
 * exhaustive over the contract's types (`api.ts`, mirror of backend/app/schemas): `tsc` refuses a
 * missing value. The longer messages of the refusals and errors live in `lib/errors.ts`.
 */
import type {
  DocumentErrorReason,
  DocumentStatus,
  KnowledgeBaseLevel,
  KnowledgeBaseRole,
  LocationKind,
  MediaType,
  PassageAddress,
  RagOutcome,
} from './api'

/** Same bounds as `KnowledgeBaseCreate.name` (backend, after stripping spaces). */
export const KNOWLEDGE_BASE_NAME_MAX = 100

/** FR-55: « standard » or « confidentiel ». */
export const LEVEL_LABELS: Readonly<Record<KnowledgeBaseLevel, string>> = {
  standard: 'Standard',
  confidential: 'Confidentiel',
}

/** FR-5. Shown only: an action is offered from the base's `permissions`, never from a role. */
export const KB_ROLE_LABELS: Readonly<Record<KnowledgeBaseRole, string>> = {
  owner: 'Propriétaire de base',
  editor: 'Éditeur',
  reader: 'Lecteur',
}

/** FR-28. */
export const DOCUMENT_STATUS_LABELS: Readonly<Record<DocumentStatus, string>> = {
  pending: 'En attente',
  processing: 'En cours',
  indexed: 'Prêt',
  error: 'En erreur',
}

/** FR-28: the reason of an `error` status, never a technical detail. */
export const ERROR_REASON_LABELS: Readonly<Record<DocumentErrorReason, string>> = {
  password_protected: 'Fichier protégé par mot de passe',
  unreadable: 'Fichier illisible ou corrompu',
  no_text: 'Aucun texte exploitable',
  too_long: 'Document trop long',
  dangerous_content: 'Contenu dangereux',
  timeout: 'Délai dépassé',
  internal_error: 'Erreur interne',
}

/** The outcome of a RAG answer (FR-43, FR-45, FR-48). */
export const OUTCOME_LABELS: Readonly<Record<RagOutcome, string>> = {
  answered: 'Réponse avec sources',
  not_found: 'Information introuvable dans les documents',
  no_source: 'Aucune source vérifiable',
  no_documents: 'Aucun document indexé',
  unsourced: 'Réponse sans source',
  acted: 'Action sur une page',
}

export const MEDIA_TYPE_LABELS: Readonly<Record<MediaType, string>> = {
  pdf: 'PDF',
  docx: 'Word (DOCX)',
  pptx: 'PowerPoint (PPTX)',
  xlsx: 'Excel (XLSX)',
  png: 'Image PNG',
  jpeg: 'Image JPEG',
  tiff: 'Image TIFF',
  txt: 'Texte brut',
  md: 'Markdown',
  csv: 'CSV',
  html: 'HTML',
}

/**
 * FR-15: the extensions of each accepted format, lower-case (mirror of `EXTENSIONS` in
 * backend/app/services/file_checks.py). ZIP archives, old binary Office formats (.doc, .xls,
 * .ppt) and SVG images are not accepted (Q1, R1). The server checks again, and the real type too.
 */
export const ACCEPTED_EXTENSIONS: Readonly<Record<MediaType, readonly string[]>> = {
  pdf: ['.pdf'],
  docx: ['.docx'],
  pptx: ['.pptx'],
  xlsx: ['.xlsx'],
  png: ['.png'],
  jpeg: ['.jpg', '.jpeg'],
  tiff: ['.tif', '.tiff'],
  txt: ['.txt'],
  md: ['.md', '.markdown'],
  csv: ['.csv'],
  html: ['.html', '.htm'],
}

const EXTENSIONS: ReadonlySet<string> = new Set(Object.values(ACCEPTED_EXTENSIONS).flat())

/** The `accept` attribute of the file picker. */
export const ACCEPT_ATTRIBUTE = [...EXTENSIONS].join(',')

/**
 * Whether the extension of `name` is accepted, whatever its case (same rule as the server: the
 * text from the last dot, a leading dot being no extension). Only a hint before sending.
 */
export function isAcceptedFileName(name: string): boolean {
  const dot = name.lastIndexOf('.')
  return dot > 0 && EXTENSIONS.has(name.slice(dot).toLowerCase())
}

const LOCATION_WORDS: Readonly<Record<Exclude<LocationKind, 'none'>, [string, string]>> = {
  page: ['page', 'pages'],
  slide: ['diapositive', 'diapositives'],
  sheet: ['feuille', 'feuilles'],
}

/**
 * The readable address of a passage (FR-44, R3): its headings path (« Contrat › Article 9 »),
 * then its page, slide or sheet (« page 4 », « pages 4 à 5 », « diapositive 3 », « feuille 2 »).
 * DOCX, text formats and HTML have no pages: the headings path alone. "" when there is nothing to
 * say. The titles come from the documents (untrusted): render the result as React text only.
 */
export function formatAddress(address: PassageAddress): string {
  const parts = address.heading_path.filter((title) => title.trim() !== '')
  const { location_kind: kind, page_start: start, page_end: end } = address
  if (kind !== 'none' && start !== null && end !== null) {
    const [one, many] = LOCATION_WORDS[kind]
    parts.push(start === end ? `${one} ${start}` : `${many} ${start} à ${end}`)
  }
  return parts.join(' › ')
}
