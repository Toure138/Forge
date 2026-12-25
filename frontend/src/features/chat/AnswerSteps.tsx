import { useState } from 'react'
import { Icon, type IconName } from '../layout/Icon'
import { STATE_WORDS, type Step, type StepState, stepLabel } from './steps'

const SIGNS: Readonly<Record<StepState, IconName>> = {
  running: 'running',
  done: 'check',
  skipped: 'skipped',
  failed: 'close',
  stopped: 'stopped',
}

/** Only to find them sooner: the word and the sign already say it. */
const COLOURS: Readonly<Record<StepState, string>> = {
  running: 'text-ink',
  done: '',
  skipped: '',
  failed: 'text-danger',
  stopped: 'text-warn',
}

interface Props {
  steps: readonly Step[]
  /** Where their answer is; `broken`: failed, or stopped. */
  answer: 'running' | 'done' | 'broken'
}

/**
 * The steps of an answer (spec 026, FR-10, FR-11): one per line, as they come, with nothing that
 * takes the focus. They fold once the answer is whole; after a failure or a stop, they stay.
 */
export function AnswerSteps({ steps, answer }: Props) {
  /** What the person asked for; null until then. */
  const [asked, setAsked] = useState<boolean | null>(null)
  if (answer === 'running') return <StepLines steps={steps} />
  const open = asked ?? answer === 'broken'
  return (
    <div>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setAsked(!open)}
        className="-ml-2 inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg px-2 text-[0.9375rem] text-muted hover:bg-control"
      >
        <Icon name="down" className={`size-4 ${open ? '' : '-rotate-90'}`} />
        {`${steps.length} ${steps.length > 1 ? 'étapes' : 'étape'}`}
      </button>
      {open && <StepLines steps={steps} />}
    </div>
  )
}

function StepLines({ steps }: { steps: readonly Step[] }) {
  return (
    <ol aria-label="Étapes" className="space-y-1.5 text-[0.9375rem] leading-normal text-muted">
      {steps.map((step, i) => (
        // A step never changes its place.
        <li key={i} className={`flex items-start gap-2.5 ${COLOURS[step.state]}`}>
          <Icon
            name={SIGNS[step.state]}
            className={`mt-[0.2rem] size-4 ${step.state === 'running' ? 'motion-safe:animate-spin' : ''}`}
          />
          <span className="min-w-0 wrap-anywhere">{stepLabel(step)}</span>{' '}
          <span className="shrink-0 font-medium">{STATE_WORDS[step.state]}</span>
        </li>
      ))}
    </ol>
  )
}
