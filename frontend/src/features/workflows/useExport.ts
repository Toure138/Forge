import { useCallback, useMemo, useRef, useState } from 'react'
import {
  ApiError,
  type ResultExportCheck,
  type ResultExportKind,
  type WorkflowFinal,
  checkResultExport,
  exportResult,
} from '../../lib/api'
import { exportFileUrl } from '../../lib/drive'
import { type Block, readAnswer } from '../answer/readAnswer'

/** FR-3. */
export const TITLE_MAX = 200

export const KIND_NAMES: Readonly<Record<ResultExportKind, string>> = {
  document: 'Google Docs',
  spreadsheet: 'Google Sheets',
}

/** Why the result cannot leave Forge, as the server says it (FR-13, FR-14). */
export type ExportBlock = NonNullable<ResultExportCheck['reason']>

/** What a confirmation asks for (FR-2, FR-3, FR-9). */
export interface ExportChoice {
  title: string
  withSources: boolean
}

export type ExportDialogState =
  | { phase: 'checking'; kind: ResultExportKind }
  /** `failure`: the code of the last refusal, said in the confirmation, which stays open. */
  | { phase: 'ready'; kind: ResultExportKind; authorized: boolean; failure: string | null }
  | { phase: 'sending'; kind: ResultExportKind; authorized: boolean }
  /** `url`: validated, or null when the address given is not that of a file of this kind. */
  | { phase: 'done'; kind: ResultExportKind; url: URL | null }

/** What the confirmation says the file will hold; the server counts the same way (plan P4). */
export interface ResultContent {
  sections: number
  tables: number
  sources: number
}

/** Codes that ask for the authorization to be given, or given again (FR-22). */
const NEEDS_AUTHORIZATION = new Set(['export_not_authorized', 'export_reconnect_required'])

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

function count(blocks: readonly Block[], type: 'heading' | 'table'): number {
  let found = 0
  for (const block of blocks) {
    if (block.type === type) found += 1
    if (block.type === 'quote') found += count(block.blocks, type)
    if (block.type === 'list') {
      for (const item of block.items) found += count(item.blocks, type)
    }
  }
  return found
}

/**
 * Headings and tables of the text as the screen reads it; a chart is drawn from one of them. The
 * sources are the distinct numbers cited, as the server counts them (two passages may share one).
 */
export function contentOf(final: WorkflowFinal): ResultContent {
  const blocks = readAnswer(final.text).map((read) => read.block)
  return {
    sections: count(blocks, 'heading'),
    tables: count(blocks, 'table'),
    sources: new Set([...final.citations, ...final.email_sources, ...final.event_sources].map((cited) => cited.n)).size,
  }
}

/**
 * Sending a result to Google (spec 022). The server decides everything: `open` asks it whether this
 * result may leave (without calling Google), `send` sends one confirmation, once, with a new
 * `confirmation_id` (FR-6). A refusal keeps the confirmation open with its message, never sent again
 * alone (Q8). A confidential result, or the organization that stops sending, is kept for the page.
 */
export function useExport(orgId: string, runId: string, final: WorkflowFinal) {
  const [dialog, setDialog] = useState<ExportDialogState | null>(null)
  const [blocked, setBlocked] = useState<ExportBlock | null>(null)
  const content = useMemo(() => contentOf(final), [final])
  /** One sending at a time, whatever the clicks (FR-6). */
  const busy = useRef(false)
  /** Each opening makes the answers of the previous one obsolete. */
  const opening = useRef(0)

  const block = useCallback((reason: ExportBlock) => {
    setBlocked(reason)
    setDialog(null)
  }, [])

  const open = useCallback(
    async (kind: ResultExportKind): Promise<void> => {
      const mine = ++opening.current
      setDialog({ phase: 'checking', kind })
      let check: ResultExportCheck | null = null
      let failure: string | null = null
      try {
        check = await checkResultExport(orgId, runId)
      } catch (error) {
        failure = codeOf(error)
      }
      if (opening.current !== mine) return
      if (check !== null && !check.allowed && check.reason !== null) {
        block(check.reason)
        return
      }
      // Unknown: the sending itself will tell.
      setDialog({ phase: 'ready', kind, authorized: check?.authorized ?? true, failure })
    },
    [orgId, runId, block],
  )

  const close = useCallback(() => {
    if (busy.current) return
    opening.current += 1
    setDialog(null)
  }, [])

  const send = useCallback(
    async ({ title, withSources }: ExportChoice): Promise<void> => {
      if (busy.current || dialog === null || dialog.phase === 'checking') return
      if (dialog.phase === 'done' || dialog.phase === 'sending') return
      const { kind, authorized } = dialog
      busy.current = true
      setDialog({ phase: 'sending', kind, authorized })
      try {
        const done = await exportResult(orgId, runId, {
          kind,
          title: title.trim(),
          with_sources: kind === 'document' && withSources,
          confirmation_id: crypto.randomUUID(),
          result: final,
        })
        setDialog({ phase: 'done', kind, url: exportFileUrl(done.url, kind) })
      } catch (error) {
        const code = codeOf(error)
        if (code === 'result_confidential' || code === 'result_export_disabled') block(code)
        else {
          const stillAuthorized = !NEEDS_AUTHORIZATION.has(code)
          setDialog({ phase: 'ready', kind, authorized: stillAuthorized, failure: code })
        }
      } finally {
        busy.current = false
      }
    },
    [orgId, runId, final, dialog, block],
  )

  /** The authorization was given in the window apart: the next sending will not ask for it. */
  const authorized = useCallback(() => {
    setDialog((now) =>
      now?.phase === 'ready' ? { ...now, authorized: true, failure: null } : now,
    )
  }, [])

  return { dialog, blocked, content, open, close, send, authorized }
}
