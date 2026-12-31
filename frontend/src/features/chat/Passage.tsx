import { type RefObject, useRef } from 'react'
import type { Citation, SourcePreview } from '../../lib/api'
import { formatPassageSource } from '../../lib/drive'
import { CITATION_STATUS_MESSAGES, messageFor } from '../../lib/errors'
import { OriginLink } from '../applications/Origin'
import { originLines, producerLine } from '../applications/originWords'
import { BUTTON, ROUND_BUTTON } from '../agents/styles'
import { OpenInDrive } from '../drive/OpenInDrive'
import { Icon } from '../layout/Icon'
import { EnlargeButton } from '../previews/PreviewDialog'
import { PreviewImage } from '../previews/PreviewImage'
import { sourceLabel } from '../previews/previewLabel'
import { PassageFrame, PassagePaper } from './PassageFrame'
import { placeOf } from './groupSources'
import { type OpenedDocument, type OriginalPlace, useOriginalDownload } from './useCitationViewer'

interface Props {
  orgId: string
  opened: OpenedDocument
  /** « Source n », which takes the focus. */
  titleRef: RefObject<HTMLParagraphElement | null>
  /** Offers the original document: `knowledge_bases:use`, without which it is refused. */
  canDownload: boolean
  /** The conversation of an attached file: its original is always the person's own (spec 017). */
  conversationId?: string
  /** Its image was refused, though the source was given: the source is to be read again. */
  onImageGone?: () => void
  /** Alone in its panel: back to the list, and close it all. Under its line, neither. */
  onBack?: () => void
  onClose?: () => void
}

/**
 * The passage of a source, read again by the server at this opening (FR-49), with its document, its
 * place, its base, and a way to the original: a download, or « Ouvrir dans Drive » for a document
 * that Forge has no copy of (spec 026, FR-9). Refused or gone: its message, and nothing of the
 * document. All of it is untrusted (FR-59, AC-75): React text only.
 */
export function Passage({
  orgId,
  opened,
  titleRef,
  canDownload,
  conversationId,
  onImageGone,
  onBack,
  onClose,
}: Props) {
  const { state, download } = useOriginalDownload(orgId)
  // Once: a source that is still given, without its image, is shown without it.
  const hasReadAgain = useRef(false)
  const pageView = useRef<HTMLDivElement>(null)
  const onGone = () => {
    if (hasReadAgain.current) return
    hasReadAgain.current = true
    // The button of the image leaves with it: its focus goes to the title.
    if (pageView.current?.contains(document.activeElement)) titleRef.current?.focus()
    onImageGone?.()
  }
  const citation =
    opened.status === 'ready' && opened.view.status === 'available' ? opened.view.citation : null
  const place = citation === null ? '' : formatPassageSource(citation)
  const from = citation === null ? null : placeOf(citation)
  const original = canDownload || citation?.attachment === true ? citation : null
  const kbId = original?.knowledge_base_id ?? null
  let copy: OriginalPlace | null = null
  if (original?.attachment === true) {
    if (conversationId !== undefined) copy = { conversationId }
  } else if (kbId !== null && original?.drive_path === null) copy = { knowledgeBaseId: kbId }

  return (
    <PassageFrame
      n={opened.n}
      titleRef={titleRef}
      onBack={onBack}
      onClose={onClose}
      about={
        citation !== null && (
          <div className="leading-snug wrap-anywhere">
            <p className="font-semibold">{citation.document_name}</p>
            {place !== '' && <p className="text-sm text-muted">{place}</p>}
            {from !== null && <p className="text-sm text-muted">{from}</p>}
            {citation.origin != null && (
              <div className="text-sm text-muted">
                <p>{producerLine(citation.origin)}</p>
                {originLines(citation.origin).map((line) => (
                  <p key={line}>{line}</p>
                ))}
                <OriginLink origin={citation.origin} />
              </div>
            )}
          </div>
        )
      }
      actions={
        original !== null &&
        copy !== null && (
          <button
            type="button"
            aria-label="Télécharger l'original"
            title="Télécharger l'original"
            // Not `disabled` while it downloads: the focus would be lost, and « Échap » with it.
            aria-disabled={state.status === 'downloading'}
            onClick={() => {
              if (state.status === 'downloading') return
              void download(copy, original.document_id, original.document_name)
            }}
            className={`${ROUND_BUTTON} aria-disabled:cursor-default aria-disabled:opacity-50`}
          >
            <Icon name="download" />
          </button>
        )
      }
      notices={
        <>
          {original !== null && kbId !== null && original.drive_path !== null && (
            <div className="shrink-0 border-b border-line px-4 py-3 text-[0.9375rem] split:px-6">
              <OpenInDrive
                orgId={orgId}
                kbId={kbId}
                documentId={original.document_id}
                name={original.document_name}
              />
            </div>
          )}
          {original !== null && state.status === 'error' && (
            <p role="alert" className="border-b border-line px-4 py-3 text-danger split:px-6">
              {messageFor(state.code)}
            </p>
          )}
        </>
      }
    >
      {citation !== null && opened.status === 'ready' && opened.view.preview != null && (
        <PageView
          boxRef={pageView}
          orgId={orgId}
          citation={citation}
          preview={opened.view.preview}
          onGone={onGone}
        />
      )}
      <PassageText opened={opened} />
    </PassageFrame>
  )
}

const UNAVAILABLE = (
  <p className="text-sm text-muted">Aperçu indisponible pour cette page.</p>
)

/** The page that holds the passage, or the photo itself (spec 028, FR-11, FR-12). */
function PageView({
  boxRef,
  orgId,
  citation,
  preview: { image, label: kind, page },
  onGone,
}: {
  boxRef: RefObject<HTMLDivElement | null>
  orgId: string
  citation: Citation
  preview: SourcePreview
  onGone: () => void
}) {
  const label = sourceLabel(kind, page, citation.document_name)
  return (
    <div ref={boxRef} className="mx-auto mb-4 max-w-150 space-y-2">
      {image === null ? (
        UNAVAILABLE
      ) : (
        <>
          <PreviewImage
            orgId={orgId}
            image={image}
            label={label}
            maxHeight="60dvh"
            refused={UNAVAILABLE}
            onGone={onGone}
          />
          <EnlargeButton
            orgId={orgId}
            image={image}
            label={label}
            onGone={onGone}
            className={BUTTON}
          >
            Agrandir
          </EnlargeButton>
        </>
      )}
    </div>
  )
}

function PassageText({ opened }: { opened: OpenedDocument }) {
  if (opened.status === 'loading') {
    return <p className="text-muted">Ouverture de la source…</p>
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
  return <PassagePaper text={view.citation.text} />
}
