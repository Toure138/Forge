import {
  type RefObject,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react'
import {
  ApiError,
  type CitationView,
  downloadOriginal,
  openCitation,
  openWorkflowSource,
} from '../../lib/api'

/** The citation shown under the list, one at a time. */
export type OpenedCitation =
  | { n: number; status: 'loading' }
  | { n: number; status: 'ready'; view: CitationView }
  /** A refusal (403 `not_a_knowledge_base_member`, 404...): its code, translated by the view. */
  | { n: number; status: 'error'; code: string }

/** Where an opening comes from (T085). */
export interface CitationOrigin {
  /** The control that opened it: it gets the focus back when the citation is closed. */
  returnTo: HTMLElement
  /** The title of the citation takes the focus (a marker of the answer, far from the list). */
  moveFocus: boolean
}

export interface CitationViewer {
  opened: OpenedCitation | null
  /** Asks the server again at EVERY call (FR-49): rights are checked at each opening. */
  open: (n: number, origin?: CitationOrigin) => void
  /** Closes the citation; the focus goes back to the control that opened it. */
  close: () => void
  /** The title of the opened citation (`tabIndex={-1}`), focused when `moveFocus` asks for it. */
  titleRef: RefObject<HTMLParagraphElement | null>
}

/**
 * The answer whose citation is open, for a whole conversation: opening a citation closes the one of
 * any other answer. On a large screen they lie at the same place: the one behind would stay within
 * reach of the keyboard and of screen readers.
 */
export const OpenedAnswerContext = createContext<{
  /** `message_id` of the answer; null before any opening. */
  answerId: string | null
  setAnswerId: (messageId: string) => void
} | null>(null)

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

/** The citations of one stored answer (`messageId`) of the conversation `conversationId`. */
export function useCitationViewer(
  orgId: string,
  conversationId: string,
  messageId: string,
): CitationViewer {
  const read = useCallback(
    (n: number) => openCitation(orgId, conversationId, messageId, n),
    [orgId, conversationId, messageId],
  )
  return useSourceViewer(messageId, read)
}

/** The sources of the text of a run (spec 018): the one that waits, or its result. */
export function useRunSourceViewer(orgId: string, runId: string): CitationViewer {
  const read = useCallback((n: number) => openWorkflowSource(orgId, runId, n), [orgId, runId])
  return useSourceViewer(runId, read)
}

/**
 * Opening source n always asks the server (`read`), never a cache (FR-49), so a document deleted or
 * an access removed since the answer shows as such, without any text. A late answer of an older
 * opening is dropped. T085: opened from a marker, the citation takes the focus (its title);
 * closed, it gives the focus back to what opened it.
 */
function useSourceViewer(
  messageId: string,
  read: (n: number) => Promise<CitationView>,
): CitationViewer {
  const [opened, setOpened] = useState<OpenedCitation | null>(null)
  const latest = useRef(0)
  const titleRef = useRef<HTMLParagraphElement>(null)
  const returnTo = useRef<HTMLElement | null>(null)
  /** Incremented at each opening that moves the focus: the title is rendered by then. */
  const [focusRequest, setFocusRequest] = useState(0)
  const conversation = useContext(OpenedAnswerContext)
  const setAnswerId = conversation?.setAnswerId

  useEffect(() => {
    if (focusRequest > 0) titleRef.current?.focus()
  }, [focusRequest])

  useEffect(
    () => () => {
      latest.current += 1
    },
    [],
  )

  const open = useCallback(
    (n: number, origin?: CitationOrigin) => {
      latest.current += 1
      const request = latest.current
      returnTo.current = origin?.returnTo ?? null
      if (origin?.moveFocus === true) setFocusRequest((count) => count + 1)
      setAnswerId?.(messageId)
      setOpened({ n, status: 'loading' })
      read(n).then(
        (view) => {
          if (latest.current === request) setOpened({ n, status: 'ready', view })
        },
        (error: unknown) => {
          if (latest.current === request) setOpened({ n, status: 'error', code: codeOf(error) })
        },
      )
    },
    [read, messageId, setAnswerId],
  )

  const close = useCallback(() => {
    latest.current += 1
    setOpened(null)
    const target = returnTo.current
    returnTo.current = null
    if (target?.isConnected === true) target.focus()
  }, [])

  // Closed by the opening of another answer's citation, which has the focus by then.
  const shown = conversation === null || conversation.answerId === messageId ? opened : null
  return { opened: shown, open, close, titleRef }
}

/**
 * Saves `blob` as a file named `name` (FR-60): through a local `download` link to an object URL,
 * created, clicked, removed, then revoked. The original is never shown by the application.
 */
export function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.rel = 'noopener'
  link.hidden = true
  document.body.append(link)
  try {
    link.click()
  } finally {
    link.remove()
    // After the current task: the browser has started reading the blob by then.
    window.setTimeout(() => URL.revokeObjectURL(url), 0)
  }
}

export type DownloadState = { status: 'idle' } | { status: 'downloading' } | { status: 'error'; code: string }

/** The download of an original (`kb:read`, checked by the server), saved as a file. */
export function useOriginalDownload(orgId: string) {
  const [state, setState] = useState<DownloadState>({ status: 'idle' })
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const download = useCallback(
    async (kbId: string, documentId: string, name: string) => {
      setState({ status: 'downloading' })
      try {
        const blob = await downloadOriginal(orgId, kbId, documentId)
        saveBlob(blob, name)
        if (mounted.current) setState({ status: 'idle' })
      } catch (error) {
        if (mounted.current) setState({ status: 'error', code: codeOf(error) })
      }
    },
    [orgId],
  )

  return { state, download }
}
