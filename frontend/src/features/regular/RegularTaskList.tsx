import { useEffect, useRef, useState } from 'react'
import {
  type RegularTask,
  type Rhythm,
  changeRegularTask,
  endRegularTask,
  listRegularTasks,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatSpending } from '../../lib/models'
import { here, rhythmSentence, stateSentence } from '../../lib/regularTasks'
import { CONFIRM_BUTTON, QUIET_DANGER, SMALL_BUTTON } from '../agents/styles'
import { refusalOf } from '../chat/refusal'
import { ScheduleFields } from './ScheduleFields'

interface Props {
  orgId: string
  /** Something changed here: another list of them is to be read again. */
  onChanged?: () => void
}

/**
 * What Forge does again for me at regular dates (spec 063, FR-2, FR-11): one press stops it. The
 * server is asked again after each change. A request is what the person wrote: React text only.
 */
export function RegularTaskList({ orgId, onChanged }: Props) {
  const [tasks, setTasks] = useState<readonly RegularTask[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const zone = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const abort = new AbortController()
    listRegularTasks(orgId, abort.signal).then(setTasks, (failure: unknown) => {
      if (!abort.signal.aborted) setError(refusalOf(failure, 'network_error').code)
    })
    return () => abort.abort()
  }, [orgId])

  /** Whether it is done; what is shown is always what the server says after it. */
  const ask = async (change: () => Promise<void>) => {
    if (busy) return false
    setBusy(true)
    setError(null)
    let done = true
    try {
      await change()
      onChanged?.()
    } catch (failure) {
      done = false
      setError(refusalOf(failure, 'network_error').code)
    }
    try {
      setTasks(await listRegularTasks(orgId))
    } catch {
      // What was known stays.
    }
    setBusy(false)
    return done
  }

  return (
    <div ref={zone} tabIndex={-1} className="space-y-3 outline-none">
      {error !== null && (
        <p role="alert" className="text-pretty text-danger">
          {messageFor(error)}
        </p>
      )}
      {tasks === null && error === null && <p role="status">Chargement...</p>}
      {tasks?.length === 0 && <p>Aucune tâche régulière.</p>}
      {tasks !== null && tasks.length > 0 && (
        <ul aria-label="Mes tâches régulières" className="divide-y divide-line">
          {tasks.map((task) => (
            <Task
              key={task.id}
              task={task}
              busy={busy}
              onChange={(change) => ask(() => changeRegularTask(orgId, task.id, change))}
              onEnd={async () => {
                // Its button goes with it.
                if (await ask(() => endRegularTask(orgId, task.id))) zone.current?.focus()
              }}
            />
          ))}
        </ul>
      )}
    </div>
  )
}

function Task({
  task,
  busy,
  onChange,
  onEnd,
}: {
  task: RegularTask
  busy: boolean
  onChange: (change: Parameters<typeof changeRegularTask>[2]) => Promise<boolean>
  onEnd: () => void
}) {
  const [edited, setEdited] = useState<Rhythm | null>(null)
  const isPaused = task.status === 'paused'
  const press = (act: () => void) => () => {
    if (!busy) act()
  }
  const quiet = 'aria-disabled:cursor-default aria-disabled:text-muted'
  return (
    <li className="space-y-2 py-3 first:pt-0 last:pb-0">
      <p className="line-clamp-2 font-semibold wrap-anywhere">{task.request}</p>
      <div className="text-sm">
        <p>
          {rhythmSentence(task.schedule)}, {formatSpending(task.max_cost_usd)} au plus chaque fois
        </p>
        <p role="status" className={isPaused ? 'text-warn' : 'text-muted'}>
          {stateSentence(task)}
        </p>
      </div>
      {edited === null ? (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            aria-disabled={busy}
            aria-label={`${isPaused ? 'Reprendre' : 'Mettre en pause'} : ${task.request}`}
            onClick={press(() => void onChange({ status: isPaused ? 'active' : 'paused' }))}
            className={`${SMALL_BUTTON} ${quiet}`}
          >
            {isPaused ? 'Reprendre' : 'Mettre en pause'}
          </button>
          <button
            type="button"
            aria-disabled={busy}
            aria-label={`Changer l'horaire : ${task.request}`}
            onClick={press(() => setEdited(task.schedule))}
            className={`${SMALL_BUTTON} ${quiet}`}
          >
            Changer l'horaire
          </button>
          <button
            type="button"
            aria-disabled={busy}
            aria-label={`Arrêter : ${task.request}`}
            onClick={press(onEnd)}
            className={`${QUIET_DANGER} ${quiet}`}
          >
            Arrêter
          </button>
        </div>
      ) : (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault()
            if (busy) return
            void onChange({ schedule: here(edited) }).then((done) => done && setEdited(null))
          }}
        >
          <ScheduleFields rhythm={edited} disabled={busy} onChange={setEdited} />
          <div className="flex flex-wrap gap-2">
            <button type="submit" aria-disabled={busy} className={CONFIRM_BUTTON}>
              Enregistrer
            </button>
            <button
              type="button"
              aria-disabled={busy}
              onClick={press(() => setEdited(null))}
              className={`${SMALL_BUTTON} ${quiet}`}
            >
              Annuler
            </button>
          </div>
        </form>
      )}
    </li>
  )
}
