import { useEffect, useId, useRef, useState } from 'react'
import type { Attachment, AttachmentTarget } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatBytes } from '../../lib/format'
import { ACCEPT_ATTRIBUTE, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { useLeaveGuard } from '../../lib/leaveGuard'
import { BUTTON, DANGER_BUTTON, DARK_BUTTON } from '../agents/styles'
import { EnlargeButton } from '../previews/PreviewDialog'
import { PreviewImage } from '../previews/PreviewImage'
import { sourceLabel } from '../previews/previewLabel'
import { AttachmentLevel } from './AttachmentLevel'
import { attachmentState } from './attachmentWords'
import { type AttachmentsOf, type ChosenFile, NOT_CONFIDENTIAL } from './useAttachments'

const CONFIRM = 'Supprimer définitivement ce fichier ? Il ne pourra pas être récupéré.'

interface Props {
  files: AttachmentsOf
  /** `attachments:add`, and a conversation that still goes on: otherwise, only the list. */
  canAdd: boolean
  /** Where the first file of a new conversation goes; null: nowhere yet, or it has started. */
  start?: AttachmentTarget | null
  hasStarted: boolean
  /** The conversation is being created by a question: not twice. */
  isBusy?: boolean
  /** « Nouvelle conversation », when the model of this one may not read the file (FR-19). */
  onNew: () => void
}

/**
 * The files of a conversation (spec 017, FR-12, FR-30), above its message field: to choose them and
 * their level, to follow their state, to delete them. Their names are untrusted: React text only.
 */
export function Attachments({
  files,
  canAdd,
  start = null,
  hasStarted,
  isBusy = false,
  onNew,
}: Props) {
  const { chosen, list, isSending } = files
  const zone = useRef<HTMLDivElement>(null)
  const hasFocus = useRef(false)
  const [isOpen, setIsOpen] = useState(true)
  const listId = useId()
  const attached = list?.attachments ?? []
  useLeaveGuard(isSending)

  // What had the focus is gone: a file sent, removed or deleted.
  const shown = `${chosen.map((f) => f.key).join()} ${attached.map((f) => f.id).join()}`
  useEffect(() => {
    if (hasFocus.current && document.activeElement === document.body) zone.current?.focus()
  }, [shown])

  if (!canAdd && attached.length === 0 && files.error === null) return null

  const waiting = chosen.filter((f) => f.status !== 'refused')
  const isReady =
    !isSending &&
    !isBusy &&
    waiting.every((f) => f.level !== null) &&
    (hasStarted || start !== null)
  const isBare = chosen.length === 0 && attached.length === 0 && files.error === null
  const restart = ({ file }: ChosenFile) => {
    onNew()
    files.choose([file])
  }

  return (
    <div
      ref={zone}
      role="group"
      aria-label="Fichiers de la conversation"
      tabIndex={-1}
      onFocus={() => (hasFocus.current = true)}
      onBlur={(e) => {
        // Without a next target, the element may have been removed: see above.
        if (e.relatedTarget !== null) hasFocus.current = false
      }}
      className={`max-h-[40dvh] space-y-2 overflow-y-auto rounded-lg outline-none ${isBare ? '' : 'mb-2'}`}
    >
      <p role="status" className="sr-only">
        {files.announcement}
      </p>
      {chosen.length > 0 && (
        <div className="space-y-3 rounded-lg border border-line p-3">
          <ul aria-label="Fichiers à joindre" className="space-y-3">
            {chosen.map((file) => (
              <ChosenRow
                key={file.key}
                chosen={file}
                files={files}
                canRestart={hasStarted}
                onRestart={() => restart(file)}
              />
            ))}
          </ul>
          {waiting.length > 0 && (
            <button
              type="button"
              // Not `disabled` while it sends: the focus would be lost.
              aria-disabled={!isReady}
              onClick={() => isReady && void files.send(start)}
              className={`${DARK_BUTTON} aria-disabled:cursor-default aria-disabled:bg-control aria-disabled:text-muted`}
            >
              {isSending
                ? 'Envoi en cours…'
                : waiting.length === 1
                  ? 'Joindre ce fichier'
                  : `Joindre ces ${waiting.length} fichiers`}
            </button>
          )}
        </div>
      )}
      {files.error !== null && (
        <p role="alert" className="text-sm text-warn">
          {list === null
            ? messageFor(files.error)
            : "L'état des fichiers ne peut pas être mis à jour pour le moment."}
        </p>
      )}
      {files.deleteError !== null && (
        <p role="alert" className="text-sm text-danger">
          {files.deleteError}
        </p>
      )}
      {list !== null && isOpen && attached.length > 0 && (
        <div id={listId} className="rounded-lg border border-line px-3 py-1">
          <ul aria-label="Fichiers joints" className="divide-y divide-line">
            {attached.map((file) => (
              <AttachedRow key={file.id} file={file} files={files} />
            ))}
          </ul>
          <p className="border-t border-line py-2 text-sm text-muted">
            {`Vos fichiers joints : ${formatBytes(list.volume.used_bytes)} utilisés sur ${formatBytes(list.volume.limit_bytes)}.`}
          </p>
        </div>
      )}
      {attached.length > 0 && (
        <button
          type="button"
          aria-expanded={isOpen}
          aria-controls={isOpen ? listId : undefined}
          onClick={() => setIsOpen(!isOpen)}
          className={BUTTON}
        >
          {`Fichiers joints (${attached.length})`}
        </button>
      )}
    </div>
  )
}

/** « Joindre un fichier », in « Ajouter » (spec 016): the files chosen are then listed above. */
export function AttachFile({ onChoose }: { onChoose: (files: File[]) => void }) {
  return (
    <label
      className={`${BUTTON} relative has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink`}
    >
      Joindre un fichier
      <input
        type="file"
        multiple
        accept={ACCEPT_ATTRIBUTE}
        className="sr-only"
        onChange={(e) => {
          const input = e.currentTarget
          if (input.files !== null) onChoose(Array.from(input.files))
          input.value = ''
        }}
      />
    </label>
  )
}

function ChosenRow({
  chosen: { key, file, level, status, refusal },
  files,
  canRestart,
  onRestart,
}: {
  chosen: ChosenFile
  files: AttachmentsOf
  canRestart: boolean
  onRestart: () => void
}) {
  return (
    <li>
      <div className="flex items-start justify-between gap-3">
        <p className="min-w-0 pt-2 leading-snug wrap-anywhere">
          <span className="font-semibold">{file.name}</span>{' '}
          <span className="text-sm text-muted">{formatBytes(file.size)}</span>
        </p>
        {status !== 'sending' && (
          <button
            type="button"
            aria-label={`Retirer ${file.name}`}
            onClick={() => files.drop(key)}
            className={BUTTON}
          >
            Retirer
          </button>
        )}
      </div>
      {refusal === null ? (
        <AttachmentLevel
          name={file.name}
          level={level}
          onChange={(value) => files.setLevel(key, value)}
          disabled={status === 'sending'}
        />
      ) : (
        <div className="space-y-2">
          <p role="alert" className="text-sm text-pretty text-danger">
            {`${file.name} : ${refusal.message}`}
          </p>
          {refusal.code === NOT_CONFIDENTIAL && canRestart && (
            <button type="button" onClick={onRestart} className={BUTTON}>
              Nouvelle conversation
            </button>
          )}
        </div>
      )}
    </li>
  )
}

function AttachedRow({ file, files }: { file: Attachment; files: AttachmentsOf }) {
  const [isAsking, setIsAsking] = useState(false)
  const deleteButton = useRef<HTMLButtonElement>(null)
  const textId = useId()
  const isDeleting = files.deleting === file.id
  const { preview } = file
  const label = sourceLabel('image', 1, file.name)

  const cancel = () => {
    setIsAsking(false)
    // Its button is back at the next render.
    requestAnimationFrame(() => deleteButton.current?.focus())
  }

  return (
    <li className="py-2">
      <div className="flex items-center justify-between gap-3">
        {preview != null && (
          <EnlargeButton
            orgId={files.orgId}
            image={preview.page}
            label={label}
            className="grid size-14 shrink-0 cursor-pointer place-items-center overflow-hidden rounded-lg border border-line p-0.5 hover:bg-control"
          >
            <PreviewImage
              orgId={files.orgId}
              image={preview.thumbnail}
              label={label}
              maxHeight="3rem"
              refused={null}
            />
          </EnlargeButton>
        )}
        <div className="min-w-0 flex-1 leading-snug wrap-anywhere">
          <p className="font-semibold">{file.name}</p>
          <p className={`text-sm ${file.status === 'error' ? 'text-warn' : 'text-muted'}`}>
            {`${formatBytes(file.size_bytes)} · ${LEVEL_LABELS[file.level]} · ${attachmentState(file)}`}
          </p>
        </div>
        {!isAsking && (
          <button
            ref={deleteButton}
            type="button"
            aria-label={`Supprimer ${file.name}`}
            onClick={() => setIsAsking(true)}
            className={DANGER_BUTTON}
          >
            Supprimer
          </button>
        )}
      </div>
      {isAsking && (
        <div
          role="alertdialog"
          aria-label={`Supprimer ${file.name}`}
          aria-describedby={textId}
          onKeyDown={(e) => {
            if (e.key !== 'Escape') return
            e.stopPropagation()
            cancel()
          }}
          className="mt-2 space-y-2"
        >
          <p id={textId} className="text-sm text-pretty">
            {CONFIRM}
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" autoFocus onClick={cancel} className={BUTTON}>
              Annuler
            </button>
            <button
              type="button"
              aria-disabled={isDeleting}
              onClick={() => void files.remove(file)}
              className={DANGER_BUTTON}
            >
              {isDeleting ? 'Suppression…' : 'Supprimer définitivement'}
            </button>
          </div>
        </div>
      )}
    </li>
  )
}
