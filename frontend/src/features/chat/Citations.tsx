import { useId } from 'react'
import type { Citation } from '../../lib/api'
import { formatPassageSource } from '../../lib/drive'
import { CITATION_STATUS_MESSAGES, messageFor } from '../../lib/errors'
import { Icon } from '../layout/Icon'
import { type CitationViewer, type OpenedCitation, useOriginalDownload } from './useCitationViewer'

interface Props {
  orgId: string
  /** The verified citations of the answer (`final`), in its order. */
  citations: readonly Citation[]
  /** `useCitationViewer` of the same answer (shared with the numbers in its text). */
  viewer: CitationViewer
  /** Offers « Télécharger l'original »: `knowledge_bases:use`, without which it is refused. */
  canDownload: boolean
}

/** The citations under an answer, with how many were verified; nothing without any. */
export function VerifiedCitations(props: Props) {
  const count = props.citations.length
  if (count === 0) return null
  return (
    <>
      <p className="mt-4 mb-1 text-sm text-muted">
        {count > 1 ? `${count} citations vérifiées` : 'Citation vérifiée'}
      </p>
      <Citations {...props} />
    </>
  )
}

/**
 * The numbered citations of an answer (FR-49, FR-70, AC-84): each one is a button, so it opens
 * with the keyboard; opening it asks the server again (`viewer.open`), and shows the passage read
 * at that instant, its document and address, and « Télécharger l'original » (an uploaded document
 * only: the address of a Drive one starts with its path in the mounted folder). A deleted document
 * or a removed access shows its message without any text of the passage. Everything that comes
 * from the documents is untrusted (FR-59, AC-75): React text only. An opened citation is titled
 * « Citation n » (focusable, T085) and closes with its « Fermer » button, Escape or its button in
 * the list; the focus then goes back to what opened it.
 *
 * On a large screen, the opened citation lies over the right part of the chat (`ChatFrame`), which
 * is its nearest positioned ancestor: nothing between the two may be positioned. `data-source` tells
 * the frame to make room for it.
 */
export function Citations({ orgId, citations, viewer, canDownload }: Props) {
  const baseId = useId()
  const { opened } = viewer

  return (
    <ol
      aria-label="Citations"
      // From the passage, and from the button of the list that opened it.
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || opened === null) return
        e.stopPropagation()
        viewer.close()
      }}
      className="space-y-1 text-[0.9375rem] leading-normal"
    >
      {citations.map((c) => {
        const isOpen = opened !== null && opened.n === c.n
        const regionId = `${baseId}-${c.n}`
        const address = formatPassageSource(c)
        return (
          <li key={c.n}>
            <button
              type="button"
              aria-expanded={isOpen}
              aria-controls={isOpen ? regionId : undefined}
              onClick={(e) =>
                isOpen
                  ? viewer.close()
                  : viewer.open(c.n, { returnTo: e.currentTarget, moveFocus: false })
              }
              className={`relative flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-control ${isOpen ? 'bg-control' : ''}`}
            >
              <span
                className={`grid h-6.5 min-w-6.5 shrink-0 place-items-center rounded border px-1.5 text-sm font-semibold ${
                  isOpen ? 'border-brand bg-brand text-on-brand' : 'border-edge'
                }`}
              >
                <span>
                  <span className="sr-only">[</span>
                  {c.n}
                  <span className="sr-only">]</span>
                </span>
              </span>{' '}
              <span className="min-w-0 break-words">
                {c.document_name}
                {address !== '' && (
                  <>
                    {' '}
                    <span className="text-muted">{`· ${address}`}</span>
                  </>
                )}
              </span>
            </button>
            {isOpen && (
              <OpenedPanel
                id={regionId}
                orgId={orgId}
                opened={opened}
                viewer={viewer}
                canDownload={canDownload}
              />
            )}
          </li>
        )
      })}
    </ol>
  )
}

function OpenedPanel({
  id,
  orgId,
  opened,
  viewer,
  canDownload,
}: {
  id: string
  orgId: string
  opened: OpenedCitation
  viewer: CitationViewer
  canDownload: boolean
}) {
  const titleId = `${id}-title`
  const { state, download } = useOriginalDownload(orgId)
  const citation =
    opened.status === 'ready' && opened.view.status === 'available' ? opened.view.citation : null
  const address = citation === null ? '' : formatPassageSource(citation)

  return (
    <div
      id={id}
      data-source
      role="region"
      aria-labelledby={titleId}
      className="mt-2 mb-4 flex flex-col overflow-hidden rounded-lg border border-line bg-desk split:absolute split:inset-y-0 split:right-0 split:z-1 split:m-0 split:w-(--source) split:rounded-none split:border-0 split:border-l"
    >
      <div className="flex min-h-19 shrink-0 items-center gap-3 border-b border-line px-4 py-3 split:px-6 split:py-1.5">
        <div className="min-w-0 flex-1">
          <p
            id={titleId}
            ref={viewer.titleRef}
            tabIndex={-1}
            className="-mx-1 w-fit rounded-sm px-1 text-[0.8125rem] leading-snug text-muted outline-offset-0"
          >
            {`Citation ${opened.n}`}
          </p>
          {citation !== null && (
            <>
              <p className="leading-snug font-semibold break-words">{citation.document_name}</p>
              {address !== '' && (
                <p className="text-sm leading-snug break-words text-muted">{address}</p>
              )}
            </>
          )}
        </div>
        {/* Forge keeps no copy of a Drive file: nothing to download (spec 006, FR-49). */}
        {canDownload && citation !== null && citation.drive_path === null && (
          <button
            type="button"
            aria-label="Télécharger l'original"
            title="Télécharger l'original"
            disabled={state.status === 'downloading'}
            onClick={() =>
              void download(citation.knowledge_base_id, citation.document_id, citation.document_name)
            }
            className="grid size-11 shrink-0 cursor-pointer place-items-center rounded-full bg-control hover:bg-control-hover disabled:cursor-default disabled:opacity-50"
          >
            <Icon name="download" />
          </button>
        )}
        <button
          type="button"
          onClick={viewer.close}
          aria-label={`Fermer la citation ${opened.n}`}
          className="min-h-11 shrink-0 cursor-pointer rounded-full bg-control px-4 text-[0.9375rem] font-medium hover:bg-control-hover"
        >
          Fermer
        </button>
      </div>
      {state.status === 'error' && (
        <p role="alert" className="border-b border-line px-4 py-3 text-danger split:px-6">
          {messageFor(state.code)}
        </p>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-4 split:px-6 split:py-7">
        <OpenedContent opened={opened} />
      </div>
    </div>
  )
}

function OpenedContent({ opened }: { opened: OpenedCitation }) {
  if (opened.status === 'loading') {
    return <p className="text-muted">Ouverture de la citation…</p>
  }
  if (opened.status === 'error') {
    return (
      <p role="alert" className="text-danger">
        {messageFor(opened.code)}
      </p>
    )
  }
  const { view } = opened
  if (view.status !== 'available') {
    // FR-49: nothing of the passage, only why it cannot be opened.
    return <p className="text-warn">{CITATION_STATUS_MESSAGES[view.status]}</p>
  }
  return (
    <div className="mx-auto max-w-150 bg-paper px-6 py-8 font-serif text-base leading-[1.75] text-paper-ink shadow-md split:min-h-120 split:px-14 split:py-13">
      <p className="break-words whitespace-pre-wrap">
        <span className="highlighter motion-safe:animate-mark">{view.citation.text}</span>
      </p>
    </div>
  )
}
