import { useCallback, useLayoutEffect, useRef } from 'react'
import type { HistoryExchange, PastAnswer } from '../../lib/api'
import { Answer } from '../answer/Answer'
import { Gallery } from '../answer/Gallery'
import { AnswerCopy } from '../answer/AnswerCopy'
import { ANSWER_STOPPED, OUTCOME_MESSAGES, UNSOURCED } from '../../lib/errors'
import { PastMission } from './PastMission'
import { Sources } from './Sources'
import { useCitationViewer } from './useCitationViewer'

/** Spec 042 (FR-23): Forge keeps the site of a page, never the page. */
const PAGE_NOT_KEPT = "Cette page n'a pas été gardée."
const HIDDEN = "Cette réponse n'est plus affichée : l'une de ses sources ne vous est plus accessible."

export function PastExchanges({
  orgId, conversationId, exchanges, hasOlder, olderLoading, olderError, onOlder, canDownload, embedded = false,
}: {
  orgId: string
  conversationId: string
  exchanges: HistoryExchange[]
  hasOlder: boolean
  olderLoading: boolean
  olderError: boolean
  onOlder: () => Promise<void>
  canDownload: boolean
  embedded?: boolean
}) {
  const scroll = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const firstHeading = useRef<HTMLHeadingElement>(null)
  const before = useRef<{ height: number; top: number } | null>(null)
  const scroller = useCallback(() => embedded
    ? scroll.current?.closest<HTMLElement>('[data-conversation-thread]')
    : scroll.current, [embedded])
  // Opened on its last exchanges, as a conversation that goes on.
  useLayoutEffect(() => {
    const target = scroller()
    if (target) target.scrollTop = target.scrollHeight
  }, [scroller])
  useLayoutEffect(() => {
    const target = scroller()
    if (olderLoading || before.current === null || target === null || target === undefined) return
    target.scrollTop = before.current.top + target.scrollHeight - before.current.height
    before.current = null
    const focusTarget = button.current ?? firstHeading.current
    // Its own scroll would leave the place where the reader was.
    focusTarget?.focus({ preventScroll: true })
  }, [exchanges, olderLoading, scroller])
  const loadOlder = async () => {
    const target = scroller()
    if (target) before.current = { height: target.scrollHeight, top: target.scrollTop }
    await onOlder()
  }
  return <div ref={scroll} className={embedded ? "" : "min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]"}>
    <div className={embedded ? 'space-y-6 pb-6' : 'mx-auto max-w-180 space-y-6 px-4 py-6 split:px-7'}>
      {hasOlder && <button ref={button} type="button" disabled={olderLoading}
        onClick={() => void loadOlder()} className="min-h-11 rounded-lg border border-line px-4">
        {olderLoading ? 'Chargement...' : 'Messages plus anciens'}
      </button>}
      {olderError && <p role="alert">Impossible de charger les messages plus anciens. Réessayez.</p>}
      {exchanges.map((exchange, index) => <section key={exchange.position} className="space-y-3">
        <h2 ref={index === 0 ? firstHeading : undefined} tabIndex={-1} className="break-words font-semibold">{exchange.question}</h2>
        {exchange.page_site !== null && <p className="break-all text-sm text-muted">Page : {exchange.page_site}</p>}
        {exchange.mission && <PastMission mission={exchange.mission} />}
        {(!exchange.mission || exchange.mission.status === 'completed') &&
          <PastAnswerView orgId={orgId} conversationId={conversationId} answer={exchange.answer} canDownload={canDownload} />}
      </section>)}
    </div>
  </div>
}

function PastAnswerView({ orgId, conversationId, answer, canDownload }: {
  orgId: string; conversationId: string; answer: PastAnswer; canDownload: boolean
}) {
  const shown = answer.status === 'shown' ? answer : null
  const viewer = useCitationViewer(orgId, conversationId, shown?.message_id ?? '', shown?.citations)
  if (shown === null) {
    if (answer.status === 'hidden') return <p role="status">{HIDDEN}</p>
    if (answer.status === 'stopped') return <p>{ANSWER_STOPPED}</p>
    return <p>Aucun résultat</p>
  }
  if (shown.outcome !== null && shown.outcome !== 'answered' && shown.outcome !== 'unsourced') {
    return <p>{OUTCOME_MESSAGES[shown.outcome]}</p>
  }
  const numbers = shown.citations.map((source) => source.n)
  const onCite = (n: number, returnTo: HTMLElement) =>
    viewer.open(n, { returnTo, moveFocus: true })
  return <div className="space-y-3">
    {shown.outcome === 'unsourced' && <p className="text-sm text-warn">{UNSOURCED}</p>}
    <Answer text={shown.text} blocks={shown.blocks} citationNumbers={numbers}
      openNumber={viewer.opened?.n}
      onCite={onCite} />
    <Gallery orgId={orgId} blocks={shown.blocks} sources={shown.citations}
      openNumber={viewer.opened?.n} onCite={onCite} />
    <AnswerCopy text={shown.text} citationNumbers={[...numbers, ...shown.page_sources]} />
    <Sources orgId={orgId} sources={shown.citations} viewer={viewer} canDownload={canDownload} />
    {shown.page_sources.length > 0 && <p className="text-sm text-muted">
      {shown.page_sources.map((n) => `[${n}]`).join(' ')} {PAGE_NOT_KEPT}
    </p>}
  </div>
}
