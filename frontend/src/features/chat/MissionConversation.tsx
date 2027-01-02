import { type ReactNode, useContext, useEffect, useMemo, useState } from 'react'
import {
  MISSION_AGENT,
  type MissionView,
  type PreparationCost,
  listPreparationCosts,
} from '../../lib/api'
import { MISSION_PROBLEM_MESSAGES, messageFor } from '../../lib/errors'
import { readCount } from '../../lib/format'
import { CANNOT_MAKE_ASSISTANT, ENDING_TITLES, MAKES_ASSISTANT, SIMPLE_REQUEST, allTasks } from '../../lib/missions'
import { formatSpending } from '../../lib/models'
import { useForgeNavigation } from '../../lib/forgeNavigation'
import { BUTTON } from '../agents/styles'
import { ChartAsked } from '../answer/answerBlocks'
import { asksForChart } from '../answer/asksForChart'
import { AnalysisResult } from './AnalysisResult'
import { BasesChoice, ModelChoice } from './BasesAndModel'
import { ChatDraftContext, DraftMemoryContext, type Making } from './chatDraft'
import { NoSharedAgent } from './ChatFrame'
import { ConversationFrame, RequestTitle } from './ConversationFrame'
import { Missing, MissionPlanCard, NotPossible, Understood } from './MissionPlanCard'
import { FoldedTasks, MissionTasks, Revisions } from './MissionTasks'
import { AfterResult, PastMission, Questions } from './PastMission'
import { useRefusalMessage } from './refusal'
import { type OnAnswer, Sending } from './SendingCard'
import { RunProgress } from './RunProgress'
import { TryAgain } from './TryAgain'
import { Ending, Notices } from './TurnParts'
import { useArrival } from './useArrival'
import { useBasesAndModel } from './useBasesAndModel'
import { FORGE_AGENT, RAG_AGENT } from './useChat'
import { OpenedAnswerContext } from './useCitationViewer'
import { useFollowEnd } from './useFollowEnd'
import { type MissionStart, type MissionState, type MissionTurn, useMission } from './useMission'

/**
 * A conversation with « Mission » (spec 033): each request gives a plan of several tasks to
 * approve, or questions; then the tasks are followed, and give one result. The bases and the model
 * are chosen before the first request, as for the Analyst.
 */
export function MissionConversation({ orgId, initial, past, onNewConversation }: {
  orgId: string; initial?: MissionStart; past?: ReactNode; onNewConversation?: () => void
}) {
  const mission = useMission(orgId, initial)
  const choice = useBasesAndModel(orgId, MISSION_AGENT)
  const costOf = usePreparationCosts(orgId)
  const { turns, isBusy, model, refusal } = mission
  const refusalMessage = useRefusalMessage()
  const follow = useFollowEnd(turns, refusal)
  const [answerId, setAnswerId] = useState<string | null>(null)
  const openedAnswer = useMemo(() => ({ answerId, setAnswerId }), [answerId])

  const [givenBack, setGivenBack] = useState<{ text: string } | null>(null)

  if (mission.forbidden) return <NoSharedAgent />

  const started = model !== null
  const automatic = initial?.automatic ?? false
  const send = async (text: string, modelId?: string) => {
    const start = initial ? undefined : { ...choice.start, ...(modelId && { modelId }) }
    if (!(await mission.send(text, start))) setGivenBack({ text })
  }
  const tryAgain = ({ id, request, state }: MissionTurn) =>
    state.status === 'failed' &&
    !isBusy && (
      <TryAgain
        code={state.code}
        onAgain={() => {
          mission.drop(id)
          void send(request)
        }}
        others={
          // Its model is fixed: another one starts again, with the questions already answered.
          initial || !turns.slice(0, -1).every(isQuestion)
            ? null
            : {
                orgId,
                target: { kind: 'builtin', name: MISSION_AGENT },
                knowledgeBaseIds: choice.chosen,
                failed: model?.id ?? null,
                onChoose: (modelId) => {
                  mission.reset()
                  choice.usable.select(modelId)
                  void send(turns.map((turn) => turn.request).join('\n\n'), modelId)
                },
              }
        }
      />
    )
  const cost = costOf(automatic ? AUTOMATIC : (model?.id ?? choice.usable.selected))

  return (
    <ConversationFrame
      title="Quelle mission confier à Forge ?"
      add={<BasesChoice choice={choice} disabled={isBusy} />}
      needsChoice
      chosen={choice.summary}
      modelChoice={<ModelChoice choice={choice} disabled={isBusy} />}
      scope={
        !initial && started && <p className="break-all">Bases : {choice.names.join(', ')}</p>
      }
      // FR-11: before the request is sent, and paid apart from the plan.
      footnote={
        cost === undefined ? undefined : `Préparation du plan : ${formatSpending(cost)} au plus`
      }
      canSend={
        (started || choice.canStart) &&
        refusal?.code !== 'conversation_not_found' &&
        refusal?.code !== 'conversation_deleted'
      }
      onSend={(text) => mission.send(text, initial ? undefined : choice.start)}
      onNew={() => {
        if (onNewConversation) {
          onNewConversation()
          return
        }
        mission.reset()
        choice.reset()
      }}
      isEmpty={turns.length === 0 && !past}
      isBusy={isBusy}
      model={model}
      follow={follow}
      givenBack={givenBack}
    >
      <OpenedAnswerContext value={openedAnswer}>
        {past}
        {turns.map((turn) => (
          <MissionExchange
            key={turn.id}
            orgId={orgId}
            turn={turn}
            mission={mission}
            tryAgain={turn === turns.at(-1) && tryAgain(turn)}
          />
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

function isQuestion({ state }: MissionTurn): boolean {
  return state.status === 'answered' && state.mission.status === 'asking'
}

type OnMake = ((asked: Making) => void) | null

/** A request and what came of it. `tryAgain`: under a failure. `line`, `onQuestion`, `onMake`: of a discussion with « Forge »
 * (spec 040), how it is treated, the question asked there when a plan is not needed, and the assistant
 * made there, null without the permission. */
export function MissionExchange({ orgId, turn, mission, line, tryAgain, onQuestion, onMake }: {
  orgId: string
  turn: MissionTurn
  mission: ReturnType<typeof useMission>
  line?: ReactNode
  tryAgain?: ReactNode
  onQuestion?: (request: string) => void
  onMake?: OnMake
}) {
  return (
    <div data-turn className="mb-9 scroll-mt-6">
      <RequestTitle text={turn.request} />
      <div className="space-y-4">
        {line}
        <Notices {...turn} />
        <Turn
          orgId={orgId}
          turn={turn}
          model={mission.model?.display_name}
          actions={mission}
          onQuestion={onQuestion}
          onMake={onMake}
        />
        {tryAgain}
      </div>
    </div>
  )
}

/** The model that prepares when Forge chooses them (spec 038). */
const AUTOMATIC = Symbol('automatic')

/** The most a preparation can cost with a model; unknown until read, or if it cannot be. */
function usePreparationCosts(orgId: string) {
  const [costs, setCosts] = useState<readonly PreparationCost[]>([])
  useEffect(() => {
    let active = true
    listPreparationCosts(orgId)
      .then((all) => active && setCosts(all))
      // The request itself then says what is wrong.
      .catch(() => {})
    return () => {
      active = false
    }
  }, [orgId])
  return (wanted: string | typeof AUTOMATIC | null) =>
    costs.find((one) => (wanted === AUTOMATIC ? one.automatic : one.model_id === wanted))
      ?.max_cost_usd
}

function Turn({ orgId, turn: { request, state }, model, actions, onQuestion, onMake }: {
  orgId: string
  turn: MissionTurn
  model: string | undefined
  actions: Pick<ReturnType<typeof useMission>, 'approve' | 'refuse' | 'answer' | 'stop'>
  onQuestion?: (request: string) => void
  onMake?: OnMake
}) {
  switch (state.status) {
    case 'resuming':
      return <p role="status">Chargement...</p>
    case 'preparing':
      return (
        <RunProgress
          title="Préparation du plan"
          step="Préparation du plan"
          details={[]}
          read={null}
          stopping={false}
          onStop={() => void actions.stop()}
          takesFocus={false}
        />
      )
    case 'planned':
      return (
        <MissionPlanCard
          // Another offer takes the focus again.
          key={state.mission.offer?.fingerprint}
          mission={state.mission}
          busy={state.busy}
          refusal={state.refusal}
          onApprove={(regular) => void actions.approve(regular)}
          onRefuse={() => void actions.refuse()}
        />
      )
    case 'answered':
      return state.mission.assistant ? (
        <ToMake asked={{ request, mission_id: state.mission.mission_id }} onMake={onMake} />
      ) : (
        <WithoutPlan orgId={orgId} request={request} mission={state.mission} onQuestion={onQuestion} />
      )
    case 'running':
      return (
        <Running
          state={state}
          onAnswer={(...given) => void actions.answer(...given)}
          onStop={() => void actions.stop()}
        />
      )
    case 'finished': {
      const { mission, revisions, redone, final } = state
      return (
        <ChartAsked value={asksForChart(request)}>
          <AnalysisResult
            orgId={orgId}
            conversationId={state.conversationId}
            documents={final.readings}
            documentsLabel="Documents de la mission"
            final={final}
            heading={ENDING_TITLES[final.ending]}
            missionId={mission.mission_id}
            slides={mission.slides}
            deposit={mission.deposit}
            emails={mission.emails ? (final.no_emails ?? 'prepared') : null}
          >
            <Missing findings={final.findings} expected={mission.expected_items} />
            <Revisions revisions={revisions} expected={mission.expected_items} />
            <FoldedTasks
              tasks={allTasks(mission.tasks, revisions)}
              states={final.states}
              redone={redone}
              open={final.states.some((state) => state === 'failed' || state === 'skipped')}
            />
            {final.ending === 'complete' && <AfterResult orgId={orgId} mission={mission} />}
          </AnalysisResult>
        </ChartAsked>
      )
    }
    case 'refused':
      return <Ending key="refused">Plan refusé.</Ending>
    case 'replaced':
      return <p className="text-muted">Ce plan a été remplacé par votre demande suivante.</p>
    case 'stopped':
      return (
        <Ending key="stopped">
          {state.during === 'preparation'
            ? 'La préparation du plan a été arrêtée.'
            : messageFor('mission_stopped')}
        </Ending>
      )
    case 'failed':
      return <Failed state={state} model={model} />
  }
}

/** An assistant is made with « Forge » (spec 060), with the request as it was written and the bases that were chosen. */
function ToMake({ asked, onMake }: { asked: Making; onMake?: OnMake }) {
  const zone = useArrival<HTMLDivElement>()
  const draft = useContext(ChatDraftContext)
  const shared = useContext(DraftMemoryContext)
  const navigation = useForgeNavigation()
  const memory = draft?.memory ?? shared
  const isHere = draft?.agents.some((agent) => agent.key === FORGE_AGENT) ?? false
  const elsewhere =
    memory !== null && navigation?.offers('agents') === true
      ? () => {
          memory.askMaking(asked)
          if (draft !== null && isHere) draft.choose(FORGE_AGENT, 'field')
          else navigation.open({ to: 'assistant', id: FORGE_AGENT })
        }
      : null
  const make = onMake === undefined ? elsewhere : onMake
  return (
    <div ref={zone} tabIndex={-1} className="scroll-my-6 space-y-4 outline-none">
      <p>{make === null ? CANNOT_MAKE_ASSISTANT : MAKES_ASSISTANT}</p>
      {make !== null && (
        <button type="button" onClick={() => make(asked)} className={BUTTON}>
          Créer l'assistant
        </button>
      )}
    </div>
  )
}

/** The questions of Forge, or why there is nothing to approve (FR-6, FR-9, FR-10). */
function WithoutPlan({ orgId, request, mission, onQuestion }: {
  orgId: string
  request: string
  mission: MissionView
  onQuestion?: (request: string) => void
}) {
  const draft = useContext(ChatDraftContext)
  const zone = useArrival<HTMLDivElement>()
  const { status, understanding, questions } = mission
  if (status !== 'asking' && status !== 'simple' && status !== 'impossible') {
    return <PastMission orgId={orgId} mission={mission} />
  }
  const hasDocuments = draft?.agents.some((agent) => agent.key === RAG_AGENT) ?? false
  const ask =
    onQuestion ??
    (draft !== null && hasDocuments
      ? () => {
          draft.memory.keepText(request)
          // Its bases are chosen again.
          draft.choose(RAG_AGENT, 'add')
        }
      : null)
  return (
    <div ref={zone} tabIndex={-1} className="scroll-my-6 space-y-4 outline-none">
      {status !== 'simple' && understanding !== null && <Understood of={understanding} />}
      {status === 'asking' && <Questions questions={questions} />}
      {status === 'simple' && <p className="text-pretty">{SIMPLE_REQUEST}</p>}
      <NotPossible mission={mission} />
      {status === 'simple' && ask !== null && (
        <button type="button" onClick={() => ask(request)} className={BUTTON}>
          {onQuestion === undefined ? 'Poser la question à Documents' : 'Poser la question'}
        </button>
      )}
    </div>
  )
}

function Running({ state: { mission, states, revisions, reads, redone, asked, stopping, notStopped }, onAnswer, onStop }: {
  state: Extract<MissionState, { status: 'running' }>
  onAnswer: OnAnswer
  onStop: () => void
}) {
  const refusalMessage = useRefusalMessage()
  const tasks = allTasks(mission.tasks, revisions)
  const running = tasks.filter((_, place) => states[place] === 'running')
  // Between two tasks, the next one: the words announced do not go back and forth.
  const next = tasks[states.indexOf('waiting')]
  const now = running.length > 0 || next === undefined ? running : [next]
  const counted = Object.values(reads)
  const read =
    counted.length === 0
      ? null
      : {
          done: counted.reduce((sum, one) => sum + one.done, 0),
          total: counted.reduce((sum, one) => sum + one.total, 0),
        }
  const over = states.filter((state) => state !== 'waiting' && state !== 'running').length
  const place = `${over} ${over > 1 ? 'tâches terminées' : 'tâche terminée'} sur ${tasks.length}`
  return (
    <>
      <RunProgress
        title="Mission en cours"
        step={now.map((task) => task.name).join(', ') || 'Vérification du résultat'}
        details={read === null ? [place] : [place, readCount(read.done, read.total)]}
        read={read}
        stopping={stopping}
        onStop={onStop}
        takesFocus
      />
      {notStopped !== null && (
        <p role="alert" className="text-danger">
          {refusalMessage(notStopped, undefined)}
        </p>
      )}
      {asked !== null && <Sending asked={asked} onAnswer={onAnswer} />}
      <div role="status">
        <Revisions revisions={revisions} expected={mission.expected_items} />
      </div>
      <MissionTasks
        label="Tâches de la mission"
        tasks={tasks}
        states={states}
        redone={redone}
      />
    </>
  )
}

function Failed({ state, model }: {
  state: Extract<MissionState, { status: 'failed' }>
  model: string | undefined
}) {
  const refusalMessage = useRefusalMessage()
  return (
    <>
      <Ending failed>{refusalMessage(state, model)}</Ending>
      {state.problems.length > 0 && (
        <ul aria-label="Pourquoi" className="list-disc space-y-1 pl-5">
          {state.problems.map((problem) => (
            <li key={problem}>{MISSION_PROBLEM_MESSAGES[problem]}</li>
          ))}
        </ul>
      )}
    </>
  )
}
