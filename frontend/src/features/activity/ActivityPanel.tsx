import { type ReactNode, useEffect, useId, useRef } from 'react'
import type { Activity } from '../../lib/api'
import { formatDeadline } from '../../lib/format'
import { Icon } from '../layout/Icon'
import { RegularTasks } from '../regular/RegularTaskList'
import { needsMe, toValidate } from './activity'

interface Props {
  orgId: string
  activity: Activity
  /** Over the screen, on a phone. */
  isOver: boolean
  onClose: () => void
  onConversation: (conversationId: string) => void
  /** The screen of a workflow, where its run waits. */
  onWorkflow: (workflowId: string) => void
  /** Something was changed here. */
  onChanged: () => void
}

/**
 * Beside a discussion (spec 064): what waits for me, what Forge does, what is over, what is to
 * come. Each line leads to where it is done. The requests and the names are written by people:
 * React text only.
 */
export function ActivityPanel({
  orgId,
  activity,
  isOver,
  onClose,
  onConversation,
  onWorkflow,
  onChanged,
}: Props) {
  const titleId = useId()
  const close = useRef<HTMLButtonElement>(null)
  const { running, unseen, waiting, runs, regular } = activity
  const paused = regular.filter(needsMe)
  const planned = regular.filter((task) => !needsMe(task))
  const isEmpty = running === null && unseen.length === 0 && regular.length === 0
  const count = toValidate(activity)

  useEffect(() => {
    if (isOver) close.current?.focus()
  }, [isOver])

  return (
    <aside
      {...(isOver ? { role: 'dialog', 'aria-modal': true } : {})}
      aria-labelledby={titleId}
      data-activity
      onKeyDown={(event) => {
        if (isOver && event.key === 'Escape') onClose()
      }}
      className="flex w-80 shrink-0 flex-col border-l border-line bg-page max-split:fixed max-split:inset-0 max-split:z-20 max-split:w-full max-split:border-0"
    >
      <div className="flex min-h-19 shrink-0 items-center justify-between gap-3 border-b border-line px-5">
        <h2 id={titleId} className="text-lg font-bold">
          Activité
        </h2>
        <button
          ref={close}
          type="button"
          aria-label="Fermer l'activité"
          onClick={onClose}
          className="-mr-2 grid size-11 cursor-pointer place-items-center rounded-full hover:bg-control"
        >
          <Icon name="close" className="size-4.5" />
        </button>
      </div>
      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto overscroll-contain px-5 py-5">
        {isEmpty && count === 0 && <p className="text-muted">Rien en cours.</p>}
        {count > 0 && (
          <Group title="À valider">
            <ul className="space-y-1">
              {running?.asks === true && (
                <Line
                  name={running.request}
                  state="Attend votre accord"
                  onOpen={() => onConversation(running.conversation_id)}
                />
              )}
              {waiting.map((one) => (
                <Line
                  key={one.mission_id}
                  name={one.request}
                  state={`${one.asks_questions ? 'Forge vous demande une précision' : 'Plan à approuver'}, jusqu'à ${formatDeadline(one.expires_at)}`}
                  onOpen={() => onConversation(one.conversation_id)}
                />
              ))}
              {runs.map((run) => (
                <Line
                  key={run.run_id}
                  name={run.name}
                  state={`Workflow à valider, jusqu'à ${formatDeadline(run.deadline)}`}
                  onOpen={() => onWorkflow(run.workflow_id)}
                />
              ))}
            </ul>
            {paused.length > 0 && (
              <RegularTasks
                orgId={orgId}
                tasks={paused}
                label="Tâches régulières en pause"
                onChanged={onChanged}
                onOpen={onConversation}
              />
            )}
          </Group>
        )}
        {running !== null && !running.asks && (
          <Group title="En cours">
            <ul>
              <Line
                name={running.request}
                state="Mission en cours"
                onOpen={() => onConversation(running.conversation_id)}
              />
            </ul>
          </Group>
        )}
        {unseen.length > 0 && (
          <Group title="Terminé">
            <ul className="space-y-1">
              {unseen.map((one) => (
                <Line
                  key={one.mission_id}
                  name={one.request}
                  state={one.completed ? 'Résultat prêt' : 'Arrêtée sans résultat'}
                  onOpen={() => onConversation(one.conversation_id)}
                />
              ))}
            </ul>
          </Group>
        )}
        {planned.length > 0 && (
          <Group title="Prévu">
            <RegularTasks
              orgId={orgId}
              tasks={planned}
              label="Tâches régulières prévues"
              onChanged={onChanged}
              onOpen={onConversation}
            />
          </Group>
        )}
      </div>
    </aside>
  )
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  const titleId = useId()
  return (
    <section aria-labelledby={titleId} className="space-y-3">
      <h3 id={titleId} className="text-sm font-semibold text-muted">
        {title}
      </h3>
      {children}
    </section>
  )
}

function Line({ name, state, onOpen }: { name: string; state: string; onOpen: () => void }) {
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        className="-mx-2.5 w-[calc(100%+1.25rem)] cursor-pointer rounded-lg px-2.5 py-2 text-left hover:bg-control"
      >
        <span className="line-clamp-2 font-semibold wrap-anywhere">{name}</span>{' '}
        <span className="block text-sm text-muted">{state}</span>
      </button>
    </li>
  )
}
