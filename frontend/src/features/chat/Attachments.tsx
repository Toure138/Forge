import { useContext, useEffect, useEffectEvent, useId, useLayoutEffect, useRef, useState } from 'react'
import type { Attachment, AttachmentTarget } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatBytes, formatDate } from '../../lib/format'
import { ACCEPT_ATTRIBUTE, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { useLeaveGuard } from '../../lib/leaveGuard'
import { CompanyDataAllowed, DriveFilesAllowed, PublicDataAllowed } from '../applications/allowed'
import { OriginLink } from '../applications/Origin'
import { isReadable, originLines, producerLine } from '../applications/originWords'
import { PublicData } from '../applications/PublicData'
import { CompanyData } from '../data-sources/CompanyData'
import { DriveFiles } from '../drive/DriveFiles'
import { BAR_BUTTON, BAR_ICON, BUTTON, DANGER_BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { MoreAbout } from '../layout/MoreAbout'
import { EnlargeButton } from '../previews/PreviewDialog'
import { PreviewImage } from '../previews/PreviewImage'
import { sourceLabel } from '../previews/previewLabel'
import { AttachmentLevel } from './AttachmentLevel'
import { attachmentState } from './attachmentWords'
import { KeepAttachment } from './KeepAttachment'
import { PhotoReading } from './PhotoReading'
import { type AttachmentsOf, type ChosenFile, NOT_CONFIDENTIAL, NO_TEXT, PHOTO } from './useAttachments'

/** Spec 047: the room taken is told only when it soon runs out. */
const NEARLY_FULL = 0.8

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
  /** A question is being answered: the list closes, for the answer to be seen. */
  isAnswering?: boolean
  /** « Nouvelle conversation », when the model of this one may not read the file (FR-19). */
  onNew: () => void
  /** A public file was just attached: where the focus goes; by default, back where it was. */
  onTaken?: () => void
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
  isAnswering = false,
  onNew,
  onTaken,
}: Props) {
  const { chosen, list, isSending } = files
  const undecided = chosen.filter((f) => f.status === 'waiting' && f.level === null)
  const zone = useRef<HTMLDivElement>(null)
  const hasFocus = useRef(false)
  const [isOpen, setIsOpen] = useState(true)
  const [wasAnswering, setWasAnswering] = useState(isAnswering)
  const listId = useId()
  const mayPickPublic = useContext(PublicDataAllowed) && canAdd
  const mayPickCompany = useContext(CompanyDataAllowed) && canAdd
  const mayPickDrive = useContext(DriveFilesAllowed) && canAdd
  const opener = useRef<Element | null>(null)
  const attached = list?.attachments ?? []
  useLeaveGuard(isSending)
  if (wasAnswering !== isAnswering) {
    setWasAnswering(isAnswering)
    if (isAnswering) setIsOpen(false)
  }

  // The answer, or its refusal, may have shown that Drive no longer opens one of them.
  const reload = useEffectEvent(() => {
    const isFromDrive = attached.some(({ origin }) => origin?.source === 'google_drive')
    if (isFromDrive || files.refreshed !== null) files.reload()
  })
  useEffect(() => {
    if (!isAnswering) reload()
  }, [isAnswering])

  // What had the focus is gone: a file sent, removed or deleted.
  const shown = `${chosen.map((f) => f.key).join()} ${attached.map((f) => f.id).join()}`
  useEffect(() => {
    if (hasFocus.current && document.activeElement === document.body) zone.current?.focus()
  }, [shown])

  // Spec 047 (FR-12): its level chosen, a file leaves by itself, as soon as a model may read it.
  const isReady =
    canAdd &&
    !isSending &&
    !isBusy &&
    (hasStarted || start !== null) &&
    chosen.some((f) => f.status === 'waiting' && f.level !== null)
  const send = useEffectEvent(() => void files.send(start))
  useEffect(() => {
    if (isReady) send()
  }, [isReady])

  // What opened the choice takes the focus back; read before the window takes it.
  useLayoutEffect(() => {
    if (files.picking !== null) opener.current = document.activeElement
  }, [files.picking])
  const closePick = () => {
    files.pick(null)
    const before = opener.current
    if (before instanceof HTMLElement) before.focus()
    // Gone, or in a closed menu.
    if (before === null || document.activeElement !== before) zone.current?.focus()
  }

  const onPicked = () => {
    closePick()
    setIsOpen(true)
    onTaken?.()
  }

  if (!canAdd && attached.length === 0 && files.error === null) return null

  // Read again and refused, its line is gone with its file: said here (spec 053, FR-9).
  const gone =
    files.refreshed?.isRefusal === true &&
    files.refreshing === null &&
    !attached.some(({ id }) => id === files.refreshed?.id)
      ? files.refreshed.message
      : null
  const isBare =
    chosen.length === 0 && attached.length === 0 && files.error === null && gone === null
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
      {mayPickPublic && files.picking?.what === 'public' && (
        <PublicData
          orgId={files.orgId}
          onTake={(choice) => files.takePublic(start, choice)}
          onClose={closePick}
          onTaken={onPicked}
        />
      )}
      {mayPickCompany && files.picking?.what === 'company' && (
        <CompanyData
          orgId={files.orgId}
          sourceId={files.picking.sourceId}
          onTake={(choice) => files.takeCompany(start, choice)}
          onClose={closePick}
          onTaken={onPicked}
        />
      )}
      {mayPickDrive && files.picking?.what === 'drive' && (
        <DriveFiles
          onTake={(choice) => files.takeDrive(start, choice)}
          onClose={closePick}
          onTaken={onPicked}
        />
      )}
      {chosen.length > 0 && (
        <div className="space-y-3 rounded-lg border border-line p-3">
          {undecided.length > 1 && (
            <div className="space-y-2 border-b border-line pb-3">
              <p className="text-sm font-medium">Pour les {undecided.length} fichiers :</p>
              <AttachmentLevel
                name={`les ${undecided.length} fichiers`}
                level={null}
                onChoose={(value) => undecided.forEach(({ key }) => files.setLevel(key, value))}
                disabled={false}
              />
            </div>
          )}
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
          {isSending && <p className="text-sm text-muted">Lecture en cours…</p>}
        </div>
      )}
      {files.error !== null && (
        <p role="alert" className="text-sm text-warn">
          {list === null
            ? messageFor(files.error)
            : "L'état des fichiers ne peut pas être mis à jour pour le moment."}
        </p>
      )}
      {gone !== null && (
        <p role="alert" className="text-sm text-pretty text-danger">
          {gone}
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
              <AttachedRow key={file.id} file={file} files={files} canAdd={canAdd && !isAnswering} />
            ))}
          </ul>
          {list.volume.used_bytes >= list.volume.limit_bytes * NEARLY_FULL && (
            <p className="border-t border-line py-2 text-sm text-warn">
              {`Vos fichiers joints : ${formatBytes(list.volume.used_bytes)} utilisés sur ${formatBytes(list.volume.limit_bytes)}.`}
            </p>
          )}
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

/** « Joindre », beside « Outils »: the files chosen are then listed above. */
export function AttachFile({
  onChoose,
  isFirst = false,
}: {
  onChoose: (files: File[]) => void
  /** The next thing to do, in the middle of the screen. */
  isFirst?: boolean
}) {
  return (
    <label
      className={`${isFirst ? BUTTON : BAR_BUTTON} relative has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink`}
    >
      <Icon name="attach" className={BAR_ICON} />
      <span aria-hidden="true">{isFirst ? 'Joindre un fichier' : 'Joindre'}</span>
      <input
        type="file"
        multiple
        aria-label="Joindre un fichier"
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
        <div className="space-y-2">
          {/* Nothing can be sent before: the grey button alone did not say why. */}
          {level === null && <p className="text-sm font-medium">Choisissez pour continuer :</p>}
          <AttachmentLevel
            name={file.name}
            level={level}
            onChoose={(value) => files.setLevel(key, value)}
            disabled={status === 'sending'}
          />
        </div>
      ) : refusal.code === NO_TEXT && level !== null && PHOTO.test(file.name) ? (
        <PhotoReading
          orgId={files.orgId}
          file={file}
          level={level}
          onTable={(table) => files.replaceWithTable(key, table)}
          onReadLong={() => files.readLong(key)}
        />
      ) : (
        <div className="space-y-2">
          <p role="alert" className="text-sm text-pretty text-danger">
            {`${file.name} : ${refusal.message}`}
          </p>
          {refusal.mayPass === true && (
            <button type="button" onClick={() => files.retry(key)} className={BUTTON}>
              Réessayer
            </button>
          )}
          {refusal.code === NO_TEXT && (
            <button type="button" onClick={() => files.readLong(key)} className={BUTTON}>
              Lancer la lecture longue
            </button>
          )}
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

function AttachedRow({
  file,
  files,
  canAdd,
}: {
  file: Attachment
  files: AttachmentsOf
  canAdd: boolean
}) {
  const [isAsking, setIsAsking] = useState(false)
  const [isKeeping, setIsKeeping] = useState(false)
  const keepButton = useRef<HTMLButtonElement>(null)
  const deleteButton = useRef<HTMLButtonElement>(null)
  const textId = useId()
  const isDeleting = files.deleting === file.id
  const isRefreshing = files.refreshing === file.id
  const isFromDrive = file.origin?.source === 'google_drive'
  const said = files.refreshed?.id === file.id ? files.refreshed : null
  const { preview } = file
  const label = sourceLabel('image', 1, file.name)

  const cancel = () => {
    setIsAsking(false)
    // Its button is back at the next render.
    requestAnimationFrame(() => deleteButton.current?.focus())
  }

  const closeKeep = () => {
    setIsKeeping(false)
    requestAnimationFrame(() => keepButton.current?.focus())
  }
  const ends = file.expires_at === null ? '' : ` · Effacé le ${formatDate(file.expires_at)}`

  return (
    <li className="py-2">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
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
        <div className="min-w-56 flex-1 leading-snug wrap-anywhere">
          <p className="font-semibold">{file.name}</p>
          <p className={`text-sm ${file.status === 'error' ? 'text-warn' : 'text-muted'}`}>
            {`${formatBytes(file.size_bytes)} · ${LEVEL_LABELS[file.level]} · ${attachmentState(file)}${ends}`}
          </p>
          {file.origin != null && (
            <div className="text-sm text-muted">
              <p>{producerLine(file.origin)}</p>
              <MoreAbout about={file.name} label="Provenance">
                {originLines(file.origin).map((line) => (
                  <p key={line}>{line}</p>
                ))}
                <OriginLink origin={file.origin} />
              </MoreAbout>
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-2 empty:hidden">
          {canAdd && file.origin != null && isReadable(file.origin) && !isAsking && !isKeeping && (
            <button
              type="button"
              aria-label={`Relire la source de ${file.name}`}
              aria-disabled={files.isSending}
              onClick={() => !files.isSending && void files.refresh(file)}
              className={`${BUTTON} aria-disabled:cursor-default aria-disabled:opacity-60`}
            >
              {isRefreshing ? 'Lecture…' : 'Relire la source'}
            </button>
          )}
          {!isFromDrive && file.reading === 'immediate' && files.conversationId !== null && !isAsking && !isKeeping && (
            <button
              ref={keepButton}
              type="button"
              aria-label={`Garder ${file.name}`}
              onClick={() => setIsKeeping(true)}
              className={BUTTON}
            >
              Garder
            </button>
          )}
          {!isAsking && !isKeeping && (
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
      </div>
      {said !== null && (
        <p
          role={said.isRefusal ? 'alert' : undefined}
          className={`mt-1 text-sm text-pretty ${said.isRefusal ? 'text-danger' : 'text-ok'}`}
        >
          {said.message}
        </p>
      )}
      {isKeeping && files.conversationId !== null && (
        <KeepAttachment
          orgId={files.orgId}
          conversationId={files.conversationId}
          file={file}
          onClose={closeKeep}
          onKept={(base) => {
            files.announceKept(file.name, base)
            closeKeep()
          }}
        />
      )}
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
