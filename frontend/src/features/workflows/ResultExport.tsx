import { useEffect, useId, useMemo, useRef } from 'react'
import type { ResultExportKind } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { BUTTON } from '../agents/styles'
import { ExportDialog } from './ExportDialog'
import { type Exporting, KIND_NAMES, contentOf, titleOf, useExport } from './useExport'

interface Props extends Exporting {
  /** `mayExportResults`: nothing for a Guest, nor when the organization stopped sending. */
  allowed: boolean
  text: string
  /** The numbers of its sources. */
  cited: readonly number[]
  /** The title proposed; otherwise the first one of the text. */
  title?: string
  /** The one that the person asked for (spec 044, Q6): a wish, offered first. */
  wished?: ResultExportKind | null
}

/**
 * Sending a result to Google (spec 022, FR-1, FR-13 to FR-15; spec 044, FR-8): « Google Docs »
 * always, « Google Sheets » when the result has a table. A result that the server says confidential
 * keeps its buttons, inactive, with the reason. The interface hides; the server decides.
 */
export function ResultExport({ allowed, ...result }: Props) {
  return allowed ? <Buttons {...result} /> : null
}

function Buttons({ text, cited, title, wished, check, send }: Omit<Props, 'allowed'>) {
  const content = { ...useMemo(() => contentOf(text), [text]), sources: new Set(cited).size }
  const exporting = useExport({ check, send })
  const { dialog, blocked } = exporting
  const reasonId = useId()
  const buttons = useRef(new Map<ResultExportKind, HTMLButtonElement>())
  const stopped = useRef<HTMLParagraphElement>(null)
  /** The button that opened the confirmation: the focus goes back to it when it closes. */
  const opener = useRef<ResultExportKind | null>(null)
  const isOpen = dialog !== null

  useEffect(() => {
    if (isOpen || opener.current === null) return
    const kind = opener.current
    opener.current = null
    if (stopped.current !== null) stopped.current.focus()
    else buttons.current.get(kind)?.focus()
  }, [isOpen, blocked])

  if (blocked === 'result_export_disabled' || blocked === 'result_access_lost') {
    return (
      <p ref={stopped} tabIndex={-1} className="text-pretty text-muted outline-none">
        {messageFor(blocked)}
      </p>
    )
  }
  const confidential = blocked === 'result_confidential'
  const kinds: ResultExportKind[] = content.tables > 0 ? ['document', 'spreadsheet'] : ['document']
  if (wished === 'spreadsheet') kinds.reverse()

  return (
    <div className="space-y-3 leading-normal">
      <div className="flex flex-wrap gap-x-3 gap-y-2">
        {kinds.map((kind) => (
          <button
            key={kind}
            ref={(element) => {
              if (element === null) buttons.current.delete(kind)
              else buttons.current.set(kind, element)
            }}
            type="button"
            aria-disabled={confidential}
            aria-describedby={confidential ? reasonId : undefined}
            onClick={() => {
              if (confidential) return
              opener.current = kind
              void exporting.open(kind)
            }}
            className={`${BUTTON} aria-disabled:cursor-default aria-disabled:text-muted`}
          >
            Envoyer vers {KIND_NAMES[kind]}
          </button>
        ))}
      </div>
      {confidential && (
        <p id={reasonId} className="text-sm text-pretty text-muted">
          {messageFor('result_confidential')}
        </p>
      )}
      {dialog !== null && (
        <ExportDialog
          key={dialog.kind}
          state={dialog}
          content={content}
          defaultTitle={title ?? titleOf(text)}
          onSend={(choice) => void exporting.confirm(choice)}
          onAuthorized={exporting.authorized}
          onClose={exporting.close}
        />
      )}
    </div>
  )
}
