import { useCallback, useEffect, useRef, useState } from 'react'
import { uploadDocument } from '../../lib/api'
import { errorMessage, messageFor } from '../../lib/errors'
import { isAcceptedFileName } from '../../lib/knowledgeBases'

/** FR-17: files per upload (`UPLOAD_MAX_FILES`, 500 by default); the server checks it again. */
export const MAX_FILES_PER_UPLOAD = 500
/** Plan « Frontend »: files are sent two at a time. */
export const UPLOAD_CONCURRENCY = 2

/** A file to send, with its path in what the user chose (shown only, never sent). */
export interface PickedFile {
  file: File
  path: string
}

/** A set of picked files; `overflow` when a dropped folder was walked past the limit. */
export interface PickedFiles {
  files: PickedFile[]
  overflow: boolean
}

export type UploadStatus = 'queued' | 'sending' | 'uploaded' | 'refused'

export interface UploadResult {
  key: number
  path: string
  status: UploadStatus
  /** Why it was refused: a French message, never the server's text. */
  reason: string | null
}

export type UploadState =
  | { status: 'idle' }
  /** FR-17: the whole upload refused before anything is sent. */
  | { status: 'refused'; message: string }
  | { status: 'running' | 'done'; results: UploadResult[] }

/** A file of a picker: its path in the folder when a folder was chosen (`webkitdirectory`). */
export function fromFileList(list: FileList | readonly File[]): PickedFiles {
  return {
    files: Array.from(list, (file) => ({ file, path: file.webkitRelativePath || file.name })),
    overflow: false,
  }
}

function readEntries(reader: FileSystemDirectoryReader): Promise<FileSystemEntry[]> {
  return new Promise((resolve, reject) => reader.readEntries(resolve, reject))
}

function fileOf(entry: FileSystemFileEntry): Promise<File> {
  return new Promise((resolve, reject) => entry.file(resolve, reject))
}

const isFileEntry = (entry: FileSystemEntry): entry is FileSystemFileEntry => entry.isFile
const isDirectoryEntry = (entry: FileSystemEntry): entry is FileSystemDirectoryEntry =>
  entry.isDirectory

/**
 * What was dropped: files and folders, walked recursively (`webkitGetAsEntry`, FR-14). The entries
 * must be taken during the drop event: the list is emptied afterwards. The walk stops once past
 * `MAX_FILES_PER_UPLOAD`: the upload will be refused anyway (FR-17).
 */
export function entriesOf(transfer: DataTransfer): FileSystemEntry[] | null {
  const entries: FileSystemEntry[] = []
  for (const item of Array.from(transfer.items)) {
    if (item.kind !== 'file') continue
    const entry = typeof item.webkitGetAsEntry === 'function' ? item.webkitGetAsEntry() : null
    if (entry === null) return null
    entries.push(entry)
  }
  return entries
}

export async function walkEntries(roots: FileSystemEntry[]): Promise<PickedFiles> {
  const files: PickedFile[] = []
  const limit = MAX_FILES_PER_UPLOAD
  const visit = async (entry: FileSystemEntry): Promise<void> => {
    if (files.length > limit) return
    if (isFileEntry(entry)) {
      files.push({ file: await fileOf(entry), path: entry.fullPath.replace(/^\/+/, '') })
      return
    }
    if (!isDirectoryEntry(entry)) return
    const reader = entry.createReader()
    // `readEntries` answers in batches (100 in Chrome) until an empty one.
    for (;;) {
      const batch = await readEntries(reader)
      if (batch.length === 0 || files.length > limit) return
      for (const child of batch) await visit(child)
    }
  }
  for (const root of roots) await visit(root)
  return { files: files.slice(0, limit + 1), overflow: files.length > limit }
}

function tooMany(picked: PickedFiles): string {
  const count = picked.overflow ? `plus de ${MAX_FILES_PER_UPLOAD}` : String(picked.files.length)
  return `${messageFor('too_many_files')} Ce dépôt en contient ${count}, pour ${MAX_FILES_PER_UPLOAD} au plus.`
}

/**
 * Upload of files and folders into a base (`kb:write`, FR-14): one request per file, two at a
 * time, the result of each file shown; a refused file does not stop the others. More than 500
 * files: the whole upload is refused before anything is sent (FR-17). A file whose extension is
 * not accepted is refused without being sent (FR-15; the server checks again, and the real type).
 */
export function useUpload(orgId: string, kbId: string, onUploaded: () => void) {
  const [state, setState] = useState<UploadState>({ status: 'idle' })
  const controller = useRef<AbortController | null>(null)
  const onUploadedRef = useRef(onUploaded)
  useEffect(() => {
    onUploadedRef.current = onUploaded
  })
  // Leaving the screen cancels the transfers in progress.
  useEffect(() => () => controller.current?.abort(), [])

  const upload = useCallback(
    async (picked: PickedFiles) => {
      if (picked.files.length === 0) return
      if (picked.overflow || picked.files.length > MAX_FILES_PER_UPLOAD) {
        setState({ status: 'refused', message: tooMany(picked) })
        return
      }
      controller.current?.abort()
      const abort = new AbortController()
      controller.current = abort
      const batchSize = picked.files.length
      const results: UploadResult[] = picked.files.map(({ file, path }, key) =>
        isAcceptedFileName(file.name)
          ? { key, path, status: 'queued', reason: null }
          : { key, path, status: 'refused', reason: messageFor('unsupported_format') },
      )
      const publish = () => {
        if (!abort.signal.aborted) setState({ status: 'running', results: [...results] })
      }
      const set = (key: number, status: UploadStatus, reason: string | null = null) => {
        results[key] = { ...results[key], status, reason }
        publish()
      }
      publish()

      const queue = results.filter((r) => r.status === 'queued').map((r) => r.key)
      let uploaded = 0
      const worker = async () => {
        for (let key = queue.shift(); key !== undefined; key = queue.shift()) {
          set(key, 'sending')
          try {
            await uploadDocument(orgId, kbId, picked.files[key].file, batchSize, abort.signal)
            uploaded += 1
            set(key, 'uploaded')
          } catch (error) {
            if (abort.signal.aborted) return
            set(key, 'refused', errorMessage(error))
          }
        }
      }
      await Promise.all(Array.from({ length: UPLOAD_CONCURRENCY }, worker))
      if (abort.signal.aborted) return
      setState({ status: 'done', results: [...results] })
      if (uploaded > 0) onUploadedRef.current()
    },
    [orgId, kbId],
  )

  return { state, upload }
}
