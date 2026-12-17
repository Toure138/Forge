import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import type { DriveFolder, DriveId } from '../../lib/api'
import { formatDrivePath, parseFolderInput } from '../../lib/drive'
import { DriveErrorAlert } from '../drive/DriveErrorAlert'
import type { MountResult } from './useDriveMounts'
import { type DriveRoot, useDriveFolders } from './useDriveFolders'

interface Props {
  onMount: (folderId: DriveId) => Promise<MountResult>
  /** The folder is mounted, or the person gave up: the caller gives the focus back. */
  onClose: () => void
}

const ROOT_LABELS: Readonly<Record<DriveRoot, string>> = {
  my_drive: 'Mon Drive',
  shared_with_me: 'Partagés avec moi',
  shared_drives: 'Drives partagés',
}
const ROOTS = Object.keys(ROOT_LABELS) as DriveRoot[]

/** `name` is null for a pasted link: the server alone knows the folder. */
interface Chosen {
  id: DriveId
  name: string | null
}

const button = 'rounded border border-slate-300 bg-white px-2 py-1 text-sm disabled:opacity-50'

/**
 * Mounting a Drive folder (FR-60): the folder is picked among those I can open, or given by its
 * pasted link (only an identifier is ever taken from it); then what mounting means (FR-12) is said
 * BEFORE the confirmation. Escape gives up. Names come from Drive (untrusted, FR-63): React text.
 */
export function MountFolderDialog({ onMount, onClose }: Props) {
  const folders = useDriveFolders()
  const [chosen, setChosen] = useState<Chosen | null>(null)
  const titleId = useId()
  const titleRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => titleRef.current?.focus(), [])

  const choose = (next: Chosen | null) => {
    setChosen(next)
    titleRef.current?.focus() // the button that was used is gone
  }

  return (
    <div
      role="dialog"
      aria-labelledby={titleId}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return
        e.stopPropagation()
        onClose()
      }}
      className="space-y-3 rounded-lg border border-indigo-200 bg-indigo-50/40 p-4 text-sm"
    >
      <h4
        id={titleId}
        ref={titleRef}
        tabIndex={-1}
        className="font-semibold focus:outline-none"
      >
        Brancher un dossier Drive
      </h4>
      {chosen === null ? (
        <FolderPicker folders={folders} onChoose={choose} onCancel={onClose} />
      ) : (
        <MountConfirm
          chosen={chosen}
          onMount={onMount}
          onMounted={onClose}
          onBack={() => choose(null)}
        />
      )}
    </div>
  )
}

function FolderPicker({
  folders,
  onChoose,
  onCancel,
}: {
  folders: ReturnType<typeof useDriveFolders>
  onChoose: (chosen: Chosen) => void
  onCancel: () => void
}) {
  const { place, state } = folders
  const hereRef = useRef<HTMLParagraphElement>(null)

  /** The button used disappears with the list it was in: the focus goes to the new place. */
  const move = (to: () => void) => {
    to()
    hereRef.current?.focus()
  }

  return (
    <>
      <div role="group" aria-label="Emplacement" className="flex flex-wrap gap-2">
        {ROOTS.map((root) => (
          <button
            key={root}
            type="button"
            aria-pressed={place.root === root}
            onClick={() => folders.openRoot(root)}
            className={`${button} ${place.root === root ? 'border-indigo-600 font-medium text-indigo-700' : ''}`}
          >
            {ROOT_LABELS[root]}
          </button>
        ))}
      </div>
      <p ref={hereRef} tabIndex={-1} className="break-all text-slate-600 focus:outline-none">
        {formatDrivePath([ROOT_LABELS[place.root], ...place.trail.map((folder) => folder.name)])}
      </p>
      {place.trail.length > 0 && (
        <button type="button" onClick={() => move(folders.openParent)} className={button}>
          Dossier parent
        </button>
      )}
      {state.status === 'loading' && <p className="text-slate-500">Chargement des dossiers…</p>}
      {state.status === 'error' && (
        <div className="space-y-2">
          <DriveErrorAlert error={state.error} />
          <button type="button" onClick={folders.retry} className={button}>
            Réessayer
          </button>
        </div>
      )}
      {state.status === 'ready' && state.folders.length === 0 && (
        <p className="text-slate-500">Aucun dossier ici.</p>
      )}
      {state.status === 'ready' && state.folders.length > 0 && (
        <ul aria-label="Dossiers" className="max-h-72 space-y-1 overflow-y-auto">
          {state.folders.map((folder) => (
            <FolderRow
              key={folder.id}
              folder={folder}
              onOpen={() => move(() => folders.openFolder(folder))}
              onChoose={() => onChoose({ id: folder.id, name: folder.name })}
            />
          ))}
        </ul>
      )}
      <PastedLink onChoose={(id) => onChoose({ id, name: null })} />
      <button type="button" onClick={onCancel} className={button}>
        Annuler
      </button>
    </>
  )
}

function FolderRow({
  folder,
  onOpen,
  onChoose,
}: {
  folder: DriveFolder
  onOpen: () => void
  onChoose: () => void
}) {
  return (
    <li className="flex flex-wrap items-center gap-2 rounded bg-white px-2 py-1">
      <span className="min-w-0 flex-1 break-all">{folder.name}</span>
      <button
        type="button"
        onClick={onOpen}
        aria-label={`Ouvrir ${folder.name}`}
        className={button}
      >
        Ouvrir
      </button>
      {/* A whole shared drive cannot be mounted (FR-13): only opened. */}
      {folder.kind === 'folder' && (
        <button
          type="button"
          onClick={onChoose}
          aria-label={`Choisir ${folder.name}`}
          className={button}
        >
          Choisir
        </button>
      )}
    </li>
  )
}

/** For a folder the picker does not reach, such as those of « Ordinateurs » (plan, Q5). */
function PastedLink({ onChoose }: { onChoose: (id: DriveId) => void }) {
  const [text, setText] = useState('')
  const [invalid, setInvalid] = useState(false)
  const inputId = useId()
  const errorId = useId()

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const id = parseFolderInput(text)
    setInvalid(id === null)
    if (id !== null) onChoose(id)
  }

  return (
    <form noValidate onSubmit={onSubmit} className="space-y-1">
      <label htmlFor={inputId} className="block font-medium">
        Ou collez le lien ou l'identifiant d'un dossier
      </label>
      <div className="flex flex-wrap gap-2">
        <input
          id={inputId}
          type="text"
          value={text}
          autoComplete="off"
          onChange={(e) => setText(e.target.value)}
          aria-invalid={invalid}
          aria-describedby={invalid ? errorId : undefined}
          className="w-full max-w-md rounded border border-slate-300 bg-white px-2 py-1"
        />
        <button type="submit" className={button}>
          Utiliser ce dossier
        </button>
      </div>
      {invalid && (
        <p id={errorId} role="alert" className="text-red-600">
          Ce texte n'est ni le lien ni l'identifiant d'un dossier Drive.
        </p>
      )}
    </form>
  )
}

/** FR-12: what mounting means, then the confirmation; a refusal leaves the choice open. */
function MountConfirm({
  chosen,
  onMount,
  onMounted,
  onBack,
}: {
  chosen: Chosen
  onMount: (folderId: DriveId) => Promise<MountResult>
  onMounted: () => void
  onBack: () => void
}) {
  const [submitting, setSubmitting] = useState(false)
  const [refusal, setRefusal] = useState<{ error: unknown } | null>(null)
  const warningId = useId()

  const onConfirm = async () => {
    setSubmitting(true)
    setRefusal(null)
    const result = await onMount(chosen.id)
    if (result.ok) {
      onMounted()
      return
    }
    setSubmitting(false)
    setRefusal({ error: result.error })
  }

  return (
    <>
      <p className="font-medium break-all">
        {`Dossier choisi : ${chosen.name ?? 'celui du lien collé'}`}
      </p>
      <ul id={warningId} className="list-disc space-y-1 pl-5 text-amber-900">
        <li>Le nom du dossier sera visible par tous les membres de la base.</li>
        <li>
          Chaque fichier ne sera lisible que par les membres de la base qui peuvent aussi l'ouvrir
          dans Drive.
        </li>
        <li>Pour partager un fichier avec toute la base, déposez-le dans la base.</li>
      </ul>
      {refusal !== null && <DriveErrorAlert error={refusal.error} />}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={submitting}
          aria-describedby={warningId}
          onClick={() => void onConfirm()}
          className="rounded bg-indigo-600 px-3 py-1.5 text-white disabled:opacity-50"
        >
          Brancher ce dossier
        </button>
        <button type="button" disabled={submitting} onClick={onBack} className={button}>
          Choisir un autre dossier
        </button>
      </div>
    </>
  )
}
