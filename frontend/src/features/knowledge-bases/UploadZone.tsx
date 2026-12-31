import { type DragEvent, useState } from 'react'
import { ACCEPT_ATTRIBUTE } from '../../lib/knowledgeBases'
import { useLeaveGuard } from '../../lib/leaveGuard'
import { SMALL_BUTTON } from '../agents/styles'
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

/**
 * Upload of files and folders (FR-14, FR-69, NFR Accessibilité): drag and drop of files AND
 * folders (walked recursively), doubled by a file picker and a folder picker (`webkitdirectory`),
 * both native controls usable with the keyboard, under a label of our own: the browser would write
 * theirs in its own language (spec 046, FR-8). The result of each file is announced politely.
 * While files are on their way, leaving is guarded (`useLeaveGuard`, T083).
 */
export function UploadZone({ orgId, kbId, onUploaded }: Props) {
  const { state, upload } = useUpload(orgId, kbId, onUploaded)
  const [over, setOver] = useState(false)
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
        className={`flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl border border-dashed p-4 ${
          over ? 'border-ink bg-control' : 'border-edge'
        }`}
      >
        <p className="text-sm text-muted">Glissez-déposez des fichiers ou des dossiers.</p>
        <div className="flex flex-wrap gap-2">
          <Picker label="Choisir des fichiers" accept={ACCEPT_ATTRIBUTE} disabled={running} onPick={upload} />
          <Picker label="Choisir un dossier" folder disabled={running} onPick={upload} />
        </div>
        <MoreAbout about="le dépôt" label="Formats acceptés">
          <p>
            PDF, DOCX, PPTX, XLSX, images PNG, JPEG ou TIFF, texte, Markdown, CSV et HTML ; 500
            fichiers au plus par dépôt.
          </p>
        </MoreAbout>
      </div>
      {state.status === 'refused' && (
        <p role="alert" className="text-sm text-danger">
          {state.message}
        </p>
      )}
      {(state.status === 'running' || state.status === 'done') && (
        <Results results={state.results} done={state.status === 'done'} />
      )}
    </section>
  )
}

function Picker({
  label,
  folder = false,
  accept,
  disabled,
  onPick,
}: {
  label: string
  folder?: boolean
  accept?: string
  disabled: boolean
  onPick: ReturnType<typeof useUpload>['upload']
}) {
  return (
    <label
      className={`${SMALL_BUTTON} relative has-disabled:cursor-default has-disabled:text-muted has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink`}
    >
      {label}
      <input
        type="file"
        multiple
        accept={accept}
        // Not in React's types: the attribute, which browsers reflect as `webkitdirectory`.
        ref={(el) => {
          if (folder) el?.setAttribute('webkitdirectory', '')
        }}
        disabled={disabled}
        onChange={(e) => {
          const input = e.currentTarget
          if (input.files !== null) void onPick(fromFileList(input.files))
          input.value = ''
        }}
        className="sr-only"
      />
    </label>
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
            className={result.status === 'refused' ? 'text-danger' : 'text-muted'}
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
