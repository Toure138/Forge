import { type ReactNode, useContext, useEffect, useRef, useState } from 'react'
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
import { ConversationChangedContext } from '../chat/chatDraft'
import { refusalOf } from '../chat/refusal'
import { ScheduleFields } from './ScheduleFields'

/** Those of the current person, read from the server and again after each change. */
export function RegularTaskList({ orgId }: { orgId: string }) {
  const [tasks, setTasks] = useState<readonly RegularTask[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const onElsewhere = useContext(ConversationChangedContext)

  useEffect(() => {
    const abort = new AbortController()
    listRegularTasks(orgId, abort.signal).then(
      (now) => {
        setTasks(now)
        setError(null)
      },
      (failure: unknown) => {
        if (!abort.signal.aborted) setError(refusalOf(failure, 'network_error').code)
      },
    )
    return () => abort.abort()
  }, [orgId, version])

  if (tasks === null) {
    return error === null ? (
      <p role="status">Chargement...</p>
    ) : (
      <p role="alert" className="text-pretty text-danger">
        {messageFor(error)}
      </p>
    )
  }
  return (
    <RegularTasks
      orgId={orgId}
      tasks={tasks}
      onChanged={() => {
        setVersion((now) => now + 1)
        onElsewhere()
      }}
    >
      <p>Aucune tâche régulière.</p>
    </RegularTasks>
  )
}

interface Props {
  orgId: string
  tasks: readonly RegularTask[]
  label?: string
  /** What the server holds has changed: they are to be read again. */
  onChanged: () => void
  /** Opens the conversation of its results. */
  onOpen?: (conversationId: string) => void
  /** Instead of the list, when it is empty. */
  children?: ReactNode
}

/**
 * What Forge does again for me at regular dates (spec 063, FR-2, FR-11): one press stops it. A
 * request is what the person wrote: React text only.
 */
export function RegularTasks({
  orgId,
  tasks,
  label = 'Mes tâches régulières',
  onChanged,
  onOpen,
  children,
}: Props) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const zone = useRef<HTMLDivElement>(null)

  /** Whether it is done. */
  const ask = async (change: () => Promise<void>) => {
    if (busy) return false
    setBusy(true)
    setError(null)
    try {
      await change()
      return true
    } catch (failure) {
      setError(refusalOf(failure, 'network_error').code)
      return false
    } finally {
      setBusy(false)
      onChanged()
    }
  }

  return (
    <div ref={zone} tabIndex={-1} className="space-y-3 outline-none">
      {error !== null && (
        <p role="alert" className="text-pretty text-danger">
          {messageFor(error)}
        </p>
      )}
      {tasks.length === 0 ? (
        children
      ) : (
        <ul aria-label={label} className="divide-y divide-line">
          {tasks.map((task) => (
            <Task
              key={task.id}
              task={task}
              busy={busy}
              onOpen={onOpen}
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
  onOpen,
  onChange,
  onEnd,
}: {
  task: RegularTask
  busy: boolean
  onOpen?: (conversationId: string) => void
  onChange: (change: Parameters<typeof changeRegularTask>[2]) => Promise<boolean>
  onEnd: () => void
}) {
  const [edited, setEdited] = useState<Rhythm | null>(null)
  const conversationId = task.conversation_id
  const isPaused = task.status === 'paused'
  const press = (act: () => void) => () => {
    if (!busy) act()
  }
  const quiet = 'aria-disabled:cursor-default aria-disabled:text-muted'
  return (
    <li className="space-y-2 py-3 first:pt-0 last:pb-0">
      {onOpen !== undefined && conversationId !== null ? (
        <button
          type="button"
          onClick={() => onOpen(conversationId)}
          className="line-clamp-2 cursor-pointer text-left font-semibold wrap-anywhere hover:underline"
        >
          {task.request}
        </button>
      ) : (
        <p className="line-clamp-2 font-semibold wrap-anywhere">{task.request}</p>
      )}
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
