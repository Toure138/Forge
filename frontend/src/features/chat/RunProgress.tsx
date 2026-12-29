import { BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { useArrival } from './useArrival'

interface Props {
  /** The name of the zone. */
  title: string
  /** The step in progress. */
  step: string
  /** « Étape 1 sur 3 », how many documents were read. */
  details: readonly string[]
  /** The documents read out of the total; null outside of a reading. */
  read: { done: number; total: number } | null
  /** What leaving this screen does, if it matters. */
  hint?: string
  stopping: boolean
  onStop: () => void
  /** The focus comes here when it appears. */
  takesFocus: boolean
}

/**
 * Something at work that can be stopped: an analysis (spec 012), a run of a workflow (spec 018) or a
 * Mission (spec 033).
 * The step and its details are announced as they change. The focus comes on the zone, not on
 * « Arrêter », which a second press of Enter would then activate.
 */
export function RunProgress({
  title,
  step,
  details,
  read,
  hint,
  stopping,
  onStop,
  takesFocus,
}: Props) {
  const zone = useArrival<HTMLElement>(takesFocus)
  return (
    <section
      ref={zone}
      tabIndex={-1}
      aria-label={title}
      className="scroll-my-6 space-y-3 outline-none rounded-lg border border-line p-4 split:p-5"
    >
      <div className="flex items-start justify-between gap-4">
        <div role="status" className="min-w-0">
          <p className="flex items-center gap-2.5 font-semibold">
            <Icon name="running" className="size-4 motion-safe:animate-spin" />
            <span className="min-w-0 wrap-anywhere">{step}</span>
          </p>
          <p className="mt-0.5 flex flex-wrap gap-x-4 text-[0.9375rem] text-muted">
            {details.map((detail, i) => (
              <span key={i}>{i === 0 ? detail : ` ${detail}`}</span>
            ))}
          </p>
        </div>
        <button
          type="button"
          // Not `disabled`, which would lose the focus.
          aria-disabled={stopping}
          onClick={() => !stopping && onStop()}
          className={BUTTON}
        >
          {stopping ? 'Arrêt en cours…' : 'Arrêter'}
        </button>
      </div>
      {read !== null && (
        // The text above says the same.
        <progress
          aria-hidden="true"
          value={read.done}
          max={read.total}
          className="block h-1.5 w-full appearance-none overflow-hidden rounded-full bg-control [&::-moz-progress-bar]:bg-ink [&::-webkit-progress-bar]:bg-control [&::-webkit-progress-value]:bg-ink"
        />
      )}
      {hint !== undefined && <p className="text-sm text-pretty text-muted">{hint}</p>}
    </section>
  )
}
