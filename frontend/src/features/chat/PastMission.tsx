import type { MissionView } from '../../lib/api'
import { useSaveAsMethod } from '../../lib/methodNavigation'
import { ENDING_TITLES, MAKES_ASSISTANT, PAST_MISSION, allTasks } from '../../lib/missions'
import { BUTTON } from '../agents/styles'
import { RepeatMission } from '../regular/RepeatMission'
import { Missing, NotPossible, Understood } from './MissionPlanCard'
import { FoldedTasks, Revisions } from './MissionTasks'

/** What a past message to « Mission » prepared (spec 033, FR-25), besides its result, if any. */
export function PastMission({ orgId, mission }: { orgId: string; mission: MissionView }) {
  const { status, tasks, understanding, questions, ending, revisions, added } = mission
  const expected = mission.expected_items
  return (
    <div className="space-y-3">
      {status !== 'completed' && status !== 'impossible' && <p>{PAST_MISSION[status]}</p>}
      {status === 'asking' && <Questions questions={questions} />}
      {status === 'impossible' && (
        <>
          {understanding !== null && <Understood of={understanding} />}
          {mission.assistant && <p>{MAKES_ASSISTANT}</p>}
          <NotPossible mission={mission} />
        </>
      )}
      {ending !== null && (
        <p className={`font-semibold ${ending === 'complete' ? '' : 'text-warn'}`}>
          {ENDING_TITLES[ending]}
        </p>
      )}
      <Missing findings={mission.findings} expected={expected} />
      <Revisions revisions={revisions} expected={expected} />
      <FoldedTasks
        tasks={allTasks(tasks, revisions)}
        states={[...tasks.map((task) => task.state), ...added]}
      />
      {status === 'completed' && ending === 'complete' && (
        <AfterResult orgId={orgId} mission={mission} />
      )}
    </div>
  )
}

/** What can be done with a complete result: keep it as a method, or have it done again. */
export function AfterResult({ orgId, mission }: { orgId: string; mission: MissionView }) {
  return (
    <div className="flex flex-wrap items-start gap-2">
      <SaveAsMethod mission={mission} />
      <RepeatMission orgId={orgId} mission={mission} />
    </div>
  )
}

/** Spec 039 (FR-1, FR-12): never for the method of somebody else, whose instructions are theirs. */
function SaveAsMethod({ mission }: { mission: MissionView }) {
  const save = useSaveAsMethod()
  if (save === null || mission.from_method === 'received') return null
  return (
    <button type="button" onClick={() => save(mission.mission_id)} className={BUTTON}>
      Enregistrer comme méthode
    </button>
  )
}

export function Questions({ questions }: { questions: readonly string[] }) {
  return (
    <ol aria-label="Questions de Forge" className="list-decimal space-y-1.5 pl-6">
      {questions.map((question, place) => (
        <li key={place} className="wrap-anywhere text-pretty">
          {question}
        </li>
      ))}
    </ol>
  )
}
