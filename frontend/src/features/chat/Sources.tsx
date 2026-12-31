import { type KeyboardEvent, type ReactNode, useId, useLayoutEffect, useRef } from 'react'
import type { CitedSource, OutsideItem, ToolSource, WebSource } from '../../lib/api'
import { formatDrivePath } from '../../lib/drive'
import { formatDate, formatDateTime } from '../../lib/format'
import { formatAddress } from '../../lib/knowledgeBases'
import { OriginLink } from '../applications/Origin'
import { originLines, producerLine } from '../applications/originWords'
import { personalTitle } from '../../lib/personalSources'
import { BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { PersonalPassage, ToolPassage } from './OutsidePassage'
import { Passage } from './Passage'
import { WebPassage } from './WebPassage'
import {
  NO_OTHERS,
  type OtherSources,
  type SourceDocument,
  groupItems,
  groupPages,
  groupSources,
  groupTools,
  numbersOf,
  placeOf,
} from './groupSources'
import type { CitationViewer, OpenedCitation } from './useCitationViewer'
import { useIsWide } from './useIsWide'

interface Props {
  orgId: string
  /** The verified sources of the answer, in its order. */
  sources: readonly CitedSource[]
  /** What else it cites, numbered with them. */
  others?: OtherSources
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
export function Sources({ orgId, sources, others = NO_OTHERS, viewer, canDownload }: Props) {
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

  const count = sources.length + numbersOf(others).length
  if (count === 0) return null
  const title = `Sources (${count})`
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
            <OpenedSource
              key={opened.n}
              orgId={orgId}
              opened={opened}
              viewer={viewer}
              canDownload={canDownload}
              onBack={viewer.backToList}
              onClose={viewer.close}
            />
          ) : (
            <SourceList
              title={title}
              orgId={orgId}
              sources={sources}
              others={others}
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

/** The passage of a source, asked to the server, or what is kept of it with the answer. */
function OpenedSource({
  orgId,
  opened,
  viewer,
  canDownload,
  onBack,
  onClose,
}: Pick<Props, 'orgId' | 'viewer' | 'canDownload'> & {
  opened: OpenedCitation
  onBack?: () => void
  onClose?: () => void
}) {
  const { titleRef } = viewer
  if (opened.status === 'web') {
    return (
      <WebPassage source={opened.source} titleRef={titleRef} onBack={onBack} onClose={onClose} />
    )
  }
  if (opened.status === 'tool') {
    return (
      <ToolPassage source={opened.source} titleRef={titleRef} onBack={onBack} onClose={onClose} />
    )
  }
  if (opened.status === 'personal') {
    return (
      <PersonalPassage opened={opened} titleRef={titleRef} onBack={onBack} onClose={onClose} />
    )
  }
  return (
    <Passage
      orgId={orgId}
      opened={opened}
      titleRef={titleRef}
      canDownload={canDownload}
      conversationId={viewer.conversationId}
      onImageGone={viewer.readAgain}
      onBack={onBack}
      onClose={onClose}
    />
  )
}

function SourceList({
  title,
  orgId,
  sources,
  others = NO_OTHERS,
  viewer,
  canDownload,
  isWide,
}: Props & { title: string; isWide: boolean }) {
  const titleId = useId()
  const { opened, refused } = viewer
  // On a large screen, the passage takes the place of the list.
  const passageOf =
    isWide || opened === null
      ? null
      : {
          n: opened.n,
          passage: (
            <OpenedSource
              key={opened.n}
              orgId={orgId}
              opened={opened}
              viewer={viewer}
              canDownload={canDownload}
            />
          ),
        }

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
            passageOf={passageOf}
          />
        ))}
        {groupPages(others.pages).map((ofPage) => (
          <PageSources
            key={ofPage[0].address}
            sources={ofPage}
            viewer={viewer}
            passageOf={passageOf}
          />
        ))}
        {groupItems(others.items).map((ofItem) => (
          <PersonalSources
            key={ofItem[0].item_id}
            sources={ofItem}
            viewer={viewer}
            passageOf={passageOf}
          />
        ))}
        {groupTools(others.tools).map((ofTool) => (
          <ToolSources key={ofTool[0].n} sources={ofTool} viewer={viewer} passageOf={passageOf} />
        ))}
      </ul>
    </section>
  )
}

/** What is open under its line; null when it is not here. */
type PassageOf = { n: number; passage: ReactNode } | null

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
  passageOf: PassageOf
}) {
  const [source] = sources
  const { document_name: name, drive_path, origin = null } = source
  const path = drive_path === null ? '' : formatDrivePath(drive_path)
  return (
    <SourceGroup
      name={isRefused ? null : name}
      details={
        isRefused
          ? []
          : [path, placeOf(source) ?? '', ...(origin === null ? [] : [producerLine(origin), ...originLines(origin)])]
      }
      link={!isRefused && origin !== null && <OriginLink origin={origin} />}
      lines={sources.map(({ n, address }) => ({
        n,
        where: isRefused ? '' : formatAddress(address),
      }))}
      viewer={viewer}
      passageOf={passageOf}
    />
  )
}

/** A page of the web (spec 037, FR-11), never mistaken for a document. */
function PageSources({
  sources,
  viewer,
  passageOf,
}: {
  sources: readonly [WebSource, ...WebSource[]]
  viewer: CitationViewer
  passageOf: PassageOf
}) {
  const [{ title, site }] = sources
  return (
    <SourceGroup
      name={title || site}
      details={[`Web : ${site}`]}
      lines={sources.map(({ n, read_at }) => ({ n, where: `lue le ${formatDate(read_at)}` }))}
      viewer={viewer}
      passageOf={passageOf}
    />
  )
}

/** An email or an event (spec 044). In the history, only which of the two it is. */
function PersonalSources({
  sources,
  viewer,
  passageOf,
}: {
  sources: readonly [OutsideItem, ...OutsideItem[]]
  viewer: CitationViewer
  passageOf: PassageOf
}) {
  const { title, detail } = personalTitle(sources[0])
  return (
    <SourceGroup
      name={title}
      details={[detail]}
      lines={sources.map(({ n }) => ({ n, where: '' }))}
      viewer={viewer}
      passageOf={passageOf}
    />
  )
}

/** What an external tool answered (spec 044, FR-12), never mistaken for a document. */
function ToolSources({
  sources,
  viewer,
  passageOf,
}: {
  sources: readonly [ToolSource, ...ToolSource[]]
  viewer: CitationViewer
  passageOf: PassageOf
}) {
  const [{ server, tool }] = sources
  return (
    <SourceGroup
      name={server}
      details={[`Outil externe : ${tool}`]}
      lines={sources.map(({ n, called_at }) => ({
        n,
        where: `appelé le ${formatDateTime(called_at)}`,
      }))}
      viewer={viewer}
      passageOf={passageOf}
    />
  )
}

function SourceGroup({
  name,
  details,
  link,
  lines,
  viewer,
  passageOf,
}: {
  /** Null: out of reach. */
  name: string | null
  details: readonly string[]
  /** Where it may be read outside Forge. */
  link?: ReactNode
  lines: readonly { n: number; where: string }[]
  viewer: CitationViewer
  passageOf: PassageOf
}) {
  const nameId = useId()

  return (
    <li className="py-3">
      <div className="px-2 leading-snug wrap-anywhere">
        {name === null ? (
          <p id={nameId} className="text-warn">
            Document indisponible
          </p>
        ) : (
          <p id={nameId} className="font-semibold">
            {name}
          </p>
        )}
        {details.map(
          (detail) =>
            detail !== '' && (
              <p key={detail} className="text-sm text-muted">
                {detail}
              </p>
            ),
        )}
        {link}
      </div>
      <ul aria-labelledby={nameId} className="mt-1">
        {lines.map(({ n, where }) => {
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
