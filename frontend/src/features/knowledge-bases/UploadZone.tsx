import { type DragEvent, useId, useState } from 'react'
import { ACCEPT_ATTRIBUTE } from '../../lib/knowledgeBases'
import { useLeaveGuard } from '../../lib/leaveGuard'
import { MoreAbout } from '../layout/MoreAbout'
import {
  type UploadResult,
  type UploadStatus,
  entriesOf,
  fromFileList,
  useUpload,
  walkEntries,
} from './useUpload'

interface Props {
  orgId: string
  kbId: string
  /** Called once an upload is over with at least one document created (the list reads again). */
  onUploaded: () => void
}

const STATUS_TEXT: Readonly<Record<Exclude<UploadStatus, 'refused'>, string>> = {
  queued: "en attente d'envoi.",
  sending: 'envoi en cours…',
  uploaded: 'déposé, en attente de lecture.',
}

const picker =
  'block text-sm text-slate-600 file:mr-3 file:rounded file:border file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:text-slate-800 disabled:opacity-50'

/**
 * Upload of files and folders (FR-14, FR-69, NFR Accessibilité): drag and drop of files AND
 * folders (walked recursively), doubled by a file picker and a folder picker (`webkitdirectory`),
 * both native controls usable with the keyboard. The result of each file is announced politely.
 * While files are on their way, leaving is guarded (`useLeaveGuard`, T083).
 */
export function UploadZone({ orgId, kbId, onUploaded }: Props) {
  const { state, upload } = useUpload(orgId, kbId, onUploaded)
  const [over, setOver] = useState(false)
  const filesId = useId()
  const folderId = useId()
  const running = state.status === 'running'
  // T083: leaving now would cancel the files not sent yet (native warning, in-app confirmation).
  useLeaveGuard(running)

  const onDragOver = (e: DragEvent) => {
    e.preventDefault()
    if (!running) setOver(true)
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    if (running) return
    // Taken now: the browser empties the list once the event is over.
    const entries = entriesOf(e.dataTransfer)
    if (entries === null) {
      void upload(fromFileList(e.dataTransfer.files))
      return
    }
    void walkEntries(entries).then(upload)
  }

  return (
    <section className="space-y-3">
      <h3 className="font-semibold">Déposer des documents</h3>
      <div
        role="region"
        aria-label="Zone de dépôt"
        onDragOver={onDragOver}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        className={`space-y-3 rounded-lg border-2 border-dashed p-4 ${
          over ? 'border-action bg-control' : 'border-slate-300'
        }`}
      >
        <p className="text-sm text-slate-600">
          Glissez-déposez des fichiers ou des dossiers.
        </p>
        <div className="flex flex-wrap gap-6">
          <div className="flex flex-col gap-1">
            <label htmlFor={filesId} className="text-sm font-medium">
              Choisir des fichiers
            </label>
            <input
              id={filesId}
              type="file"
              multiple
              accept={ACCEPT_ATTRIBUTE}
              disabled={running}
              onChange={(e) => {
                const input = e.currentTarget
                if (input.files !== null) void upload(fromFileList(input.files))
                input.value = ''
              }}
              className={picker}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={folderId} className="text-sm font-medium">
              Choisir un dossier
            </label>
            <input
              id={folderId}
              type="file"
              multiple
              // Not in React's types: the attribute, which browsers reflect as `webkitdirectory`.
              ref={(el) => el?.setAttribute('webkitdirectory', '')}
              disabled={running}
              onChange={(e) => {
                const input = e.currentTarget
                if (input.files !== null) void upload(fromFileList(input.files))
                input.value = ''
              }}
              className={picker}
            />
          </div>
        </div>
        <MoreAbout about="le dépôt" label="Formats acceptés">
          <p>
            PDF, DOCX, PPTX, XLSX, images PNG, JPEG ou TIFF, texte, Markdown, CSV et HTML ; 500
            fichiers au plus par dépôt.
          </p>
        </MoreAbout>
      </div>
      {state.status === 'refused' && (
        <p role="alert" className="text-sm text-red-600">
          {state.message}
        </p>
      )}
      {(state.status === 'running' || state.status === 'done') && (
        <Results results={state.results} done={state.status === 'done'} />
      )}
    </section>
  )
}

function Results({ results, done }: { results: UploadResult[]; done: boolean }) {
  const uploaded = results.filter((r) => r.status === 'uploaded').length
  const refused = results.filter((r) => r.status === 'refused').length
  return (
    <div className="space-y-2">
      {done && (
        <p role="status" aria-label="Bilan du dépôt" className="text-sm font-medium">
          {summary(uploaded, refused)}
        </p>
      )}
      <ul aria-label="Résultat du dépôt" aria-live="polite" className="space-y-0.5 text-sm">
        {results.map((result) => (
          <li
            key={result.key}
            className={result.status === 'refused' ? 'text-red-700' : 'text-slate-700'}
          >
            {/* The path comes from the user's disk (untrusted): React text only. */}
            {result.status === 'refused'
              ? `${result.path} : refusé. ${result.reason ?? ''}`
              : `${result.path} : ${STATUS_TEXT[result.status]}`}
          </li>
        ))}
      </ul>
    </div>
  )
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`
}

function summary(uploaded: number, refused: number): string {
  if (uploaded === 0) return `${plural(refused, 'fichier refusé', 'fichiers refusés')}.`
  const sent = plural(uploaded, 'fichier déposé', 'fichiers déposés')
  return refused === 0 ? `${sent}.` : `${sent}, ${plural(refused, 'refusé', 'refusés')}.`
}
