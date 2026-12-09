import { useId } from 'react'
import type { Citation } from '../../lib/api'
import { CITATION_STATUS_MESSAGES, messageFor } from '../../lib/errors'
import { formatAddress } from '../../lib/knowledgeBases'
import { type CitationViewer, type OpenedCitation, useOriginalDownload } from './useCitationViewer'

interface Props {
  orgId: string
  /** The verified citations of the answer (`final`), in its order. */
  citations: readonly Citation[]
  /** `useCitationViewer` of the same answer (shared with the markers of `AnswerText`). */
  viewer: CitationViewer
}

/** « Contrat-A.pdf · Article 9 › page 4 », or the name alone. */
function label(name: string, address: string): string {
  return address === '' ? name : `${name} · ${address}`
}

/**
 * The numbered citations of an answer (FR-49, FR-70, AC-84): each one is a button, so it opens
 * with the keyboard; opening it asks the server again (`viewer.open`), and shows the passage read
 * at that instant, its document and address, and « Télécharger l'original ». A deleted document
 * or a removed access shows its message without any text of the passage. Everything that comes
 * from the documents is untrusted (FR-59, AC-75): React text only.
 */
export function Citations({ orgId, citations, viewer }: Props) {
  const baseId = useId()
  const { opened } = viewer

  return (
    <ol aria-label="Citations" className="mt-2 space-y-1 text-sm">
      {citations.map((c) => {
        const isOpen = opened !== null && opened.n === c.n
        const regionId = `${baseId}-${c.n}`
        return (
          <li key={c.n}>
            <button
              type="button"
              aria-expanded={isOpen}
              aria-controls={isOpen ? regionId : undefined}
              onClick={() => (isOpen ? viewer.close() : viewer.open(c.n))}
              className="rounded px-1 text-left text-indigo-700 hover:bg-indigo-50 focus:outline-indigo-500"
            >
              <span className="font-medium">{`[${c.n}]`}</span>{' '}
              <span className="break-all">{label(c.document_name, formatAddress(c.address))}</span>
            </button>
            {isOpen && <OpenedPanel id={regionId} orgId={orgId} opened={opened} />}
          </li>
        )
      })}
    </ol>
  )
}

function OpenedPanel({ id, orgId, opened }: { id: string; orgId: string; opened: OpenedCitation }) {
  return (
    <div
      id={id}
      role="region"
      aria-label={`Citation ${opened.n}`}
      className="mt-1 space-y-1 rounded-lg border border-slate-200 bg-white p-3 text-slate-900"
    >
      <OpenedContent orgId={orgId} opened={opened} />
    </div>
  )
}

function OpenedContent({ orgId, opened }: { orgId: string; opened: OpenedCitation }) {
  if (opened.status === 'loading') {
    return <p className="text-slate-500">Ouverture de la citation…</p>
  }
  if (opened.status === 'error') {
    return (
      <p role="alert" className="text-red-600">
        {messageFor(opened.code)}
      </p>
    )
  }
  const { view } = opened
  if (view.status !== 'available') {
    // FR-49: nothing of the passage, only why it cannot be opened.
    return <p className="text-amber-700">{CITATION_STATUS_MESSAGES[view.status]}</p>
  }
  const { citation } = view
  const address = formatAddress(citation.address)
  return (
    <>
      <p className="font-medium break-all">{citation.document_name}</p>
      {address !== '' && <p className="text-xs text-slate-500">{address}</p>}
      <p className="whitespace-pre-wrap break-words">{citation.text}</p>
      <OriginalDownload orgId={orgId} citation={citation} />
    </>
  )
}

function OriginalDownload({ orgId, citation }: { orgId: string; citation: Citation }) {
  const { state, download } = useOriginalDownload(orgId)
  return (
    <div className="space-y-1">
      <button
        type="button"
        disabled={state.status === 'downloading'}
        onClick={() =>
          void download(citation.knowledge_base_id, citation.document_id, citation.document_name)
        }
        className="rounded border border-slate-300 px-2 py-1 text-xs disabled:opacity-50"
      >
        Télécharger l'original
      </button>
      {state.status === 'error' && (
        <p role="alert" className="text-red-600">
          {messageFor(state.code)}
        </p>
      )}
    </div>
  )
}
