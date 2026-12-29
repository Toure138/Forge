import type { MissionView } from '../../lib/api'
import { PAST_MISSION } from '../../lib/missions'
import { NotPossible, Understood } from './MissionPlanCard'
import { FoldedTasks } from './MissionTasks'

/** What a past message to « Mission » prepared (spec 033, FR-25), besides its result, if any. */
export function PastMission({ mission }: { mission: MissionView }) {
  const { status, tasks, understanding, questions } = mission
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
      <FoldedTasks tasks={tasks} states={tasks.map((task) => task.state)} />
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
