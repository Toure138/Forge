import type {
  ExpectedItem,
  MissionCapability,
  MissionRevision,
  MissionTask,
  MissionTaskState,
} from '../../lib/api'
import {
  CAPABILITY_LABELS,
  TASK_STATE_LABELS,
  countTasks,
  revisionSentence,
} from '../../lib/missions'
import { CALENDAR_PERIODS } from '../../lib/personalSources'
import { ToolCalls, ToolName } from './ToolCalls'

const STATE_COLOURS: Readonly<Record<MissionTaskState, string>> = {
  waiting: 'text-muted',
  running: 'font-semibold',
  done: 'text-muted',
  failed: 'text-warn',
  skipped: 'text-warn',
  avoided: 'text-muted',
}

interface Props {
  label: string
  /** Written by a model: plain text only. */
  tasks: readonly MissionTask[]
  /** Where each one is; none while the plan waits. */
  states?: readonly MissionTaskState[]
  /** Those done once again meanwhile, by their place; the history says it on the task itself. */
  redone?: readonly number[]
}

/**
 * The tasks of a plan, in the order they run (spec 033, FR-28): each names those it waits for, and
 * its model when they differ (spec 038, FR-7).
 */
export function MissionTasks({ label, tasks, states, redone = [] }: Props) {
  // The same model for every task is told once, with the plan.
  const several = new Set(tasks.flatMap(({ model }) => (model === null ? [] : [model.id]))).size > 1
  return (
    <ol aria-label={label} className="border-t border-line">
      {tasks.map((task, place) => {
        const state = states?.[place]
        return (
          <li
            key={place}
            aria-current={state === 'running' ? 'step' : undefined}
            className="flex gap-3 border-b border-line py-2.5"
          >
            <span className="shrink-0 font-semibold tabular-nums">{place + 1}.</span>
            <div className="min-w-0 flex-1 space-y-0.5 leading-snug">
              <p className="flex flex-wrap justify-between gap-x-4">
                <span className="min-w-0 font-semibold wrap-anywhere">{task.name}</span>{' '}
                {state !== undefined && (
                  <span className={`shrink-0 ${STATE_COLOURS[state]}`}>
                    {TASK_STATE_LABELS[state]}
                  </span>
                )}
              </p>
              <p className="text-sm wrap-anywhere text-muted">
                {factsOf(task, several).join(' · ')}
              </p>
              {(task.redone || redone.includes(place)) && (
                <p className="text-sm">Refaite une fois avec un modèle plus fort</p>
              )}
              {states === undefined && (
                <>
                  {task.expected !== '' && (
                    <p className="wrap-anywhere text-pretty">{task.expected}</p>
                  )}
                  <Leaving task={task} />
                  {/* None: a method that somebody shared (spec 039). */}
                  {task.capability !== 'web_search' && task.instructions !== '' && <details className="text-sm">
                    {/* Not `sr-only`: out of the flow, it would make the whole page scroll. */}
                    <summary
                      aria-label={`Consigne de la tâche ${place + 1}`}
                      className="w-fit cursor-pointer py-1 underline"
                    >
                      Consigne
                    </summary>
                    <p className="wrap-anywhere whitespace-pre-wrap">{task.instructions}</p>
                  </details>}
                </>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

/**
 * What an approval agrees to, exactly: what leaves for the web (spec 037, FR-5) or for an external
 * tool, and what is looked for in my mail or in my calendar (spec 044, FR-3, FR-5).
 */
function Leaving({ task }: { task: MissionTask }) {
  if (task.capability === 'web_search') {
    return (
      <p className="wrap-anywhere">
        Mots envoyés : <q className="font-semibold">{task.instructions}</q>
      </p>
    )
  }
  if (task.capability === 'mail' || task.capability === 'calendar') {
    return (
      <p className="wrap-anywhere">
        {task.words ? (
          <>
            Mots cherchés : <q className="font-semibold">{task.words}</q>
          </>
        ) : (
          'Aucun filtre de mots'
        )}
      </p>
    )
  }
  if (task.tool !== null) {
    return (
      <div className="space-y-2">
        <ToolName tool={task.tool} />
        {task.tool.calls.length > 0 ? (
          <ToolCalls calls={task.tool.calls} />
        ) : (
          <p>Paramètres écrits pendant la mission</p>
        )}
      </div>
    )
  }
  if (task.addresses.length === 0) return null
  return (
    <ul aria-label="Pages ouvertes">
      {task.addresses.map((address) => (
        <li key={address} dir="ltr" className="text-left break-all">
          {address}
        </li>
      ))}
    </ul>
  )
}

/** What `max_documents` counts, when it is not documents. */
const COUNTED: Partial<Record<MissionCapability, readonly [string, string]>> = {
  web_read: ['page', 'pages'],
  mail: ['courriel', 'courriels'],
  calendar: ['événement', 'événements'],
  tool: ['appel', 'appels'],
}

function factsOf(task: MissionTask, withModel: boolean): string[] {
  const facts = [CAPABILITY_LABELS[task.capability]]
  if (withModel && task.model !== null) facts.push(task.model.display_name)
  if (task.after.length > 0) facts.push(`attend : ${task.after.map((n) => n + 1).join(', ')}`)
  if (task.knowledge_bases.length > 0) facts.push(task.knowledge_bases.join(', '))
  if (task.max_documents !== null) {
    const [one, many] = COUNTED[task.capability] ?? ['document', 'documents']
    facts.push(`${task.max_documents} ${task.max_documents > 1 ? many : one} au plus`)
  }
  if (task.recent_days !== null) facts.push(`${task.recent_days} derniers jours`)
  if (task.period !== null) facts.push(CALENDAR_PERIODS[task.period])
  return facts
}

/** Spec 034 (FR-15): each change of the plan, for what and why, in one line. */
export function Revisions({
  revisions,
  expected,
}: {
  revisions: readonly MissionRevision[]
  expected: readonly ExpectedItem[]
}) {
  return revisions.map((revision, place) => (
    <p key={place} className="wrap-anywhere text-pretty">
      {revisionSentence(revision, expected)}
    </p>
  ))
}

/** The tasks of a Mission that is over, folded unless something was not done. */
export function FoldedTasks({
  tasks,
  states,
  redone,
  open = false,
}: {
  tasks: readonly MissionTask[]
  states: readonly MissionTaskState[]
  redone?: readonly number[]
  open?: boolean
}) {
  if (tasks.length === 0) return null
  return (
    <details open={open} className="rounded-lg border border-line">
      <summary className="cursor-pointer rounded-lg px-4 py-3 hover:bg-control">
        <span className="font-semibold">Tâches : </span>
        <span>{countTasks(states)}</span>
      </summary>
      <div className="px-4 pb-2">
        <MissionTasks
          label="Tâches de la mission"
          tasks={tasks}
          states={states}
          redone={redone}
        />
      </div>
    </details>
  )
}
