import { describe, expect, it } from 'vitest'
import { type Step, type StepState, endSteps, withRagStep, withTool } from './steps'

type RagEvent = Parameters<typeof withRagStep>[1]
type ToolEvent = Parameters<typeof withTool>[1]

const CONTEXT: RagEvent = { name: 'contextualization' }
const SEARCH: RagEvent = { name: 'retrieval', status: 'start' }
const FOUND: RagEvent = { name: 'retrieval', status: 'end', passages: 6, documents: 2 }
const WRITE: RagEvent = { name: 'generation' }
const CHECK: RagEvent = { name: 'verification' }
const AGAIN: RagEvent = { name: 'rephrasing' }
const skipped = (name: 'contextualization' | 'retrieval' | 'rephrasing' | 'generation'): RagEvent => ({
  name,
  status: 'skipped',
})

const rag = (...events: RagEvent[]) => events.reduce<Step[]>(withRagStep, [])
const start = (name: string): ToolEvent => ({ name, status: 'start' })
const end = (name: string): ToolEvent => ({ name, status: 'end' })
const failed = (name: string): ToolEvent => ({ name, status: 'skipped' })
const tools = (...events: ToolEvent[]) => events.reduce<Step[]>(withTool, [])

const states = (steps: readonly Step[]) => steps.map(({ name, state }) => [name, state])

describe('les étapes d’une réponse (FR-10)', () => {
  it('chaque fin donne chaque état', () => {
    const cases: [steps: Step[], expected: [string, StepState][]][] = [
      [rag(SEARCH), [['retrieval', 'running']]],
      // The end of a search, then the start of another step.
      [rag(SEARCH, FOUND, WRITE), [['retrieval', 'done'], ['generation', 'running']]],
      [rag(CONTEXT, SEARCH), [['contextualization', 'done'], ['retrieval', 'running']]],
      [endSteps(rag(SEARCH, FOUND, WRITE, CHECK), 'done'), [['retrieval', 'done'], ['generation', 'done'], ['verification', 'done']]],
      [endSteps(rag(SEARCH, FOUND, WRITE), 'failed'), [['retrieval', 'done'], ['generation', 'failed']]],
      [endSteps(rag(SEARCH, FOUND, WRITE), 'stopped'), [['retrieval', 'done'], ['generation', 'stopped']]],
      // The four steps that the answer does without.
      [rag(CONTEXT, skipped('contextualization'), SEARCH), [['contextualization', 'skipped'], ['retrieval', 'running']]],
      [rag(SEARCH, skipped('retrieval'), SEARCH, FOUND), [['retrieval', 'skipped'], ['retrieval', 'done']]],
      [rag(CHECK, AGAIN, skipped('rephrasing')), [['verification', 'done'], ['rephrasing', 'skipped']]],
      [endSteps(rag(SEARCH, FOUND, WRITE, skipped('generation')), 'done'), [['retrieval', 'done'], ['generation', 'skipped']]],
    ]
    for (const [steps, expected] of cases) expect(states(steps)).toEqual(expected)
  })

  it('une recherche tient sur une ligne, avec ses nombres', () => {
    expect(rag({ ...SEARCH, query: 'préavis du bail Sud' }, FOUND)).toEqual([
      {
        kind: 'rag',
        name: 'retrieval',
        state: 'done',
        query: 'préavis du bail Sud',
        found: { passages: 6, documents: 2 },
      },
    ])
  })

  it('même outil de suite : une étape et un nombre', () => {
    const times = (steps: readonly Step[]) =>
      steps.map((step) => [step.name, step.state, step.kind === 'tool' ? step.times : 0])

    expect(times(tools(start('a'), end('a'), start('a')))).toEqual([['a', 'running', 2]])
    expect(times(tools(start('a'), end('a'), start('a'), failed('a')))).toEqual([['a', 'skipped', 2]])
    expect(times(tools(start('a'), failed('a'), start('a'), end('a')))).toEqual([['a', 'done', 2]])
    // Another tool between the two: three steps.
    expect(times(tools(start('a'), end('a'), start('b'), end('b'), start('a')))).toEqual([
      ['a', 'done', 1],
      ['b', 'done', 1],
      ['a', 'running', 1],
    ])
  })

  it('plusieurs outils à la fois : chacun en cours jusqu’à sa propre fin', () => {
    expect(states(tools(start('a'), start('a'), end('a')))).toEqual([['a', 'running']])
    expect(states(tools(start('a'), start('b'), end('b')))).toEqual([['a', 'running'], ['b', 'done']])
    expect(states(endSteps(tools(start('a'), start('b'), end('b')), 'failed'))).toEqual([
      ['a', 'failed'],
      ['b', 'done'],
    ])
    // The end of a tool that never started changes nothing.
    expect(states(tools(start('a'), end('a'), end('a'), end('c')))).toEqual([['a', 'done']])
  })
})
