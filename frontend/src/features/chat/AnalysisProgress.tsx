import type { AnalysisProgress as Progress } from '../../lib/api'
import { readCount } from '../../lib/format'
import { RunProgress } from './RunProgress'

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

/** Where an analysis is (spec 012, FR-14); the focus comes here once the plan is approved. */
export function AnalysisProgress({ stage, progress, stopping, onStop }: Props) {
  const { title, steps, hint } = STAGES[stage]
  const step = progress?.step ?? steps[0]
  const read =
    progress?.step === 'read'
      ? { done: progress.documents_read, total: progress.documents_total }
      : null
  const place = `Étape ${steps.indexOf(step) + 1} sur ${steps.length}`

  return (
    <RunProgress
      title={title}
      step={STEP_LABELS[step]}
      details={read === null ? [place] : [place, readCount(read.done, read.total)]}
      read={read}
      hint={hint}
      stopping={stopping}
      onStop={onStop}
      takesFocus={stage === 'analysis'}
    />
  )
}
