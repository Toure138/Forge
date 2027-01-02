import { useCallback, useContext, useLayoutEffect, useMemo, useRef } from 'react'
import {
  type CalculationRef, type HistoryExchange, type PastAnswer, type ResultExportKind, checkMissionExport,
  checkResultFile, downloadResultFile, exportMission,
} from '../../lib/api'
import { Answer } from '../answer/Answer'
import { ChartAsked } from '../answer/answerBlocks'
import { asksForChart } from '../answer/asksForChart'
import { Gallery } from '../answer/Gallery'
import { AnswerCopy } from '../answer/AnswerCopy'
import { MakeAssistantButton } from './MakeAssistantButton'
import { CalculatedNumbers } from '../answer/calculated'
import { ResultFiles } from '../files/ResultFiles'
import { ResultExportAllowed } from '../files/allowed'
import { ResultExport } from '../workflows/ResultExport'
import { ANSWER_STOPPED, OUTCOME_MESSAGES, UNSOURCED } from '../../lib/errors'
import { ACTION_LABELS, MESSAGE_MODE_LABELS, SCREEN_LABELS } from '../../lib/forge'
import { modelRefLabel } from '../../lib/models'
import { Calculations } from './Calculations'
import { PastMission } from './PastMission'
import { MissionEmails } from './MissionEmails'
import { NotCalled, SentToWeb } from './SentToWeb'
import { Sources } from './Sources'
import { numbersOf, othersOf } from './groupSources'
import { useCalculations } from './useCalculations'
import { useCitationViewer } from './useCitationViewer'

const NONE: readonly CalculationRef[] = []

/** Spec 042 (FR-23): Forge keeps the site of a page, never the page. */
const PAGE_NOT_KEPT = "Cette page n'a pas été gardée."
const HIDDEN = "Cette réponse n'est plus affichée : l'une de ses sources ne vous est plus accessible."

export function PastExchanges({
  orgId, conversationId, exchanges, hasOlder, olderLoading, olderError, onOlder, canDownload, givesResults = false, embedded = false,
}: {
  orgId: string
  conversationId: string
  exchanges: HistoryExchange[]
  hasOlder: boolean
  olderLoading: boolean
  olderError: boolean
  onOlder: () => Promise<void>
  canDownload: boolean
  /** Of the Analyst or of Missions: each result can become a file (spec 036). */
  givesResults?: boolean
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
      {exchanges.map((exchange, index) => <ChartAsked key={exchange.position} value={asksForChart(exchange.question)}><section className="space-y-3">
        <h2 ref={index === 0 ? firstHeading : undefined} tabIndex={-1} className="break-words font-semibold">{exchange.question}</h2>
        {exchange.mode != null && <p className="wrap-anywhere text-sm text-muted">{treatedAs(exchange)}</p>}
        {exchange.page_site !== null && <p className="break-all text-sm text-muted">Page : {exchange.page_site}</p>}
        {exchange.mission && <PastMission orgId={orgId} mission={exchange.mission} />}
        {exchange.mode !== 'action' && (!exchange.mission || exchange.mission.status === 'completed') &&
          <PastAnswerView orgId={orgId} conversationId={conversationId} answer={exchange.answer} missionId={exchange.mission?.mission_id}
            slides={exchange.mission?.slides} deposit={exchange.mission?.deposit} emails={exchange.mission?.emails} canDownload={canDownload}
            givesResults={givesResults || exchange.mode === 'analysis' || exchange.mode === 'mission'}
            promisesSources={exchange.mode !== 'direct'} makesAssistant={exchange.mode === 'question'} />}
      </section></ChartAsked>)}
    </div>
  </div>
}

/** Spec 040: how a message of a discussion with « Forge » was answered; the names are plain text. */
function treatedAs({ mode, model, agent, action }: HistoryExchange): string {
  if (mode == null) return ''
  const label = MESSAGE_MODE_LABELS[mode]
  if (mode === 'action') {
    if (action == null) return label
    const what = action.screen === null ? ACTION_LABELS[action.kind] : SCREEN_LABELS[action.screen]
    return `${label} : ${what}`
  }
  if (mode === 'agent') return agent?.name == null ? label : `${label} : ${agent.name}`
  return model == null ? label : `${label} · ${modelRefLabel(model)}`
}

function PastAnswerView({ orgId, conversationId, answer, missionId, slides, deposit, emails, canDownload, givesResults, promisesSources, makesAssistant }: {
  orgId: string; conversationId: string; answer: PastAnswer; missionId?: string; slides?: boolean
  deposit?: ResultExportKind | null
  emails?: boolean
  canDownload: boolean; givesResults: boolean
  /** Not a direct answer, which reads nothing. */
  promisesSources: boolean
  /** « Fais-en un assistant » (spec 049), where the discussion offers it. */
  makesAssistant: boolean
}) {
  const shown = answer.status === 'shown' ? answer : null
  const mayExport = useContext(ResultExportAllowed)
  const web = shown?.web ?? null
  const outside = shown?.outside ?? null
  const others = useMemo(() => othersOf(web, outside, missionId), [web, outside, missionId])
  const viewer = useCitationViewer(orgId, conversationId, shown?.message_id ?? '', shown?.citations, others)
  const refs = shown?.calculations ?? NONE
  const messageId = shown?.message_id ?? null
  const of = missionId !== undefined ? { missionId } : messageId === null ? null : { conversationId, messageId }
  const calculations = useCalculations(refs)
  const calculated = useMemo(() => new Set(refs.map(({ n }) => n)), [refs])
  if (shown === null) {
    if (answer.status === 'hidden') return <p role="status">{HIDDEN}</p>
    if (answer.status === 'stopped') return <p>{ANSWER_STOPPED}</p>
    return <p>Aucun résultat</p>
  }
  if (shown.outcome === 'acted') return <p>{shown.text}</p>
  if (shown.outcome !== null && shown.outcome !== 'answered' && shown.outcome !== 'unsourced') {
    return <><p>{OUTCOME_MESSAGES[shown.outcome]}</p>
      {of !== null && <Calculations orgId={orgId} of={of} calculations={calculations} />}<SentToWeb web={shown.web} /><NotCalled outside={outside} /></>
  }
  const numbers = [...shown.citations.map((source) => source.n), ...numbersOf(others)]
  const onCite = (n: number, returnTo: HTMLElement) =>
    calculations.has(n)
      ? calculations.open(n, returnTo)
      : viewer.open(n, { returnTo, moveFocus: true })
  return <CalculatedNumbers value={calculated}><div className="space-y-3">
    {promisesSources && shown.outcome === 'unsourced' && <p className="text-sm text-warn">{UNSOURCED}</p>}
    <Answer text={shown.text} blocks={shown.blocks} citationNumbers={[...numbers, ...calculated]}
      openNumber={viewer.opened?.n ?? calculations.opened?.n}
      onCite={onCite} />
    <Gallery orgId={orgId} blocks={shown.blocks} sources={shown.citations}
      openNumber={viewer.opened?.n} onCite={onCite} />
    <div className="flex flex-wrap gap-x-3 gap-y-2">
      <AnswerCopy text={shown.text} citationNumbers={[...numbers, ...calculated, ...shown.page_sources]} />
      {makesAssistant && messageId !== null && <MakeAssistantButton messageId={messageId} />}
    </div>
    {of !== null && <Calculations orgId={orgId} of={of} calculations={calculations} />}
    {givesResults && shown.outcome === 'answered' && shown.message_id !== null && <ResultFiles
      check={() => checkResultFile(orgId, conversationId, shown.message_id ?? '')}
      make={(format, choice) => downloadResultFile(orgId, conversationId, shown.message_id ?? '', { format, ...choice })}
      hasSources={numbers.length > 0 || refs.length > 0} slides={slides} />}
    {missionId !== undefined && shown.outcome === 'answered' && shown.message_id !== null && <ResultExport
      allowed={mayExport} text={shown.text} cited={[...numbers, ...calculated]} wished={deposit}
      check={() => checkMissionExport(orgId, conversationId, shown.message_id ?? '')}
      send={(sending) => exportMission(orgId, conversationId, shown.message_id ?? '', sending)} />}
    {missionId !== undefined && emails === true && <MissionEmails orgId={orgId} missionId={missionId} />}
    <SentToWeb web={shown.web} />
    <NotCalled outside={outside} />
    <Sources orgId={orgId} sources={shown.citations} others={others} viewer={viewer} canDownload={canDownload} />
    {shown.page_sources.length > 0 && <p className="text-sm text-muted">
      {shown.page_sources.map((n) => `[${n}]`).join(' ')} {PAGE_NOT_KEPT}
    </p>}
  </div></CalculatedNumbers>
}
