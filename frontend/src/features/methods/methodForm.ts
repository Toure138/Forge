/**
 * What the editor of a method holds (spec 039, plan P8): its texts, its bases and its questions.
 * What may not change (a capability, a link between tasks) is not in it. A question takes the place
 * of words in the texts, and is written there `{{its name}}`.
 */
import type {
  CalendarPeriod,
  ExpectedItem,
  MethodDetail,
  MethodDraft,
  MethodTask,
  MethodTexts,
  MissionCapability,
  ProposedVariable,
  VariableKind,
} from '../../lib/api'

/** The bounds of the server (`schemas/methods.py`, `schemas/missions.py`). */
export const MAX = {
  name: 80,
  description: 300,
  sentence: 300,
  taskName: 80,
  callText: 2000,
  instructions: 1500,
  question: 200,
  variableName: 30,
  answer: 200,
  addressesAnswer: 2000,
  variables: 5,
  constraints: 5,
  items: 8,
} as const

/** The arguments of a call to an external tool: only their texts are written here. */
type Arguments = Record<string, unknown>

export interface TaskForm {
  capability: MissionCapability
  /** What is told, never changed. */
  recentDays: MethodTask['recent_days']
  period: CalendarPeriod | null
  tool: Pick<NonNullable<MethodTask['tool']>, 'server' | 'host' | 'name' | 'kind'> | null
  /** Of the mail and of the calendar; null for the others. */
  words: string | null
  calls: Arguments[]
  name: string
  instructions: string
  expected: string
  baseIds: string[]
}

export interface VariableForm {
  name: string
  question: string
  kind: VariableKind
  /** The words that it took the place of, as far as they are known here. */
  value: string | null
}

export interface MethodForm {
  name: string
  description: string
  goal: string
  deliverable: string
  constraints: string[]
  tasks: TaskForm[]
  items: ExpectedItem[]
  variables: VariableForm[]
}

const READS_MINE: readonly MissionCapability[] = ['mail', 'calendar']

/** Every text in the arguments of a call, however deep, with where it is. */
export function textsIn(value: unknown, path: readonly string[] = []): { path: string[]; text: string }[] {
  if (typeof value === 'string') return [{ path: [...path], text: value }]
  if (typeof value !== 'object' || value === null) return []
  return Object.entries(value).flatMap(([key, inner]) => textsIn(inner, [...path, key]))
}

/** The same arguments, each text through `change`: neither a name nor another value moves. */
export function changeTexts<Value>(
  value: Value,
  change: (text: string, path: readonly string[]) => string,
  path: readonly string[] = [],
): Value {
  const changed = (inner: unknown): unknown => {
    if (typeof inner === 'string') return change(inner, path)
    if (Array.isArray(inner)) {
      return inner.map((one: unknown, i) => changeTexts(one, change, [...path, String(i)]))
    }
    if (typeof inner !== 'object' || inner === null) return inner
    return Object.fromEntries(
      Object.entries(inner).map(([key, one]) => [key, changeTexts(one, change, [...path, key])]),
    )
  }
  return changed(value) as Value
}

export function formOf(source: MethodDraft | MethodDetail): MethodForm {
  const { goal, deliverable, constraints, tasks, expected_items: items, variables } = source
  const { name, description } = 'name' in source ? source : { name: '', description: '' }
  return {
    name,
    description,
    goal,
    deliverable,
    constraints,
    tasks: tasks.map((task) => ({
      capability: task.capability,
      name: task.name,
      instructions: task.instructions,
      expected: task.expected,
      baseIds: task.knowledge_bases.map((base) => base.id),
      recentDays: task.recent_days,
      period: task.period,
      tool: task.tool,
      words: READS_MINE.includes(task.capability) ? (task.words ?? '') : null,
      calls: task.tool === null ? [] : task.tool.calls.map((call) => JSON.parse(call) as Arguments),
    })),
    items,
    variables: variables.map((variable) => ({ ...variable, value: null })),
  }
}

export function textsOf(form: MethodForm): MethodTexts {
  return {
    name: form.name.trim(),
    description: form.description.trim(),
    goal: form.goal.trim(),
    deliverable: form.deliverable.trim(),
    constraints: form.constraints.map((text) => text.trim()),
    tasks: form.tasks.map(({ name, instructions, expected, baseIds, words, calls }) => ({
      name: name.trim(),
      instructions: instructions.trim(),
      expected: expected.trim(),
      knowledge_base_ids: baseIds,
      words: words === null ? null : words.trim(),
      calls: calls.map((call) => JSON.stringify(call)),
    })),
    expected_items: form.items.map(({ text, form: shape }) => ({ text: text.trim(), form: shape })),
    variables: form.variables.map(({ name, question }) => ({ name, question: question.trim() })),
  }
}

/** Every text of the plan, each through `change`; never the name of the method, nor a question. */
function mapTexts(form: MethodForm, change: (text: string) => string): MethodForm {
  return {
    ...form,
    goal: change(form.goal),
    deliverable: change(form.deliverable),
    constraints: form.constraints.map(change),
    tasks: form.tasks.map((task) => ({
      ...task,
      name: change(task.name),
      instructions: change(task.instructions),
      expected: change(task.expected),
      words: task.words === null ? null : change(task.words),
      calls: task.calls.map((call) => changeTexts(call, change)),
    })),
    items: form.items.map((item) => ({ ...item, text: change(item.text) })),
  }
}

export const written = (name: string) => `{{${name}}}`
const PLACES = /(\{\{[^{}]*\}\})/
const LETTER = '[\\p{L}\\p{N}]'
const NAME = new RegExp(`^${LETTER}+(?:[ '\u2019-]${LETTER}+)*$`, 'u')

/** `words` as whole words, never in what is already a question: « mars » is not in « marsouin ». */
function wordsIn(words: string): RegExp {
  const exact = words.replace(/[.*+?^${}()|[\]\\/-]/g, '\\$&')
  return new RegExp(`(?<!${LETTER})${exact}(?!${LETTER})`, 'gu')
}

export interface CandidateMistake {
  at: 'value' | 'name' | 'question'
  message: string
}

/** The form with a new question in place of its words, or why it cannot be. */
export function withVariable(
  form: MethodForm,
  { value, name, question }: ProposedVariable,
): MethodForm | CandidateMistake {
  const words = value.trim()
  const called = name.trim()
  if (words === '') return { at: 'value', message: 'Écrivez les mots à remplacer.' }
  if (called.length > MAX.variableName || !NAME.test(called)) {
    return { at: 'name', message: 'Un nom court, avec des lettres et des chiffres.' }
  }
  if (form.variables.some((one) => one.name.toLowerCase() === called.toLowerCase())) {
    return { at: 'name', message: 'Ce nom est déjà pris.' }
  }
  if (question.trim() === '') return { at: 'question', message: 'Écrivez la question.' }
  const wanted = wordsIn(words)
  let found = false
  const changed = mapTexts(form, (text) =>
    text
      .split(PLACES)
      .map((part, i) => {
        if (i % 2 === 1) return part
        return part.replace(wanted, () => {
          found = true
          return written(called)
        })
      })
      .join(''),
  )
  if (!found) return { at: 'value', message: 'Ces mots ne sont dans aucun texte.' }
  const variable: VariableForm = {
    name: called,
    question: question.trim(),
    kind: 'text',
    value: words,
  }
  return { ...changed, variables: [...form.variables, variable] }
}

/** The words come back in the texts; without them, the name of the question stands there. */
export function withoutVariable(form: MethodForm, index: number): MethodForm {
  const { name, value } = form.variables[index]
  const back = mapTexts(form, (text) => text.replaceAll(written(name), value ?? name))
  return { ...back, variables: form.variables.toSpliced(index, 1) }
}

/** Where a mistake is: the field with this key. */
export interface Mistake {
  at: string
  message: string
}

const EMPTY = 'Écrivez ce texte.'

/** The key of a text of a call. */
export const callKey = (task: number, call: number, path: readonly string[]) =>
  `task-${task}-call-${call}-${JSON.stringify(path)}`

/** The first thing that the server would refuse, in the order of the screen. */
export function mistakeIn(form: MethodForm): Mistake | null {
  if (form.name.trim() === '') return { at: 'name', message: 'Donnez un nom à cette méthode.' }
  const unasked = form.variables.findIndex(({ question }) => question.trim() === '')
  if (unasked !== -1) return { at: `variable-${unasked}`, message: 'Écrivez la question.' }
  /** `free`: it may be empty (no filter of words, or a text that a call leaves so). */
  const texts: [at: string, text: string, free?: boolean][] = [
    ['goal', form.goal],
    ['deliverable', form.deliverable],
    ...form.constraints.map((text, i): [string, string] => [`constraint-${i}`, text]),
    ...form.tasks.flatMap(({ name, instructions, expected, words, calls }, i): typeof texts => [
      [`task-${i}-name`, name],
      [`task-${i}-instructions`, instructions],
      [`task-${i}-expected`, expected],
      ...(words === null ? [] : [[`task-${i}-words`, words, true] satisfies (typeof texts)[number]]),
      ...calls.flatMap((call, j) =>
        textsIn(call).map(({ path, text }): (typeof texts)[number] => [
          callKey(i, j, path),
          text,
          true,
        ]),
      ),
    ]),
    ...form.items.map(({ text }, i): [string, string] => [`item-${i}`, text]),
  ]
  const names = new Set(form.variables.map(({ name }) => name))
  for (const [at, text, free] of texts) {
    if (free !== true && text.trim() === '') return { at, message: EMPTY }
    const unknown = [...text.matchAll(/\{\{([^{}]*)\}\}/g)].find(([, name]) => !names.has(name))
    if (unknown) return { at, message: `« ${unknown[0]} » n'a pas de question.` }
  }
  const without = form.tasks.findIndex(
    ({ capability, baseIds }) => capability === 'search' && baseIds.length === 0,
  )
  if (without !== -1) return { at: `task-${without}-bases`, message: 'Choisissez au moins une base.' }
  const unused = form.variables.findIndex(
    ({ name, kind }) => kind === 'text' && !texts.some(([, text]) => text.includes(written(name))),
  )
  if (unused === -1) return null
  return { at: `variable-${unused}`, message: "Cette question n'est utilisée dans aucun texte." }
}
