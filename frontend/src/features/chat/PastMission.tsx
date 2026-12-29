import type { MissionView } from '../../lib/api'
import { ENDING_TITLES, PAST_MISSION, allTasks } from '../../lib/missions'
import { Missing, NotPossible, Understood } from './MissionPlanCard'
import { FoldedTasks, Revisions } from './MissionTasks'

/** What a past message to « Mission » prepared (spec 033, FR-25), besides its result, if any. */
export function PastMission({ mission }: { mission: MissionView }) {
  const { status, tasks, understanding, questions, ending, revisions, added } = mission
  const expected = mission.expected_items
  return (
    <div className="space-y-3">
      {status !== 'completed' && status !== 'impossible' && <p>{PAST_MISSION[status]}</p>}
      {status === 'asking' && <Questions questions={questions} />}
      {status === 'impossible' && (
        <>
          {understanding !== null && <Understood of={understanding} />}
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
    </div>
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
