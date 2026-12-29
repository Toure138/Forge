import { type KeyboardEvent, type ReactNode, useId, useLayoutEffect, useRef } from 'react'
import type { CitedSource } from '../../lib/api'
import { formatDrivePath } from '../../lib/drive'
import { formatAddress } from '../../lib/knowledgeBases'
import { BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { Passage } from './Passage'
import { type SourceDocument, groupSources, placeOf } from './groupSources'
import type { CitationViewer } from './useCitationViewer'
import { useIsWide } from './useIsWide'

interface Props {
  orgId: string
  /** The verified sources of the answer, in its order. */
  sources: readonly CitedSource[]
  /** The hook of the same answer, given these sources (shared with the numbers in its text). */
  viewer: CitationViewer
  /** Offers the original of a document: `knowledge_bases:use`, without which it is refused. */
  canDownload: boolean
}

/**
 * « Sources (5) » under an answer, and what it opens (spec 026, FR-1 to FR-7): the sources by
 * document, then the passage of one of them; nothing without any source. Names, paths and titles
 * come from the documents: React text only (FR-59, AC-75).
 *
 * On a large screen, the list OR the passage lies over the right part of the frame (`ChatFrame`,
 * `WorkflowFrame`), its nearest positioned ancestor: nothing between the two may be positioned.
 * `data-source` tells the frame to make room for it. On a phone, the list is under the answer, and
 * the passage under its line. Both show the same state: turning the screen loses nothing.
 */
export function Sources({ orgId, sources, viewer, canDownload }: Props) {
  const isWide = useIsWide()
  const zoneId = useId()
  const { opened, isOpen, titleRef, listTitleRef } = viewer
  const hasFocus = useRef(false)

  // The passage has changed place with the size of the screen: it had the focus, it keeps it.
  useLayoutEffect(() => {
    if (!hasFocus.current || document.activeElement !== document.body) return
    const title = titleRef.current ?? listTitleRef.current
    title?.focus()
  }, [isWide, titleRef, listTitleRef])

  if (sources.length === 0) return null
  const title = `Sources (${sources.length})`
  const isListShown = isOpen && !(isWide && opened !== null)

  // From « Sources » too, where the focus may have stayed.
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== 'Escape' || !isOpen) return
    e.stopPropagation()
    viewer.close()
  }

  return (
    <div onKeyDown={onKeyDown} className="mt-3 leading-normal">
      <button
        type="button"
        aria-expanded={isListShown}
        aria-controls={isListShown ? zoneId : undefined}
        onClick={(e) => (isListShown ? viewer.close() : viewer.openList(e.currentTarget))}
        className={BUTTON}
      >
        <Icon name="journal" />
        {title}
      </button>
      {isOpen && (
        <div
          id={zoneId}
          data-source
          onFocus={() => (hasFocus.current = true)}
          onBlur={() => (hasFocus.current = false)}
          className="mt-2 flex flex-col overflow-hidden rounded-lg border border-line bg-page split:absolute split:inset-y-0 split:right-0 split:z-1 split:m-0 split:w-(--source) split:rounded-none split:border-0 split:border-l"
        >
          {isWide && opened !== null ? (
            <Passage
              key={opened.n}
              orgId={orgId}
              opened={opened}
              titleRef={titleRef}
              canDownload={canDownload}
              conversationId={viewer.conversationId}
              onImageGone={viewer.readAgain}
              onBack={viewer.backToList}
              onClose={viewer.close}
            />
          ) : (
            <SourceList
              title={title}
              orgId={orgId}
              sources={sources}
              viewer={viewer}
              canDownload={canDownload}
              isWide={isWide}
            />
          )}
        </div>
      )}
    </div>
  )
}

function SourceList({
  title,
  orgId,
  sources,
  viewer,
  canDownload,
  isWide,
}: Props & { title: string; isWide: boolean }) {
  const titleId = useId()
  const { opened, refused } = viewer

  return (
    <section aria-labelledby={titleId} className="flex min-h-0 flex-1 flex-col">
      <div className="flex min-h-19 shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-3 split:px-6">
        <p
          id={titleId}
          ref={viewer.listTitleRef}
          tabIndex={-1}
          className="-mx-1 rounded-sm px-1 font-semibold outline-offset-0"
        >
          {title}
        </p>
        <button
          type="button"
          onClick={viewer.close}
          aria-label="Fermer les sources"
          className={BUTTON}
        >
          Fermer
        </button>
      </div>
      <ul
        aria-label="Sources par document"
        className="min-h-0 flex-1 divide-y divide-line overflow-y-auto overscroll-contain px-2 text-[0.9375rem] split:px-4"
      >
        {groupSources(sources).map((document) => (
          <DocumentSources
            key={document.documentId}
            document={document}
            isRefused={refused.has(document.documentId)}
            viewer={viewer}
            // On a large screen, the passage takes the place of the list.
            passageOf={
              isWide || opened === null
                ? null
                : {
                    n: opened.n,
                    passage: (
                      <Passage
                        key={opened.n}
                        orgId={orgId}
                        opened={opened}
                        titleRef={viewer.titleRef}
                        canDownload={canDownload}
                        conversationId={viewer.conversationId}
                        onImageGone={viewer.readAgain}
                      />
                    ),
                  }
            }
          />
        ))}
      </ul>
    </section>
  )
}

/** A document, once, then its sources. Refused at its last opening: their numbers only (FR-7). */
function DocumentSources({
  document: { sources },
  isRefused,
  viewer,
  passageOf,
}: {
  document: SourceDocument
  isRefused: boolean
  viewer: CitationViewer
  /** What is open under its line; null when it is not here. */
  passageOf: { n: number; passage: ReactNode } | null
}) {
  const nameId = useId()
  const [source] = sources
  const { document_name: name, drive_path } = source
  const place = placeOf(source)
  const path = drive_path === null ? '' : formatDrivePath(drive_path)

  return (
    <li className="py-3">
      <div className="px-2 leading-snug wrap-anywhere">
        {isRefused ? (
          <p id={nameId} className="text-warn">
            Document indisponible
          </p>
        ) : (
          <>
            <p id={nameId} className="font-semibold">
              {name}
            </p>
            {path !== '' && <p className="text-sm text-muted">{path}</p>}
            {place !== null && <p className="text-sm text-muted">{place}</p>}
          </>
        )}
      </div>
      <ul aria-labelledby={nameId} className="mt-1">
        {sources.map(({ n, address }) => {
          const where = isRefused ? '' : formatAddress(address)
          const isShown = passageOf?.n === n
          return (
            <li key={n}>
              <button
                ref={n === viewer.lastShown ? viewer.lineRef : undefined}
                type="button"
                aria-expanded={passageOf === null ? undefined : isShown}
                onClick={() => (isShown ? viewer.backToList() : viewer.choose(n))}
                // `relative`: its hidden words must scroll with it.
                className={`relative flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-control ${isShown ? 'bg-control' : ''}`}
              >
                <span
                  className={`grid h-6.5 min-w-6.5 shrink-0 place-items-center rounded border px-1.5 text-sm font-semibold ${
                    isShown ? 'border-brand bg-brand text-on-brand' : 'border-edge'
                  }`}
                >
                  <span>
                    <span className="sr-only">Source</span> {n}
                  </span>
                </span>
                {where !== '' && (
                  <>
                    {' '}
                    <span className="min-w-0 wrap-anywhere text-muted">{where}</span>
                  </>
                )}
              </button>
              {isShown && (
                <div className="mt-1 mb-3 overflow-hidden rounded-lg border border-line">
                  {passageOf.passage}
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </li>
  )
}
