import { useLayoutEffect, useRef } from 'react'
import type { HistoryExchange, PastAnswer } from '../../lib/api'
import { Answer } from '../answer/Answer'
import { AnswerCopy } from '../answer/AnswerCopy'
import { ANSWER_STOPPED, OUTCOME_MESSAGES } from '../../lib/errors'
import { Sources } from './Sources'
import { useCitationViewer } from './useCitationViewer'

const HIDDEN = "Cette réponse n'est plus affichée : l'une de ses sources ne vous est plus accessible."

export function PastExchanges({
  orgId, conversationId, exchanges, hasOlder, olderLoading, olderError, onOlder, canDownload,
}: {
  orgId: string
  conversationId: string
  exchanges: HistoryExchange[]
  hasOlder: boolean
  olderLoading: boolean
  olderError: boolean
  onOlder: () => Promise<void>
  canDownload: boolean
}) {
  const scroll = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const firstHeading = useRef<HTMLHeadingElement>(null)
  const before = useRef<{ height: number; top: number } | null>(null)
  useLayoutEffect(() => {
    if (olderLoading || before.current === null || scroll.current === null) return
    scroll.current.scrollTop = before.current.top + scroll.current.scrollHeight - before.current.height
    before.current = null
    const target = button.current ?? firstHeading.current
    target?.focus()
  }, [exchanges, olderLoading])
  const loadOlder = async () => {
    if (scroll.current) before.current = { height: scroll.current.scrollHeight, top: scroll.current.scrollTop }
    await onOlder()
  }
  return <div ref={scroll} className="min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]">
    <div className="mx-auto max-w-180 space-y-6 px-4 py-6 split:px-7">
      {hasOlder && <button ref={button} type="button" disabled={olderLoading}
        onClick={() => void loadOlder()} className="min-h-11 rounded-lg border border-line px-4">
        {olderLoading ? 'Chargement...' : 'Messages plus anciens'}
      </button>}
      {olderError && <p role="alert">Impossible de charger les messages plus anciens. Réessayez.</p>}
      {exchanges.map((exchange, index) => <section key={exchange.position} className="space-y-3">
        <h2 ref={index === 0 ? firstHeading : undefined} tabIndex={-1} className="break-words font-semibold">{exchange.question}</h2>
        <PastAnswerView orgId={orgId} conversationId={conversationId} answer={exchange.answer} canDownload={canDownload} />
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
    return <p>Aucun r?sultat</p>
  }
  if (shown.outcome !== null && shown.outcome !== 'answered') return <p>{OUTCOME_MESSAGES[shown.outcome]}</p>
  const numbers = shown.citations.map((source) => source.n)
  return <div className="space-y-3">
    <Answer text={shown.text} blocks={shown.blocks} citationNumbers={numbers}
      openNumber={viewer.opened?.n}
      onCite={(n, marker) => viewer.open(n, { returnTo: marker, moveFocus: true })} />
    <AnswerCopy text={shown.text} citationNumbers={numbers} />
    <Sources orgId={orgId} sources={shown.citations} viewer={viewer} canDownload={canDownload} />
  </div>
}
