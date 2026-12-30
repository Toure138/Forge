import { type ReactNode, useMemo, useState } from 'react'
import { ANALYST_AGENT, type ConversationView, type AnalysisFinal } from '../../lib/api'
import {
  NO_MATCHING_DOCUMENT,
  PLAN_LIMIT_MESSAGES,
  messageFor,
} from '../../lib/errors'
import { AnalysisProgress } from './AnalysisProgress'
import { AnalysisResult } from './AnalysisResult'
import { MoreAbout } from '../layout/MoreAbout'
import { BasesChoice, ModelChoice } from './BasesAndModel'
import { NoSharedAgent } from './ChatFrame'
import { ConversationFrame, RequestTitle } from './ConversationFrame'
import { PlanCard } from './PlanCard'
import { useRefusalMessage } from './refusal'
import { Ending, Notices } from './TurnParts'
import { type AnalysisTurn, useAnalysis } from './useAnalysis'
import { useBasesAndModel } from './useBasesAndModel'
import { OpenedAnswerContext } from './useCitationViewer'
import { useFollowEnd } from './useFollowEnd'
import type { Opening } from './opening'

/**
 * A conversation with the Analyst (spec 012): each request gives a plan to approve, then a result.
 * The bases and the model are chosen before the first request, as for `rag`.
 */
export function AnalystConversation({ orgId, initial, past, onNewConversation, opening }: {
  orgId: string; initial?: ConversationView; past?: ReactNode; onNewConversation?: () => void
  opening?: Opening
}) {
  const analysis = useAnalysis(orgId, initial)
  const choice = useBasesAndModel(orgId, ANALYST_AGENT)
  const { turns, isBusy, model, refusal } = analysis
  const refusalMessage = useRefusalMessage()
  const follow = useFollowEnd(turns, refusal)
  const [answerId, setAnswerId] = useState<string | null>(null)
  const openedAnswer = useMemo(() => ({ answerId, setAnswerId }), [answerId])

  if (analysis.forbidden) return <NoSharedAgent />

  const started = model !== null

  return (
    <ConversationFrame
      title="Que voulez-vous comparer ou résumer ?"
      {...(opening === undefined
        ? {
            add: (
              <>
                <BasesChoice choice={choice} disabled={isBusy} />
                <MoreAbout about="l'Analyste" label="Comment ça marche">
                  <p>
                    L'Analyste propose d'abord un plan : vous voyez les documents à lire et le coût
                    maximal, puis vous décidez.
                  </p>
                </MoreAbout>
              </>
            ),
            needsChoice: true,
            chosen: choice.summary,
            modelChoice: <ModelChoice choice={choice} disabled={isBusy} />,
            scope: !initial && started && (
              <p className="break-all">Bases : {choice.names.join(', ')}</p>
            ),
          }
        : { first: opening.request, scope: opening.line })}
      canSend={(started || opening !== undefined || choice.canStart) && refusal?.code !== 'conversation_not_found' && refusal?.code !== 'conversation_deleted'}
      onSend={(text) => analysis.send(text, initial ? undefined : (opening?.start ?? choice.start))}
      onNew={() => {
        if (opening !== undefined) { opening.onNew(); return }
        if (onNewConversation) { onNewConversation(); return }
        analysis.reset()
        choice.reset()
      }}
      isEmpty={turns.length === 0 && !past}
      isBusy={isBusy}
      model={model}
      follow={follow}
    >
      <OpenedAnswerContext value={openedAnswer}>
        {past}
        {turns.map((turn) => (
          <div key={turn.id} data-turn className="mb-9 scroll-mt-6">
            <RequestTitle text={turn.request} />
            <div className="space-y-4">
              <Notices {...turn} />
              <Turn orgId={orgId} turn={turn} model={model?.display_name} analysis={analysis} />
            </div>
          </div>
        ))}
      </OpenedAnswerContext>
      {refusal !== null && (
        <p role="alert" className="text-pretty text-danger">
          {refusalMessage(refusal)}
        </p>
      )}
    </ConversationFrame>
  )
}

function Turn({
  orgId,
  turn: { state },
  model,
  analysis,
}: {
  orgId: string
  turn: AnalysisTurn
  model: string | undefined
  analysis: ReturnType<typeof useAnalysis>
}) {
  const refusalMessage = useRefusalMessage()
  switch (state.status) {
    case 'preparing':
    case 'reading':
      return (
        <AnalysisProgress
          key={state.status}
          stage={state.status === 'reading' ? 'analysis' : 'preparation'}
          progress={state.progress}
          stopping={state.status === 'reading' && state.stopping}
          onStop={() => void analysis.stop()}
        />
      )
    case 'planned':
      return (
        <PlanCard
          plan={state.plan}
          busy={state.busy}
          refusal={state.refusal}
          onApprove={(documentIds) => void analysis.approve(documentIds)}
          onRefuse={() => void analysis.refuse()}
        />
      )
    case 'finished':
      return state.final.outcome === 'no_documents' ? (
        <NothingToRead final={state.final} />
      ) : (
        <AnalysisResult
          orgId={orgId}
          conversationId={state.conversationId}
          documents={state.documents}
          final={state.final}
        />
      )
    case 'refused':
      return <Ending key="refused">Plan refusé. Aucun document n'a été lu en entier.</Ending>
    case 'replaced':
      return <p className="text-muted">Ce plan a été remplacé par votre demande suivante.</p>
    case 'stopped':
      return (
        <Ending key="stopped">
          {state.during === 'preparation'
            ? "La préparation du plan a été arrêtée. Aucun document n'a été lu en entier."
            : messageFor('analysis_stopped')}
        </Ending>
      )
    case 'failed':
      return (
        <Ending key="failed" failed>
          {refusalMessage(state, model)}
        </Ending>
      )
  }
}

/** FR-6: the server gives neither a plan nor a text. */
function NothingToRead({ final }: { final: AnalysisFinal }) {
  return (
    <>
      <Ending>{NO_MATCHING_DOCUMENT}</Ending>
      {final.limits.map((limit) => (
        <p key={limit} className="text-pretty text-warn">
          {PLAN_LIMIT_MESSAGES[limit]}
        </p>
      ))}
      <p className="text-pretty text-muted">
        Reformulez votre demande, ou commencez une nouvelle conversation avec d'autres bases.
      </p>
    </>
  )
}
