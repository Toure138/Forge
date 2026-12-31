import type { RagStep, SkippedStep } from '../../lib/api'
import { assistantToolLabel } from '../../lib/assistantTools'

/** Spec 026, FR-10. `skipped`: it came to nothing, and the answer went on without it. */
export type StepState = 'running' | 'done' | 'skipped' | 'failed' | 'stopped'

/** A step of an answer: one line of the screen, from its start to its end. */
export type Step =
  | {
      kind: 'rag'
      name: RagStep['name']
      state: StepState
      /** The text searched, when a model wrote it (spec 008). */
      query?: string
      found?: { passages: number; documents: number }
    }
  | {
      kind: 'tool'
      /** Given by a model: never shown as it is (FR-12). */
      name: string
      state: StepState
      /** The same tool, that many times in a row. */
      times: number
      /** Those of them still at work: a model may ask for several at once. */
      atWork: number
    }

/** The steps after one event of the RAG agent: its steps follow each other, one at a time. */
export function withRagStep(steps: readonly Step[], step: RagStep | SkippedStep): Step[] {
  if ('status' in step && step.status === 'skipped') return endSteps(steps, 'skipped')
  if (step.name !== 'retrieval') {
    return [...endSteps(steps, 'done'), { kind: 'rag', name: step.name, state: 'running' }]
  }
  if (step.status === 'start') {
    const { name, query } = step
    return [
      ...endSteps(steps, 'done'),
      { kind: 'rag', name, state: 'running', ...(query === undefined ? {} : { query }) },
    ]
  }
  const { passages, documents } = step
  return steps.map((one) =>
    one.kind === 'rag' && one.name === 'retrieval' && one.state === 'running'
      ? { ...one, state: 'done', found: { passages, documents } }
      : one,
  )
}

/** The steps after one event of the assistant's tools. */
export function withTool(
  steps: readonly Step[],
  { name, status }: { name: string; status: 'start' | 'end' | 'skipped' },
): Step[] {
  if (status === 'start') {
    const last = steps.at(-1)
    if (last?.kind !== 'tool' || last.name !== name) {
      return [...steps, { kind: 'tool', name, state: 'running', times: 1, atWork: 1 }]
    }
    const again: Step = { ...last, state: 'running', times: last.times + 1, atWork: last.atWork + 1 }
    return [...steps.slice(0, -1), again]
  }
  // Two uses of one tool are told by its name only: the first line at work is the first to end.
  const ended = steps.findIndex((one) => one.kind === 'tool' && one.name === name && one.atWork > 0)
  return steps.map((one, i) => {
    if (i !== ended || one.kind !== 'tool') return one
    const atWork = one.atWork - 1
    const state: StepState = status === 'end' ? 'done' : 'skipped'
    return { ...one, atWork, state: atWork > 0 ? 'running' : state }
  })
}

/** Whatever is still at work ends as `state`: the server only says so for some of the steps. */
export function endSteps(steps: readonly Step[], state: Exclude<StepState, 'running'>): Step[] {
  return steps.map((one) => {
    if (one.state !== 'running') return one
    return one.kind === 'tool' ? { ...one, state, atWork: 0 } : { ...one, state }
  })
}

export const STATE_WORDS: Readonly<Record<StepState, string>> = {
  running: 'En cours',
  done: 'Terminée',
  skipped: 'Passée',
  failed: 'En échec',
  stopped: 'Arrêtée',
}

const RAG_LABELS: Readonly<Record<RagStep['name'], string>> = {
  contextualization: 'Compréhension de la question',
  retrieval: 'Recherche dans les documents',
  rephrasing: 'Nouvelle formulation',
  generation: 'Génération de la réponse',
  calculation: 'Calcul',
  verification: 'Vérification des sources',
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count > 1 ? many : one}`
}

/** What a step does, without its state: « Recherche : bail Sud · 6 passages trouvés dans 2 documents ». */
export function stepLabel(step: Step): string {
  if (step.kind === 'tool') {
    const label = assistantToolLabel(step.name)
    return step.times > 1 ? `${label} · ${step.times} fois` : label
  }
  const label = step.query === undefined ? RAG_LABELS[step.name] : `Recherche : ${step.query}`
  if (step.found === undefined) return label
  const { passages, documents } = step.found
  if (passages === 0) return `${label} · aucun passage trouvé`
  return `${label} · ${plural(passages, 'passage trouvé', 'passages trouvés')} dans ${plural(documents, 'document', 'documents')}`
}
