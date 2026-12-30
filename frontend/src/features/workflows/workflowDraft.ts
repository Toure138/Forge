/**
 * What the editor of a workflow holds, and what it sends (spec 018, FR-2 to FR-5). The rules and
 * the bounds are those of `app/schemas/workflows.py`; the server checks them again.
 */
import type {
  ApproveStep,
  AskStep,
  CalendarPeriod,
  PersonalSource,
  ReadStep,
  SearchStep,
  WorkflowBlock,
  WorkflowDetail,
  WorkflowInput,
  WorkflowQuestion,
  WorkflowRefusal,
  WorkflowRule,
  WorkflowStep,
  WriteStep,
} from '../../lib/api'
import type { WorkflowExample } from './examples'

export const MIN_STEPS = 2
export const MAX_STEPS = 6
export const MAX_QUESTIONS = 5
export const MAX_DOCUMENTS = 20

export const NAME_MAX = 80
export const DESCRIPTION_MAX = 300
export const MESSAGE_MAX = 300
export const INSTRUCTIONS_MAX = 4000
export const SEARCH_TEXT_MAX = 300
export const QUESTION_MAX = 200

/** Tells the steps, and the questions, apart while they move; never sent. */
interface Keyed {
  key: number
}
export type QuestionDraft = WorkflowQuestion & Keyed
export type AskDraft = Omit<AskStep, 'questions'> & Keyed & { questions: QuestionDraft[] }
/** The answers searched are kept by question: moving or deleting one never searches another. */
export type SearchDraft = Omit<SearchStep, 'question_indexes' | 'period'> & Keyed & {
  questionKeys: number[]
  mailDays: SearchStep['recent_days'] | null
  /** In the calendar; null: not chosen yet. */
  period: CalendarPeriod | null
  baseMode: 'topic' | 'recent'
}
export type StepDraft =
  | AskDraft
  | SearchDraft
  | (ReadStep & Keyed)
  | (WriteStep & Keyed)
  | (ApproveStep & Keyed)

export interface WorkflowDraft {
  name: string
  description: string
  knowledgeBaseIds: string[]
  /** Null: the organization's default. */
  defaultModelId: string | null
  steps: StepDraft[]
}

let lastKey = 0
const newKey = () => (lastKey += 1)

export function newQuestion(): QuestionDraft {
  return { key: newKey(), text: '', kind: 'short', required: true }
}

/** A step to fill in, with the name that Forge proposes (FR-2). */
export function newStep(block: WorkflowBlock): StepDraft {
  const key = newKey()
  switch (block) {
    case 'ask':
      return { key, block, name: 'Poser les questions', questions: [newQuestion()] }
    case 'search':
      return {
        key,
        block,
        name: 'Trouver les documents',
        mode: 'topic',
        text: '',
        questionKeys: [],
        mailDays: null,
        period: null,
        baseMode: 'topic',
        recent_days: 30,
        max_documents: 10,
      }
    case 'read':
      return { key, block, name: 'Lire les documents', instructions: '' }
    case 'write':
      return { key, block, name: 'Écrire le résultat', instructions: '' }
    case 'approve':
      return { key, block, name: 'Vérifier avant de continuer', message: '' }
  }
}

/** A new workflow starts with the two steps that none can do without. */
export function emptyDraft(): WorkflowDraft {
  return {
    name: '',
    description: '',
    knowledgeBaseIds: [],
    defaultModelId: null,
    steps: [newStep('search'), newStep('write')],
  }
}

/** The steps of the server, or of an example, ready to be changed. */
function stepDrafts(steps: readonly WorkflowStep[]): StepDraft[] {
  const questions = steps
    .flatMap((step) => (step.block === 'ask' ? step.questions : []))
    .map((question): QuestionDraft => ({ ...question, key: newKey() }))
  return steps.map((step): StepDraft => {
    const key = newKey()
    if (step.block === 'ask') return { ...step, key, questions }
    if (step.block !== 'search') return { ...step, key }
    const { question_indexes: indexes, ...search } = step
    const questionKeys = questions.filter((_, i) => indexes.includes(i)).map((q) => q.key)
    return { ...search, key, questionKeys, mailDays: search.mode === 'mail' ? search.recent_days : null, period: search.period ?? null, baseMode: search.mode === 'recent' ? 'recent' : 'topic' }
  })
}

export function draftOf(workflow: WorkflowDetail): WorkflowDraft {
  return {
    name: workflow.name,
    description: workflow.description,
    knowledgeBaseIds: workflow.knowledge_bases.map((base) => base.id),
    defaultModelId: workflow.default_model_id,
    steps: stepDrafts(workflow.steps),
  }
}

/** A copy of an example (spec 019, FR-5), or a proposal (spec 021): only its bases are left to choose. */
export function draftFrom({
  name,
  description,
  steps,
}: Pick<WorkflowExample, 'name' | 'description' | 'steps'>): WorkflowDraft {
  return {
    name,
    description,
    knowledgeBaseIds: [],
    defaultModelId: null,
    steps: stepDrafts(steps),
  }
}

export function questionsOf(steps: readonly StepDraft[]): QuestionDraft[] {
  return steps.flatMap((step) => (step.block === 'ask' ? step.questions : []))
}

function stepInput(step: StepDraft, questions: readonly QuestionDraft[]): WorkflowStep {
  const name = step.name.trim()
  switch (step.block) {
    case 'ask':
      return {
        block: step.block,
        name,
        questions: step.questions.map(({ text, kind, required }) => ({
          text: text.trim(),
          kind,
          required,
        })),
      }
    case 'search':
      return {
        block: step.block,
        name,
        mode: step.mode,
        text: step.text.trim(),
        // Only a short answer to a question that is still there can be searched.
        question_indexes: questions.flatMap((question, i) =>
          question.kind === 'short' && step.questionKeys.includes(question.key) ? [i] : [],
        ),
        recent_days: step.mode === 'mail' ? step.mailDays ?? step.recent_days : step.recent_days,
        ...(step.mode === 'calendar' && { period: step.period }),
        max_documents: step.max_documents,
      }
    case 'read':
    case 'write':
      return { block: step.block, name, instructions: step.instructions.trim() }
    case 'approve':
      return { block: step.block, name, message: step.message.trim() }
  }
}

/** The whole workflow, trimmed as the server does. */
export function inputOf(draft: WorkflowDraft): WorkflowInput {
  const questions = questionsOf(draft.steps)
  return {
    name: draft.name.trim(),
    description: draft.description.trim(),
    default_model_id: draft.defaultModelId,
    knowledge_base_ids: personalSource(draft.steps) !== null ? [] : draft.knowledgeBaseIds,
    steps: draft.steps.map((step) => stepInput(step, questions)),
  }
}

/** The source of the person that the steps search instead of bases, if any. */
export function personalSource(steps: readonly StepDraft[]): PersonalSource | null {
  for (const step of steps) {
    if (step.block === 'search' && (step.mode === 'mail' || step.mode === 'calendar')) return step.mode
  }
  return null
}

/** Mirror of `broken_rule`: the first rule of FR-5 that the blocks break, in its order. */
export function brokenRule(blocks: readonly WorkflowBlock[], source: PersonalSource | null = null, knowledgeBaseIds: readonly string[] = []): WorkflowRefusal | null {
  const at = (rule: WorkflowRule, index: number): WorkflowRefusal => ({ rule, step_index: index })
  if (blocks.length < MIN_STEPS || blocks.length > MAX_STEPS) {
    return { rule: 'step_count', step_index: null }
  }
  const ask = blocks.indexOf('ask', 1)
  if (ask !== -1) return at('ask_first', ask)
  const search = blocks[0] === 'ask' ? 1 : 0
  if (blocks[search] !== 'search') return at('search_once', search) // it needs documents
  const again = blocks.indexOf('search', search + 1)
  if (again !== -1) return at('search_once', again)
  // Two approvals in a row are refused below: here, nothing but approvals may come between.
  const read = blocks.findIndex(
    (block, i) => block === 'read' && blocks.slice(search + 1, i).some((b) => b !== 'approve'),
  )
  if (read !== -1) return at('read_after_search', read)
  const last = blocks.length - 1
  const approve = blocks.findIndex(
    (block, i) => block === 'approve' && (i === last || !isApprovable(blocks[i - 1])),
  )
  if (approve !== -1) return at('approve_before_step', approve)
  if (blocks[last] !== 'write') return at('write_last', last)
  if (source !== null) {
    if (knowledgeBaseIds.length > 0) return at(`${source}_alone`, search)
    if (blocks[search + 1] !== 'approve') return at(`${source}_approval`, search + 1)
    if (blocks[search + 2] !== 'read') return at(`${source}_approval`, search + 2)
  }
  return null
}

/** What a person can approve: a list of documents, or a text. */
function isApprovable(block: WorkflowBlock | undefined): boolean {
  return block === 'search' || block === 'write'
}

/** Asked, searched and read once at most: these blocks are offered while there is none. */
export function canAdd(block: WorkflowBlock, steps: readonly StepDraft[]): boolean {
  return block === 'write' || block === 'approve' || steps.every((step) => step.block !== block)
}

/** Where a new step fits: the person moves it if they want it elsewhere. */
export function placeOf(block: WorkflowBlock, steps: readonly StepDraft[]): number {
  const blocks = steps.map((step) => step.block)
  const search = blocks.indexOf('search')
  switch (block) {
    case 'ask':
      return 0
    case 'search':
      return blocks[0] === 'ask' ? 1 : 0
    case 'read':
      if (search === -1) return steps.length
      return blocks[search + 1] === 'approve' ? search + 2 : search + 1
    case 'write':
      return steps.length
    case 'approve': {
      // Before the first step that would otherwise use a list, or a text, nobody has checked.
      const place = blocks.findIndex((next, i) => next !== 'approve' && isApprovable(blocks[i - 1]))
      return place === -1 ? steps.length : place
    }
  }
}

/** FR-10: the documents are read without showing their list first. */
export function readsUnchecked(steps: readonly StepDraft[], index: number): boolean {
  return steps[index]?.block === 'read' && steps[index - 1]?.block === 'search'
}

/** FR-4: what a step receives and gives back, from what comes before it. */
const SEARCH_GIVES: Readonly<Record<SearchStep['mode'], string>> = {
  topic: 'une liste de documents et leurs passages utiles',
  recent: 'une liste de documents et leurs passages utiles',
  mail: 'une liste de courriels à valider',
  calendar: "une liste d'événements à valider",
}

export function flowOf(
  steps: readonly StepDraft[],
  index: number,
): { receives: string; gives: string } {
  const before = steps.slice(0, index)
  const source = before.findLast((step) => step.block !== 'approve')?.block
  const approved = before.at(-1)?.block === 'approve'
  const answers = before.some((step) => step.block === 'ask')
  const withAnswers = (received: string) => (answers ? `${received}, et vos réponses` : received)
  const step = steps[index]
  switch (step.block) {
    case 'ask':
      return { receives: 'rien', gives: 'vos réponses' }
    case 'search': {
      const searched = step.mode !== 'recent' && searchesAnswers(step, before)
      return {
        receives: searched ? 'les réponses courtes choisies' : 'rien',
        gives: SEARCH_GIVES[step.mode],
      }
    }
    case 'read':
      return {
        receives:
          source === 'search'
            ? withAnswers(approved ? 'la liste que vous avez approuvée' : 'la liste de documents')
            : NOTHING_YET,
        gives: 'des notes, chacune avec sa source',
      }
    case 'write':
      return {
        receives: isWritable(source)
          ? withAnswers((approved ? APPROVED : RECEIVED)[source])
          : NOTHING_YET,
        gives: 'un texte avec ses sources',
      }
    case 'approve':
      if (approved || !isApprovable(source)) {
        return { receives: NOTHING_YET, gives: 'la même chose, une fois approuvée' }
      }
      return source === 'search'
        ? { receives: 'la liste de documents', gives: 'la même liste, une fois approuvée' }
        : { receives: 'le texte rédigé', gives: 'le même texte, une fois approuvé' }
  }
}

const NOTHING_YET = "rien d'utilisable à cette place"

function searchesAnswers(step: SearchDraft, before: readonly StepDraft[]): boolean {
  return questionsOf(before).some((q) => q.kind === 'short' && step.questionKeys.includes(q.key))
}

type Source = 'search' | 'read' | 'write'
const RECEIVED: Readonly<Record<Source, string>> = {
  search: 'les passages trouvés',
  read: 'les notes de lecture',
  write: "le texte de l'étape précédente",
}
const APPROVED: Readonly<Record<Source, string>> = {
  ...RECEIVED,
  search: 'les passages des documents que vous avez approuvés',
  write: 'le texte que vous avez approuvé',
}

function isWritable(block: WorkflowBlock | undefined): block is Source {
  return block === 'search' || block === 'read' || block === 'write'
}

/** Where, in a step, something is wrong: its place in the list, or one of its settings. */
export type StepField = 'place' | 'name' | 'text' | 'instructions' | 'period' | { question: number }
export interface StepFailure {
  key: number
  field: StepField
  message: string
}

/** The first setting left empty that the server would refuse; null when there is none. */
export function missingIn(steps: readonly StepDraft[]): StepFailure | null {
  for (const step of steps) {
    const { key } = step
    if (isBlank(step.name)) return { key, field: 'name', message: 'Donnez un nom à cette étape.' }
    if (step.block === 'ask') {
      const question = step.questions.find((q) => isBlank(q.text))
      if (question !== undefined) {
        const message = 'Écrivez cette question, ou supprimez-la.'
        return { key, field: { question: question.key }, message }
      }
    }
    if (step.block === 'search' && step.mode === 'mail' && step.mailDays === null) {
      return { key, field: 'period', message: 'Choisissez une période pour les courriels.' }
    }
    if (step.block === 'search' && step.mode === 'calendar' && step.period === null) {
      return { key, field: 'period', message: "Choisissez une période pour l'agenda." }
    }
    if (step.block === 'search' && step.mode === 'topic' && isBlank(step.text)) {
      return { key, field: 'text', message: "Écrivez ce qu'il faut chercher." }
    }
    if ((step.block === 'read' || step.block === 'write') && isBlank(step.instructions)) {
      const message =
        step.block === 'read' ? "Dites ce qu'il faut relever." : 'Écrivez la consigne.'
      return { key, field: 'instructions', message }
    }
  }
  return null
}

function isBlank(text: string): boolean {
  return text.trim() === ''
}
