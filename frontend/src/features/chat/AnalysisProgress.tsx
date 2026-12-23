import type { AnalysisProgress as Progress } from '../../lib/api'
import { BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { useArrival } from './useArrival'

interface Props {
  /** The preparation of a plan, or the analysis approved. */
  stage: 'preparation' | 'analysis'
  /** The step in progress; null until the first one is announced. */
  progress: Progress | null
  stopping: boolean
  onStop: () => void
}

const STEP_LABELS: Readonly<Record<Progress['step'], string>> = {
  understand: 'Compréhension de la demande',
  search: 'Recherche des documents',
  select: 'Choix des documents',
  read: 'Lecture des documents',
  write: 'Rédaction du résultat',
  verify: 'Vérification des citations',
}

const STAGES: Readonly<
  Record<Props['stage'], { title: string; steps: readonly Progress['step'][]; hint: string }>
> = {
  preparation: {
    title: 'Préparation du plan',
    steps: ['understand', 'search', 'select'],
    hint: "Aucun document n'est lu en entier à cette étape.",
  },
  analysis: {
    title: 'Analyse en cours',
    steps: ['read', 'write', 'verify'],
    hint: "La lecture peut durer plusieurs minutes. Gardez cet écran ouvert : le quitter arrête l'analyse.",
  },
}

/**
 * Where a run is (spec 012, FR-14): its step, the documents read out of the total, and « Arrêter ».
 * The step and the count are announced as they change. Once the plan is approved, the focus comes
 * here: on the zone, not on « Arrêter », which a second press of Enter would then activate.
 */
export function AnalysisProgress({ stage, progress, stopping, onStop }: Props) {
  const zone = useArrival<HTMLElement>(stage === 'analysis')
  const { title, steps, hint } = STAGES[stage]
  const step = progress?.step ?? steps[0]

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
            {STEP_LABELS[step]}
          </p>
          <p className="mt-0.5 flex flex-wrap gap-x-4 text-[0.9375rem] text-muted">
            <span>{`Étape ${steps.indexOf(step) + 1} sur ${steps.length}`}</span>{' '}
            {progress?.step === 'read' && <span>{countOf(progress)}</span>}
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
      {progress?.step === 'read' && (
        // The text above says the same.
        <progress
          aria-hidden="true"
          value={progress.documents_read}
          max={progress.documents_total}
          className="block h-1.5 w-full appearance-none overflow-hidden rounded-full bg-control [&::-moz-progress-bar]:bg-ink [&::-webkit-progress-bar]:bg-control [&::-webkit-progress-value]:bg-ink"
        />
      )}
      <p className="text-sm text-pretty text-muted">{hint}</p>
    </section>
  )
}

function countOf(progress: Extract<Progress, { step: 'read' }>): string {
  const { documents_read: read, documents_total: total } = progress
  return `${read} ${read > 1 ? 'documents lus' : 'document lu'} sur ${total}`
}
