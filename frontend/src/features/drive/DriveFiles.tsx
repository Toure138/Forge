import { type FormEvent, useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type AttachmentLevel as Level,
  DRIVE_AUTHORIZE_URL,
  type DriveFileChoice,
  type DriveFileLocation,
  type DriveFiles as Found,
  type DriveFileView,
  type DriveFolder,
  browseDriveFiles,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { isConnectionProblem } from '../../lib/drive'
import { formatBytes, formatDate } from '../../lib/format'
import { MEDIA_TYPE_LABELS } from '../../lib/knowledgeBases'
import { BUTTON, FIELD, MAIN_BUTTON, QUIET_BUTTON } from '../agents/styles'
import { Authorize } from '../applications/ApplicationsPanel'
import { type Asked, PickDialog, Shown, StepTitle } from '../applications/PickDialog'
import { AttachmentLevel } from '../chat/AttachmentLevel'
import { Icon } from '../layout/Icon'

interface Props {
  /** Attaches the file to the discussion; the refusal in words, or null once it is there. */
  onTake: (choice: DriveFileChoice) => Promise<string | null>
  onClose: () => void
  onTaken: () => void
}

type Root = Exclude<DriveFileLocation, 'folder' | 'search'>
const ROOTS: Readonly<Record<Root, string>> = {
  recent: 'Récents',
  my_drive: 'Mon Drive',
  shared_with_me: 'Partagés avec moi',
  shared_drives: 'Drive partagés',
}
const PROBLEMS = { format: 'Format non lu', too_large: 'Trop volumineux' } as const

/** Where the person is: a root or a search, then the folders opened from it. */
interface Place {
  root: Root | null
  searched: string
  trail: readonly DriveFolder[]
}

/** What Drive said, or that the connection has to be made first. */
type Listed = Asked<Found> | { status: 'unconnected'; code: string }

/**
 * A file of my own Drive, from its folders to the discussion (spec 053, FR-2 to FR-4). Its level
 * is always chosen here, and choosing it takes the file. All that Drive says is untrusted: React
 * text only.
 */
export function DriveFiles({ onTake, onClose, onTaken }: Props) {
  const field = useRef<HTMLInputElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const isOpen = useRef(true)
  const [words, setWords] = useState('')
  const [place, setPlace] = useState<Place>({ root: 'recent', searched: '', trail: [] })
  const [asks, setAsks] = useState(0)
  const [listed, setListed] = useState<Listed>({ status: 'asking' })
  const [file, setFile] = useState<DriveFileView | null>(null)
  const [taking, setTaking] = useState<Level | null>(null)
  const [refusal, setRefusal] = useState<string | null>(null)

  useEffect(() => {
    isOpen.current = true
    return () => {
      isOpen.current = false
    }
  }, [])

  const folder = place.trail.at(-1)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const asked =
      folder !== undefined
        ? browseDriveFiles('folder', { id: folder.id }, signal)
        : place.root === null
          ? browseDriveFiles('search', { name: place.searched }, signal)
          : browseDriveFiles(place.root, {}, signal)
    asked.then(
      (found) => !signal.aborted && setListed({ status: 'found', found }),
      (error: unknown) => {
        if (signal.aborted) return
        const code = error instanceof ApiError ? error.code : 'unknown'
        setListed(
          isConnectionProblem(code)
            ? { status: 'unconnected', code }
            : { status: 'refused', message: errorMessage(error) },
        )
      },
    )
    return () => controller.abort()
  }, [place, folder, asks])

  // Another step: its title takes the focus, whose button is gone.
  const step = `${folder?.id ?? ''} ${file?.id ?? ''}`
  const shownStep = useRef<string | null>(null)
  useEffect(() => {
    if (shownStep.current === step) return
    shownStep.current = step
    if (title.current !== null) title.current.focus()
    else field.current?.focus()
  }, [step])

  const ask = useCallback(() => {
    setListed({ status: 'asking' })
    setAsks((n) => n + 1)
  }, [])
  const go = (next: Place) => {
    setListed({ status: 'asking' })
    setPlace(next)
  }
  const onSearch = (e: FormEvent) => {
    e.preventDefault()
    const searched = words.trim()
    if (searched !== '') go({ root: null, searched, trail: [] })
  }
  const take = async (level: Level) => {
    if (taking !== null || file === null) return
    setTaking(level)
    setRefusal(null)
    const why = await onTake({ file_id: file.id, level })
    if (!isOpen.current) return
    setTaking(null)
    if (why === null) onTaken()
    else setRefusal(why)
  }
  const back = () => {
    setRefusal(null)
    if (file !== null) setFile(null)
    else go({ ...place, trail: place.trail.slice(0, -1) })
  }

  if (listed.status === 'unconnected') {
    const isLost = listed.code === 'drive_reconnect_required'
    return (
      <PickDialog label="Google Drive" onClose={onClose} footer={false}>
        <div className="space-y-4">
          <StepTitle
            titleRef={title}
            text={isLost ? 'Reconnectez votre Drive' : 'Connectez votre Drive'}
            detail="Lecture seule, avec vos propres droits."
          />
          <div className="flex flex-wrap items-center gap-2">
            <Authorize
              kind="drive"
              url={DRIVE_AUTHORIZE_URL}
              name="Google Drive"
              state={isLost ? 'reconnect' : 'to_connect'}
              onReload={ask}
            />
          </div>
        </div>
      </PickDialog>
    )
  }
  return (
    <PickDialog
      label="Google Drive"
      onClose={onClose}
      footer={
        file !== null && (
          <>
            {refusal !== null && (
              <p role="alert" className="text-sm text-pretty text-danger">
                {refusal}
              </p>
            )}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p role="status" className="text-sm font-medium">
                {taking === null ? 'Utiliser comme' : 'Lecture du fichier entier…'}
              </p>
              <AttachmentLevel
                name={file.name}
                level={taking}
                onChoose={(level) => void take(level)}
                disabled={taking !== null}
              />
            </div>
          </>
        )
      }
    >
      <div className="space-y-4">
        {(file !== null || folder !== undefined) && (
          <>
            <button type="button" onClick={back} className={`${QUIET_BUTTON} -ml-2`}>
              <Icon name="back" />
              {file !== null ? 'Fichiers' : (place.trail.at(-2)?.name ?? rootName(place))}
            </button>
            <StepTitle
              titleRef={title}
              text={file?.name ?? folder?.name ?? ''}
              detail={file === null ? null : aboutOf(file)}
            />
          </>
        )}
        {file === null && folder === undefined && (
          <>
            <form onSubmit={onSearch} className="flex gap-2">
              <input
                ref={field}
                type="search"
                autoComplete="off"
                maxLength={100}
                aria-label="Nom du fichier"
                placeholder="Nom du fichier"
                value={words}
                onChange={(e) => setWords(e.target.value)}
                className={FIELD}
              />
              <button type="submit" disabled={words.trim() === ''} className={MAIN_BUTTON}>
                Chercher
              </button>
            </form>
            <div role="group" aria-label="Où chercher" className="flex flex-wrap gap-2">
              {(Object.keys(ROOTS) as Root[]).map((root) => (
                <button
                  key={root}
                  type="button"
                  aria-pressed={place.root === root}
                  onClick={() => go({ root, searched: '', trail: [] })}
                  className={`${BUTTON} border border-transparent aria-pressed:border-ink`}
                >
                  {ROOTS[root]}
                </button>
              ))}
            </div>
          </>
        )}
        {file === null && (
          <Shown waiting="Lecture de votre Drive…" asked={listed} onRetry={ask}>
            {(found) => (
              <Listing
                found={found}
                isSearch={place.root === null && folder === undefined}
                onFolder={(one) => go({ ...place, trail: [...place.trail, one] })}
                onFile={(one) => {
                  setRefusal(null)
                  setFile(one)
                }}
              />
            )}
          </Shown>
        )}
      </div>
    </PickDialog>
  )
}

const rootName = ({ root }: Place): string => (root === null ? 'Résultats' : ROOTS[root])

function aboutOf({ media_type, size_bytes, modified_at }: DriveFileView): string {
  return [
    media_type === null ? null : MEDIA_TYPE_LABELS[media_type],
    size_bytes === null ? null : formatBytes(size_bytes),
    modified_at === null ? null : `Modifié le ${formatDate(modified_at)}`,
  ]
    .filter((one) => one !== null)
    .join(' · ')
}

const ROW = 'flex min-h-14 w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left'

function Listing({
  found: { folders, files, more },
  isSearch,
  onFolder,
  onFile,
}: {
  found: Found
  isSearch: boolean
  onFolder: (folder: DriveFolder) => void
  onFile: (file: DriveFileView) => void
}) {
  if (folders.length === 0 && files.length === 0) {
    return (
      <p role="status" className="text-muted">
        {isSearch ? 'Aucun fichier de ce nom.' : 'Rien ici.'}
      </p>
    )
  }
  return (
    <>
      <ul aria-label="Fichiers et dossiers" className="divide-y divide-line">
        {folders.map((one) => (
          <li key={one.id}>
            <button
              type="button"
              onClick={() => onFolder(one)}
              className={`${ROW} cursor-pointer hover:bg-control`}
            >
              <Icon name="drive" className="size-5 shrink-0 text-muted" />
              <span className="min-w-0 flex-1 leading-snug font-medium wrap-anywhere">
                <span className="sr-only">Dossier : </span>
                {one.name}
              </span>
              <Icon name="down" className="size-4 -rotate-90 text-muted" />
            </button>
          </li>
        ))}
        {files.map((one) => (
          <li key={one.id}>
            {one.problem === null ? (
              <button
                type="button"
                onClick={() => onFile(one)}
                className={`${ROW} cursor-pointer hover:bg-control`}
              >
                <FileLine file={one} />
              </button>
            ) : (
              <div className={`${ROW} text-muted`}>
                <FileLine file={one} />
              </div>
            )}
          </li>
        ))}
      </ul>
      {more && (
        <p className="text-sm text-muted">Il y en a d'autres. Cherchez le fichier par son nom.</p>
      )}
    </>
  )
}

function FileLine({ file }: { file: DriveFileView }) {
  const about = file.problem === null ? aboutOf(file) : PROBLEMS[file.problem]
  return (
    <>
      <Icon name="document" className="size-5 shrink-0 text-muted" />
      <span className="min-w-0 flex-1 leading-snug wrap-anywhere">
        <span className="block font-medium">{file.name}</span>
        {about !== '' && <span className="block text-sm text-muted">{about}</span>}
      </span>
    </>
  )
}
