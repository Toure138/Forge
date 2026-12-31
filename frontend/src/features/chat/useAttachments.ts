import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type Attachment,
  type AttachmentLevel,
  type AttachmentReading,
  type AttachmentList,
  type AttachmentAdded,
  type AttachmentTarget,
  type DataChoice,
  type DriveFileChoice,
  type ModelRef,
  type PublicFileChoice,
  deleteAttachment,
  listAttachments,
  refreshAttachment,
  takeData,
  takeDriveFile,
  takePublicFile,
  uploadAttachment,
} from '../../lib/api'
import { errorMessage, messageFor } from '../../lib/errors'
import { formatBytes, formatTime } from '../../lib/format'
import { isAcceptedFileName } from '../../lib/knowledgeBases'
import { attachmentState } from './attachmentWords'

/** FR-12: the states are read again this often while a file waits or is being read. */
export const REFRESH_INTERVAL_MS = 3_000

/** The model of the conversation may not read a confidential file (FR-19): start another one. */
export const NOT_CONFIDENTIAL = 'conversation_model_not_confidential'

/** The public data, my Drive, or the data of the organization: from one of its databases, or any. */
export type Picking = { what: 'public' } | { what: 'drive' } | { what: 'company'; sourceId?: string }

/** What reading a source again said (spec 053), under its file. */
export interface Refreshed {
  id: string
  message: string
  isRefusal: boolean
}

/** Nothing to read at once (spec 047, FR-6): an image, or a scanned document. */
export const NO_TEXT = 'attachment_no_text'

const IMAGE = /\.(png|jpe?g|tiff?)$/i

/** What a model may read as a table (spec 048), when the person asks for it. */
export const PHOTO = /\.(png|jpe?g)$/i

/** A file chosen on this computer: nothing has left it before `send`. */
export interface ChosenFile {
  key: number
  file: File
  /** FR-9: never chosen in the person's place. */
  level: AttachmentLevel | null
  /** Spec 047: the long reading, with an index, only when the person asked for it. */
  reading: AttachmentReading
  status: 'waiting' | 'sending' | 'refused'
  /** Why it was refused: its code, and its words (never the server's text). `mayPass`: nothing is
   * wrong with the file, the same one may be sent again. */
  refusal: { code: string; message: string; mayPass?: boolean } | null
}

interface Known {
  conversationId: string
  /** Null until it was read once. */
  list: AttachmentList | null
  /** The last reading failed: the states shown may be old. */
  error: string | null
}

function codeOf(error: unknown): string {
  if (!(error instanceof ApiError)) return 'unknown'
  return error.code === 'attachment_not_read' && error.reason === 'no_text' ? NO_TEXT : error.code
}
const inProgress = ({ status }: Attachment) => status === 'pending' || status === 'processing'

/** The network, a server at fault, or too many requests. */
const mayPass = (error: unknown): boolean =>
  !(error instanceof ApiError) || error.status === 0 || error.status === 429 || error.status >= 500

function refusalOf(error: unknown): ChosenFile['refusal'] {
  const message = errorMessage(error, { purpose: 'attachment' })
  const volume = error instanceof ApiError ? error.attachmentVolume : null
  if (volume === null) return { code: codeOf(error), message, mayPass: mayPass(error) }
  const used = `${formatBytes(volume.used_bytes)} utilisés sur ${formatBytes(volume.limit_bytes)}`
  return { code: codeOf(error), message: `${message} ${used}.` }
}

/** The files whose state changed between two readings, in words. */
function changesOf(before: readonly Attachment[], after: readonly Attachment[]): string {
  return after
    .filter((file) => before.some((old) => old.id === file.id && old.status !== file.status))
    .map((file) => `${file.name} : ${attachmentState(file)}`)
    .join('. ')
}

/**
 * The files of one conversation (spec 017): those chosen here, sent one by one with their level,
 * and those already attached, whose state is read again every 3 s while one is not read yet.
 *
 * `conversationId`: null for a new conversation; its first file creates it, told by `onStarted`.
 * `isPast`: a conversation opened from the history, which may already have files. For one that
 * started on this page, nothing is asked before a file is attached.
 */
export function useAttachments(
  orgId: string,
  conversationId: string | null,
  onStarted: (conversation: { id: string; model: ModelRef }) => void,
  isPast = false,
) {
  const [chosen, setChosen] = useState<ChosenFile[]>([])
  const [known, setKnown] = useState<Known | null>(null)
  /** The conversation whose files are to be read, and how many times they were asked again. */
  const [asked, setAsked] = useState({ id: isPast ? conversationId : null, version: 0 })
  const [announcement, setAnnouncement] = useState('')
  const [isSending, setIsSending] = useState(false)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  /** What is being chosen outside (specs 051 and 052). */
  const [picking, setPicking] = useState<Picking | null>(null)
  const [refreshing, setRefreshing] = useState<string | null>(null)
  const [refreshed, setRefreshed] = useState<Refreshed | null>(null)
  const lastKey = useRef(0)
  const running = useRef<AbortController | null>(null)
  /** What the last reading said, to tell what has changed since. */
  const seen = useRef<readonly Attachment[]>([])

  useEffect(() => () => running.current?.abort(), [])

  const readId = conversationId !== null && asked.id === conversationId ? conversationId : null
  useEffect(() => {
    if (readId === null) return
    let active = true
    listAttachments(orgId, readId)
      .then((list) => {
        if (!active) return
        const changes = changesOf(seen.current, list.attachments)
        seen.current = list.attachments
        if (changes !== '') setAnnouncement(changes)
        setKnown({ conversationId: readId, list, error: null })
      })
      .catch((error: unknown) => {
        if (!active) return
        // A new object: the next try comes 3 s later.
        setKnown((prev) => ({
          conversationId: readId,
          list: prev?.conversationId === readId ? prev.list : null,
          error: codeOf(error),
        }))
      })
    return () => {
      active = false
    }
  }, [orgId, readId, asked.version])

  const current = known !== null && known.conversationId === conversationId ? known : null

  // One timer at a time, armed again by each reading, none once every file is read.
  useEffect(() => {
    if (current === null || current.error === 'conversation_not_found') return
    if (current.list?.attachments.some(inProgress) !== true) return
    const timer = setTimeout(
      () => setAsked((now) => ({ ...now, version: now.version + 1 })),
      REFRESH_INTERVAL_MS,
    )
    return () => clearTimeout(timer)
  }, [current])

  const update = useCallback(
    (key: number, change: Partial<ChosenFile>) =>
      setChosen((files) => files.map((f) => (f.key === key ? { ...f, ...change } : f))),
    [],
  )

  /** `level`: given for an example of Forge only; the person chooses that of their files. */
  const add = useCallback((files: readonly File[], level: AttachmentLevel | null) => {
    setChosen((before) => [
      ...before,
      ...files.map((file): ChosenFile => {
        lastKey.current += 1
        const isAccepted = isAcceptedFileName(file.name)
        const code = 'unsupported_format'
        return {
          key: lastKey.current,
          file,
          level,
          reading: 'immediate',
          status: isAccepted ? 'waiting' : 'refused',
          refusal: isAccepted ? null : { code, message: messageFor(code) },
        }
      }),
    ])
  }, [])

  const choose = useCallback((files: readonly File[]) => add(files, null), [add])
  const chooseExample = useCallback((file: File) => add([file], 'standard'), [add])

  const setLevel = useCallback(
    (key: number, level: AttachmentLevel) => update(key, { level }),
    [update],
  )

  /** The same file once more, as it was asked. */
  const retry = useCallback(
    (key: number) => update(key, { status: 'waiting', refusal: null }),
    [update],
  )

  /** The person asks for the long reading of a file that has no text. */
  const readLong = useCallback(
    (key: number) => update(key, { reading: 'indexed', status: 'waiting', refusal: null }),
    [update],
  )

  /** The table checked by the person takes the place of its photo, and leaves by itself. */
  const replaceWithTable = useCallback(
    (key: number, file: File) =>
      update(key, { file, reading: 'immediate', status: 'waiting', refusal: null }),
    [update],
  )

  const drop = useCallback(
    (key: number) => setChosen((files) => files.filter((f) => f.key !== key)),
    [],
  )

  /**
   * Sends the files that wait, one by one; a refused one does not stop the others. `start`: where
   * the first file of a new conversation goes.
   */
  const send = async (start: AttachmentTarget | null) => {
    if (running.current !== null) return
    const abort = new AbortController()
    running.current = abort
    setIsSending(true)
    let conversation = conversationId
    for (const { key, file, level, reading, status } of chosen) {
      if (status !== 'waiting' || level === null) continue
      if (reading === 'immediate' && IMAGE.test(file.name)) {
        // Known before it leaves: a photo is not sent twice.
        const message = messageFor('attachment_not_read', { reason: 'no_text' })
        update(key, { status: 'refused', refusal: { code: NO_TEXT, message } })
        continue
      }
      const target: AttachmentTarget | null =
        conversation === null ? start : { kind: 'conversation', conversationId: conversation }
      if (target === null) break
      update(key, { status: 'sending' })
      try {
        const added = await uploadAttachment(orgId, target, file, level, reading, abort.signal)
        if (abort.signal.aborted) return
        const { id } = added.conversation
        if (conversation === null) onStarted(added.conversation)
        conversation = id
        drop(key)
        setAnnouncement(`${file.name} : fichier joint`)
        setAsked((now) => ({ id, version: now.version + 1 }))
      } catch (error) {
        if (abort.signal.aborted) return
        update(key, { status: 'refused', refusal: refusalOf(error) })
      }
    }
    running.current = null
    setIsSending(false)
  }

  /**
   * A file that Forge takes itself (specs 051 and 052), attached like any other. Its refusal in
   * words, or null once it is there.
   */
  const take = async (
    start: AttachmentTarget | null,
    send: (target: AttachmentTarget, signal: AbortSignal) => Promise<AttachmentAdded>,
  ): Promise<string | null> => {
    const target: AttachmentTarget | null =
      conversationId === null ? start : { kind: 'conversation', conversationId }
    if (running.current !== null) return 'Un fichier est déjà en cours de lecture. Attendez sa fin.'
    if (target === null) return "Choisissez d'abord un modèle pour cette discussion."
    const abort = new AbortController()
    running.current = abort
    setIsSending(true)
    let refusal: string | null = null
    try {
      const added = await send(target, abort.signal)
      if (abort.signal.aborted) return null
      const { id } = added.conversation
      if (conversationId === null) onStarted(added.conversation)
      setAnnouncement(`${added.attachment.name} : fichier joint`)
      setAsked((now) => ({ id, version: now.version + 1 }))
    } catch (error) {
      if (abort.signal.aborted) return null
      refusal = refusalOf(error)?.message ?? messageFor('unknown')
    }
    running.current = null
    setIsSending(false)
    return refusal
  }

  const takePublic = (start: AttachmentTarget | null, choice: PublicFileChoice) =>
    take(start, (target, signal) => takePublicFile(orgId, target, choice, signal))
  const takeCompany = (start: AttachmentTarget | null, choice: DataChoice) =>
    take(start, (target, signal) => takeData(orgId, target, choice, signal))

  const takeDrive = (start: AttachmentTarget | null, choice: DriveFileChoice) =>
    take(start, (target, signal) => takeDriveFile(orgId, target, choice, signal))

  /** Its source, as it is now (spec 053): a new version takes the place of this one. */
  const refresh = async ({ id, name }: Attachment) => {
    if (conversationId === null || running.current !== null) return
    const abort = new AbortController()
    running.current = abort
    setIsSending(true)
    setRefreshing(id)
    setRefreshed(null)
    try {
      const { changed, attachment } = await refreshAttachment(orgId, conversationId, id, abort.signal)
      if (abort.signal.aborted) return
      const at = `à ${formatTime(attachment.origin?.taken_at ?? attachment.created_at)}`
      const message = changed ? `Nouvelle version, consultée ${at}` : `Rien n'a changé, vérifié ${at}`
      setKnown((prev) =>
        prev === null || prev.list === null
          ? prev
          : {
              ...prev,
              list: {
                ...prev.list,
                attachments: prev.list.attachments.map((f) => (f.id === id ? attachment : f)),
              },
            },
      )
      setRefreshed({ id: attachment.id, message, isRefusal: false })
      setAnnouncement(`${name} : ${message}`)
    } catch (error) {
      if (abort.signal.aborted) return
      setRefreshed({ id, message: refusalOf(error)?.message ?? messageFor('unknown'), isRefusal: true })
    }
    running.current = null
    setIsSending(false)
    setRefreshing(null)
    setAsked((now) => ({ ...now, version: now.version + 1 }))
  }

  /** The list once more: a question may have shown that Drive refuses a file. */
  const reload = useCallback(() => {
    setRefreshed(null)
    setAsked((now) => ({ ...now, version: now.version + 1 }))
  }, [])

  /** FR-20: the caller asked for a confirmation. */
  const remove = async ({ id, name }: Attachment) => {
    if (conversationId === null || deleting !== null) return
    setDeleting(id)
    setDeleteError(null)
    try {
      await deleteAttachment(orgId, conversationId, id)
      setAnnouncement(`${name} : fichier supprimé`)
      setKnown((prev) =>
        prev === null || prev.list === null
          ? prev
          : {
              ...prev,
              list: { ...prev.list, attachments: prev.list.attachments.filter((f) => f.id !== id) },
            },
      )
    } catch (error) {
      setDeleteError(errorMessage(error, { purpose: 'attachment' }))
    }
    setDeleting(null)
    // The room given back, or what someone else's page has already changed.
    setAsked((now) => ({ ...now, version: now.version + 1 }))
  }

  /** Told by the panel once a file is kept in a base (its name: untrusted, plain text). */
  const announceKept = (name: string, base: string) =>
    setAnnouncement(`${name} : gardé dans ${base}`)

  /** Another conversation: what was chosen for this one goes away. */
  const reset = () => {
    running.current?.abort()
    running.current = null
    seen.current = []
    setIsSending(false)
    setChosen([])
    setKnown(null)
    setAsked({ id: null, version: 0 })
    setAnnouncement('')
    setDeleteError(null)
    setPicking(null)
    setRefreshing(null)
    setRefreshed(null)
  }

  const pick = useCallback((wanted: Picking | null) => setPicking(wanted), [])

  const waiting = chosen.filter((f) => f.status !== 'refused')
  return {
    orgId,
    conversationId,
    chosen,
    list: current?.list ?? null,
    error: current?.error ?? null,
    announcement,
    isSending,
    deleting,
    deleteError,
    /** Files chosen and not sent yet: a question sent now would go without them. */
    hasWaiting: waiting.length > 0,
    /** For the models of a new conversation: undefined without any file (FR-19). */
    confidential: waiting.length === 0 ? undefined : waiting.some((f) => f.level === 'confidential'),
    choose,
    chooseExample,
    setLevel,
    readLong,
    retry,
    replaceWithTable,
    drop,
    send,
    takePublic,
    takeCompany,
    takeDrive,
    refresh,
    refreshing,
    refreshed,
    reload,
    picking,
    pick,
    remove,
    announceKept,
    reset,
  }
}

export type AttachmentsOf = ReturnType<typeof useAttachments>
