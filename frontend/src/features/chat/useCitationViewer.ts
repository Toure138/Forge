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
  type CitedSource,
  type EmailPassage,
  type EventPassage,
  type OutsideItem,
  type ToolSource,
  type WebSource,
  downloadAttachment,
  downloadOriginal,
  openCitation,
  openOutsideSource,
  openWorkflowSource,
} from '../../lib/api'
import { NO_OTHERS, type OtherSources } from './groupSources'

/** The citation shown under the list, one at a time. */
export type OpenedCitation =
  | OpenedDocument
  /** A page of the web (spec 037): kept with the result, the server is not asked again. */
  | { n: number; status: 'web'; source: WebSource }
  /** What an external tool answered (spec 044): kept in the same way. */
  | { n: number; status: 'tool'; source: ToolSource }
  | OpenedPersonal
/** An email or an event; `found`: undefined until Google answered, null when out of reach. */
export interface OpenedPersonal {
  n: number
  status: 'personal'
  item: OutsideItem
  found?: EmailPassage | EventPassage | null
}
export type OpenedDocument =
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
  /** Asks again for the source shown now: something of it was refused (spec 028, FR-20). */
  readAgain: () => void
  /** Closes everything; the focus goes back to the control that opened it. */
  close: () => void
  /** The title of the opened citation (`tabIndex={-1}`), focused when `moveFocus` asks for it. */
  titleRef: RefObject<HTMLParagraphElement | null>
  /** Spec 026: the list, or a passage, is open. */
  isOpen: boolean
  /** Opens the list; its title takes the focus. Asks the server nothing. */
  openList: (returnTo: HTMLElement) => void
  /** From the list: like `open`, but the focus will still go back to what opened the list. */
  choose: (n: number) => void
  /** From a passage to its line in the list, which takes the focus. */
  backToList: () => void
  /** The source shown last; `lineRef` goes to its line. */
  lastShown: number | null
  listTitleRef: RefObject<HTMLParagraphElement | null>
  lineRef: RefObject<HTMLButtonElement | null>
  /** The documents refused at the last opening of one of their sources (FR-7). */
  refused: ReadonlySet<string>
  /** The conversation of the answer, where its attached files are (spec 017). */
  conversationId?: string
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

/** A document out of reach, or gone; not a failure of the network or of the server. */
function isRefusal(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 403 || error.status === 404)
}

const NO_SOURCES: readonly CitedSource[] = []

/**
 * The citations of one stored answer (`messageId`) of the conversation `conversationId`. `sources`:
 * those of its list, to know which ones a refusal concerns. `others`: those that are no document.
 */
export function useCitationViewer(
  orgId: string,
  conversationId: string,
  messageId: string,
  sources: readonly CitedSource[] = NO_SOURCES,
  others: OtherSources = NO_OTHERS,
): CitationViewer {
  const read = useCallback(
    (n: number) => openCitation(orgId, conversationId, messageId, n),
    [orgId, conversationId, messageId],
  )
  return { ...useSourceViewer(messageId, read, sources, others, orgId), conversationId }
}

/** The sources of the text of a run (spec 018): the one that waits, or its result. */
export function useRunSourceViewer(
  orgId: string,
  runId: string,
  sources: readonly CitedSource[] = NO_SOURCES,
): CitationViewer {
  const read = useCallback((n: number) => openWorkflowSource(orgId, runId, n), [orgId, runId])
  return useSourceViewer(runId, read, sources)
}

/**
 * Opening source n always asks the server (`read`), never a cache (FR-49), so a document deleted or
 * an access removed since the answer shows as such, without any text. A late answer of an older
 * opening is dropped, except a refusal: the document is out of reach, whatever is shown now
 * (spec 026, P5). T085: opened from a marker, the citation takes the focus (its title); closed, it
 * gives the focus back to what opened it. `read` keeps the same identity between two renders.
 */
export function useSourceViewer(
  messageId: string,
  read: (n: number) => Promise<CitationView>,
  sources: readonly CitedSource[],
  { pages, items, tools, missionId }: OtherSources = NO_OTHERS,
  orgId = '',
): CitationViewer {
  /** Null: closed. `opened` null: the list alone. */
  const [panel, setPanel] = useState<{ opened: OpenedCitation | null } | null>(null)
  const [lastShown, setLastShown] = useState<number | null>(null)
  const [refused, setRefused] = useState<ReadonlySet<string>>(new Set())
  const latest = useRef(0)
  const titleRef = useRef<HTMLParagraphElement>(null)
  const returnTo = useRef<HTMLElement | null>(null)
  const listTitleRef = useRef<HTMLParagraphElement>(null)
  const lineRef = useRef<HTMLButtonElement>(null)
  /** A new one at each move of the focus: its target is rendered by then. */
  const [focusRequest, setFocusRequest] = useState<{ to: 'title' | 'list' | 'line' } | null>(null)
  const conversation = useContext(OpenedAnswerContext)
  const setAnswerId = conversation?.setAnswerId

  useEffect(() => {
    if (focusRequest === null) return
    const target = { title: titleRef, list: listTitleRef, line: lineRef }[focusRequest.to]
    target.current?.focus()
  }, [focusRequest])

  useEffect(
    () => () => {
      latest.current += 1
    },
    [],
  )

  const show = useCallback(
    (n: number) => {
      latest.current += 1
      const request = latest.current
      const documentId = sources.find((source) => source.n === n)?.document_id
      const settle = (opened: OpenedCitation, isRefused: boolean) => {
        const isLatest = latest.current === request
        if (isLatest) setPanel({ opened })
        if (documentId === undefined || (!isRefused && !isLatest)) return
        if (isRefused) setRefused((ids) => new Set(ids).add(documentId))
        else if (opened.status === 'ready') {
          setRefused((ids) => new Set([...ids].filter((id) => id !== documentId)))
        }
      }
      setAnswerId?.(messageId)
      setLastShown(n)
      const page = pages.find((source) => source.n === n)
      if (page !== undefined) {
        setPanel({ opened: { n, status: 'web', source: page } })
        return
      }
      const answer = tools.find((source) => source.n === n)
      if (answer !== undefined) {
        setPanel({ opened: { n, status: 'tool', source: answer } })
        return
      }
      const item = items.find((source) => source.n === n)
      if (item !== undefined) {
        const settled = (found: OpenedPersonal['found']) =>
          settle({ n, status: 'personal', item, found }, false)
        setPanel({ opened: { n, status: 'personal', item } })
        openOutsideSource(orgId, missionId, n).then(
          ({ email, event }) => settled(email ?? event),
          () => settled(null),
        )
        return
      }
      setPanel({ opened: { n, status: 'loading' } })
      read(n).then(
        (view) => settle({ n, status: 'ready', view }, view.status !== 'available'),
        (error: unknown) => settle({ n, status: 'error', code: codeOf(error) }, isRefusal(error)),
      )
    },
    [read, sources, pages, items, tools, orgId, missionId, messageId, setAnswerId],
  )

  const open = useCallback(
    (n: number, origin?: CitationOrigin) => {
      returnTo.current = origin?.returnTo ?? null
      if (origin?.moveFocus === true) setFocusRequest({ to: 'title' })
      show(n)
    },
    [show],
  )

  const choose = useCallback(
    (n: number) => {
      setFocusRequest({ to: 'title' })
      show(n)
    },
    [show],
  )

  const openList = useCallback(
    (from: HTMLElement) => {
      latest.current += 1
      returnTo.current = from
      setAnswerId?.(messageId)
      setPanel({ opened: null })
      setFocusRequest({ to: 'list' })
    },
    [messageId, setAnswerId],
  )

  const backToList = useCallback(() => {
    latest.current += 1
    setPanel({ opened: null })
    setFocusRequest({ to: 'line' })
  }, [])

  const close = useCallback(() => {
    latest.current += 1
    setPanel(null)
    const target = returnTo.current
    returnTo.current = null
    if (target?.isConnected === true) target.focus()
  }, [])

  const shownNumber = panel?.opened?.n
  const readAgain = useCallback(() => {
    if (shownNumber !== undefined) show(shownNumber)
  }, [show, shownNumber])

  // Closed by the opening of another answer's citation, which has the focus by then.
  const shown = conversation === null || conversation.answerId === messageId ? panel : null
  return {
    opened: shown?.opened ?? null,
    open,
    readAgain,
    close,
    titleRef,
    isOpen: shown !== null,
    openList,
    choose,
    backToList,
    lastShown,
    listTitleRef,
    lineRef,
    refused,
  }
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

/** Where an original is: in a base (`kb:read`), or attached to a conversation of mine (spec 017). */
export type OriginalPlace = { knowledgeBaseId: string } | { conversationId: string }

/** The download of an original (its right is checked by the server), saved as a file. */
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
    async (place: OriginalPlace, documentId: string, name: string) => {
      setState({ status: 'downloading' })
      try {
        const blob =
          'conversationId' in place
            ? await downloadAttachment(orgId, place.conversationId, documentId)
            : await downloadOriginal(orgId, place.knowledgeBaseId, documentId)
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
