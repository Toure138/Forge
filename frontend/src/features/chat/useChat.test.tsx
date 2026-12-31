import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCsrfToken } from '../../lib/api'
import { CITATION, MESSAGE, PLAN, THREAD, controlledStream, ev } from '../../test/analysis'
import { type Handler, apiError, callsTo, mockFetch, sse } from '../../test/fetch'
import { MY_LIMIT_REACHED } from '../../test/fixtures'
import { filesNotReadyMessage, partlyReadMessage } from './attachmentWords'
import { calculationFailedMessage } from './calculationWords'
import { type AgentTarget, useChat } from './useChat'

const ORG = 'org-acme'
const ASSISTANT: AgentTarget = { kind: 'builtin', name: 'assistant' }
const RAG: AgentTarget = { kind: 'builtin', name: 'rag' }
const CONFIGURED: AgentTarget = { kind: 'configured', id: 'ag-1' }
const ROUTES = new Map<AgentTarget, string>([
  [ASSISTANT, 'POST /api/agents/assistant/stream'],
  [RAG, 'POST /api/agents/rag/stream'],
  [CONFIGURED, 'POST /api/configured-agents/ag-1/stream'],
])
/** The agents whose answers are verified, then stored with the id told at the start. */
const VERIFIED: [string, AgentTarget][] = [
  ['rag', RAG],
  ['assistant configuré', CONFIGURED],
]

const metadata = (answerId?: string) =>
  ev('metadata', { thread_id: THREAD, model: PLAN.model, answer_id: answerId })
const token = (text: string) => ev('token', { text })
const SEARCH = ev('step', { name: 'retrieval', status: 'start' })
/** Spec 027: a column whose number was not found. */
const BLOCK = {
  version: 1,
  id: 'table-1',
  kind: 'chart',
  state: 'impossible',
  line: 1,
  rows: 2,
  columns: 2,
  charts: [],
  days: null,
  left_out: [],
  not_found: [1],
  too_large: false,
}
const FINAL = ev('final', {
  text: 'Trois mois [1].',
  outcome: 'answered',
  citations: [CITATION],
  message_id: MESSAGE,
  searched_question: null,
  truncated: false,
  blocks: [BLOCK],
})
const DONE = ev('done')

function chat(target: AgentTarget, handlers: Handler | Handler[]) {
  const route = ROUTES.get(target) ?? ''
  const spy = mockFetch({ [route]: handlers })
  const { result } = renderHook(() => useChat(ORG, target))
  return {
    result,
    bodies: () => callsTo(spy, route).map((call) => call.body),
    signal: (n: number) => callsTo(spy, route)[n].signal,
    last: () => result.current.messages.at(-1),
    /** Asks, without waiting for the answer. */
    ask: async (text: string) => {
      await act(async () => {
        void result.current.send(text)
        await Promise.resolve()
      })
    },
  }
}

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('arrêter, pour chaque assistant (FR-28, FR-29, AC-16)', () => {
  it('assistant : le texte reçu reste, la suite part dans la même conversation', async () => {
    const stream = controlledStream()
    const { result, ask, last, bodies, signal } = chat(ASSISTANT, [
      stream.handler,
      sse(metadata() + token('Bien sûr.') + DONE),
    ])
    await ask('Un')
    act(() => stream.push(metadata() + token('Voici **le')))
    await waitFor(() => expect(last()).toMatchObject({ content: 'Voici **le', ending: null }))

    act(() => result.current.stop())
    // At once, and the request is closed: the server then stops the model.
    expect(last()).toMatchObject({ kind: 'assistant', content: 'Voici **le', ending: 'stopped' })
    expect(result.current.isStreaming).toBe(false)
    expect(signal(0)?.aborted).toBe(true)

    await act(() => result.current.send('Deux'))
    expect(last()).toMatchObject({ content: 'Bien sûr.', ending: null })
    expect(result.current.messages).toHaveLength(4)
    expect(result.current.error).toBeNull()
    expect(bodies()).toEqual([{ message: 'Un' }, { message: 'Deux', thread_id: THREAD }])
  })

  it.each(VERIFIED)(
    '%s : le brouillon s’efface, les étapes restent, l’identifiant part avec chaque question',
    async (_, target) => {
      const [first, second] = [controlledStream(), controlledStream()]
      const { result, ask, last, bodies } = chat(target, [
        first.handler,
        sse(metadata('id-2') + FINAL + DONE),
        second.handler,
        sse(metadata('id-4') + FINAL + DONE),
      ])
      await ask('Un')
      act(() => first.push(metadata('id-1') + SEARCH + token('Brouillon')))
      await waitFor(() => expect(last()).toMatchObject({ answer: { draft: 'Brouillon' } }))
      act(() => result.current.stop())
      expect(last()).toMatchObject({
        steps: [{ name: 'retrieval', state: 'stopped' }],
        answer: { status: 'stopped' },
      })
      expect(JSON.stringify(result.current.messages)).not.toContain('Brouillon')
      expect(result.current.isStreaming).toBe(false)

      await act(() => result.current.send('Deux'))
      await ask('Trois')
      act(() => second.push(metadata('id-3')))
      await waitFor(() => expect(result.current.isStreaming).toBe(true))
      await act(async () => {
        await Promise.resolve()
        result.current.stop()
      })
      await act(() => result.current.send('Quatre'))

      expect(result.current.error).toBeNull()
      const next = { thread_id: THREAD }
      expect(bodies()).toEqual([
        { message: 'Un' },
        { ...next, message: 'Deux', stopped_answer_ids: ['id-1'] },
        { ...next, message: 'Trois', stopped_answer_ids: ['id-1'] },
        { ...next, message: 'Quatre', stopped_answer_ids: ['id-1', 'id-3'] },
      ])

      // Another conversation has nothing to do with them.
      act(() => result.current.reset())
      await act(() => result.current.send('Cinq'))
      expect(bodies().at(-1)).toEqual({ message: 'Cinq' })
    },
  )

  it('les 50 derniers identifiants, pas plus', async () => {
    const ids = Array.from({ length: 51 }, (_, i) => `id-${i}`)
    const streams = ids.map(() => controlledStream())
    const { result, ask, bodies } = chat(RAG, [
      ...streams.map((stream) => stream.handler),
      sse(metadata('last') + FINAL + DONE),
    ])
    for (const [i, id] of ids.entries()) {
      await ask('Encore')
      act(() => streams[i].push(metadata(id) + token(id)))
      await waitFor(() => expect(result.current.messages.at(-1)).toMatchObject({ answer: { draft: id } }))
      act(() => result.current.stop())
    }
    await act(() => result.current.send('Fin'))
    expect(bodies().at(-1)).toMatchObject({ stopped_answer_ids: ids.slice(1) })
  }, 30_000)

  it.each(VERIFIED)('%s : `final` reçu avant l’arrêt, affiché normalement', async (_, target) => {
    const stream = controlledStream()
    const { result, ask, last, bodies } = chat(target, [
      stream.handler,
      sse(metadata('id-2') + FINAL + DONE),
    ])
    await ask('Un')
    act(() => stream.push(metadata('id-1') + token('Brouillon') + FINAL))
    await waitFor(() => expect(last()).toMatchObject({ answer: { status: 'verified' } }))
    act(() => result.current.stop())
    expect(last()).toMatchObject({
      answer: { status: 'verified', final: { text: 'Trois mois [1].', blocks: [BLOCK] } },
    })
    expect(result.current.isStreaming).toBe(false)

    // It was read: it stays in the memory of the conversation.
    await act(() => result.current.send('Deux'))
    expect(bodies().at(-1)).toEqual({ message: 'Deux', thread_id: THREAD })
  })

  it('arrêt avant `metadata` : aucun identifiant, la question suivante ouvre une conversation', async () => {
    const { result, ask, last, bodies } = chat(RAG, [
      controlledStream().handler,
      sse(metadata('id-2') + FINAL + DONE),
    ])
    await ask('Un')
    act(() => result.current.stop())
    expect(last()).toMatchObject({ steps: [], answer: { status: 'stopped' } })
    expect(result.current.model).toBeNull()

    await act(() => result.current.send('Deux', { knowledgeBaseIds: ['kb-1'] }))
    expect(last()).toMatchObject({ answer: { status: 'verified' } })
    expect(bodies()).toEqual([{ message: 'Un' }, { message: 'Deux', knowledge_base_ids: ['kb-1'] }])
  })

  it('la fin d’un envoi arrêté ne touche pas à l’envoi suivant', async () => {
    const next = controlledStream()
    const { result, ask, last } = chat(ASSISTANT, [controlledStream().handler, next.handler])
    await ask('Un')
    await act(async () => {
      result.current.stop()
      void result.current.send('Deux')
      await Promise.resolve()
    })
    act(() => next.push(metadata() + token('Oui')))
    await waitFor(() => expect(last()).toMatchObject({ content: 'Oui', ending: null }))
    expect(result.current.isStreaming).toBe(true)
  })
})

describe('un affichage par image (plan, P9)', () => {
  /** The images of the browser, given by hand; none comes while the tab is hidden. */
  function images() {
    const waiting: FrameRequestCallback[] = []
    vi.spyOn(globalThis, 'requestAnimationFrame').mockImplementation((show) => waiting.push(show))
    return { waiting, next: () => act(() => waiting.splice(0).forEach((show) => show(0))) }
  }

  it('les morceaux reçus entre deux images sont affichés ensemble', async () => {
    const { waiting, next } = images()
    const stream = controlledStream()
    const { ask, last } = chat(ASSISTANT, stream.handler)
    await ask('Un')
    for (const text of ['Trois', ' mois', ' de']) {
      await act(async () => {
        stream.push(token(text))
        await new Promise((resolve) => setTimeout(resolve))
      })
    }
    expect(last()).toMatchObject({ content: '' })
    expect(waiting).toHaveLength(1)
    next()
    expect(last()).toMatchObject({ content: 'Trois mois de' })
  })

  it('un onglet caché ne perd rien : les autres événements et la fin affichent le texte', async () => {
    images()
    const stream = controlledStream()
    const { result, ask, last } = chat(ASSISTANT, stream.handler)
    await ask('Un')
    act(() => stream.push(token('Avant') + ev('tool', { name: 'search', status: 'start' })))
    await waitFor(() => expect(last()).toMatchObject({ content: 'Avant', steps: [{ name: 'search' }] }))
    act(() => stream.push(token(' après') + DONE))
    act(() => stream.end())
    await waitFor(() => expect(result.current.isStreaming).toBe(false))
    expect(last()).toMatchObject({ content: 'Avant après', ending: null })
  })

  it('arrêter montre d’abord ce qui est reçu', async () => {
    const { waiting } = images()
    const stream = controlledStream()
    const { result, ask, last } = chat(ASSISTANT, stream.handler)
    await ask('Un')
    act(() => stream.push(token('Reçu')))
    await waitFor(() => expect(waiting).toHaveLength(1))
    act(() => result.current.stop())
    expect(last()).toMatchObject({ content: 'Reçu', ending: 'stopped' })
  })
})

describe('connexion coupée (FR-27, AC-17)', () => {
  it.each<[string, (stream: ReturnType<typeof controlledStream>) => void]>([
    ['une erreur du réseau', (stream) => stream.cut()],
    ['une fin sans le dernier événement', (stream) => stream.end()],
  ])('assistant, %s : le texte reste, incomplet, et l’erreur est dite', async (_, cut) => {
    const stream = controlledStream()
    const { result, ask, last } = chat(ASSISTANT, stream.handler)
    await ask('Un')
    act(() => stream.push(metadata() + token('| a | b |\n|---|---|\n| 1')))
    await waitFor(() => expect(last()).toMatchObject({ ending: null, content: expect.stringMatching(/1$/) as string }))
    act(() => cut(stream))
    await waitFor(() => expect(last()).toMatchObject({ ending: 'cut' }))
    expect(last()).toMatchObject({ content: '| a | b |\n|---|---|\n| 1' })
    expect(result.current.error).toEqual({ code: 'network_error' })
    expect(result.current.isStreaming).toBe(false)
  })

  it.each(VERIFIED)('%s : le brouillon s’efface et l’erreur est dite', async (_, target) => {
    const stream = controlledStream()
    const { result, ask, last } = chat(target, stream.handler)
    await ask('Un')
    act(() => stream.push(metadata('id-1') + token('Brouillon')))
    await waitFor(() => expect(last()).toMatchObject({ answer: { draft: 'Brouillon' } }))
    act(() => stream.cut())
    await waitFor(() => expect(last()).toMatchObject({ answer: { status: 'failed' } }))
    expect(result.current.error).toEqual({ code: 'network_error' })
  })

  it('assistant, refusé avant tout texte : rien d’incomplet', async () => {
    const { result, last } = chat(ASSISTANT, apiError(409, 'model_unavailable'))
    await act(() => result.current.send('Un'))
    expect(last()).toMatchObject({ content: '', ending: null })
    expect(result.current.error).toMatchObject({ code: 'model_unavailable' })
  })
})

describe('étapes : fin, échec, coupure et arrêt (spec 026, FR-10)', () => {
  type Stream = ReturnType<typeof controlledStream>
  const step = (name: string, status?: string) => ev('step', { name, status })
  const tool = (name: string, status: string) => ev('tool', { name, status })
  const LIMIT = ev('notice', { code: 'spending_limit_reached', spending: MY_LIMIT_REACHED })
  const FAILED = ev('error', { code: 'model_unavailable', message: 'Raw.' })
  const end = (events: string) => (stream: Stream) => {
    stream.push(events)
    stream.end()
  }
  const WRITING =
    SEARCH + ev('step', { name: 'retrieval', status: 'end', passages: 6, documents: 2 }) + step('generation')

  async function statesAfter(target: AgentTarget, events: string, finish: (stream: Stream, stop: () => void) => void) {
    const stream = controlledStream()
    const { result, ask, last } = chat(target, stream.handler)
    const steps = () => {
      const message = last()
      return message === undefined || message.kind === 'user' ? [] : message.steps
    }
    await ask('Un')
    act(() => stream.push(metadata('id-1') + events))
    await waitFor(() => expect(steps().length).toBeGreaterThan(0))
    act(() => finish(stream, result.current.stop))
    await waitFor(() => expect(result.current.isStreaming).toBe(false))
    return steps().map(({ name, state }) => `${name} ${state}`)
  }

  it.each<[string, string, (stream: Stream, stop: () => void) => void, string[]]>([
    ['terminée', WRITING, end(FINAL + DONE), ['retrieval done', 'generation done']],
    ['en échec', WRITING, end(FAILED + DONE), ['retrieval done', 'generation failed']],
    ['coupée', WRITING, (stream) => stream.cut(), ['retrieval done', 'generation failed']],
    ['sans `final`', WRITING, end(DONE), ['retrieval done', 'generation failed']],
    ['arrêtée', WRITING, (_, stop) => stop(), ['retrieval done', 'generation stopped']],
    [
      'une étape passée',
      step('contextualization') + step('contextualization', 'skipped') + WRITING,
      end(step('verification') + FINAL + DONE),
      ['contextualization skipped', 'retrieval done', 'generation done', 'verification done'],
    ],
  ])('rag, %s', async (_, events, finish, expected) => {
    expect(await statesAfter(RAG, events, finish)).toEqual(expected)
  })

  const WORKING = tool('ls', 'start') + tool('ls', 'end') + tool('task', 'start')
  it.each<[string, (stream: Stream, stop: () => void) => void, string]>([
    ['terminée', end(tool('task', 'end') + DONE), 'done'],
    ['un outil sans fin', end(DONE), 'skipped'],
    ['une limite de dépense', end(LIMIT + DONE), 'failed'],
    ['en échec', end(FAILED + DONE), 'failed'],
    ['coupée', (stream) => stream.cut(), 'failed'],
    ['arrêtée', (_, stop) => stop(), 'stopped'],
  ])('assistant, %s', async (_, finish, expected) => {
    expect(await statesAfter(ASSISTANT, WORKING, finish)).toEqual(['ls done', `task ${expected}`])
  })
})

describe('MCP confirmation', () => {
  const confirm = { confirmation_id: 'confirm-1', server: {name: 'Tickets', host: 'tools.example.com'},
    tool: 'create', description: 'Create', arguments: [{name: 'text', value: 'Private'}],
    expires_at: '2099-01-01T00:00:00Z' }
  const route = 'POST /api/tool-confirmations/confirm-1'
  it.each(['approve', 'refuse'] as const)('continues the same answer: %s', async (decision) => {
    const spy = mockFetch({
      'POST /api/agents/assistant/stream': sse(metadata() + token('Before ') + ev('confirmation', confirm) + DONE),
      [route]: sse(token('after') + DONE),
    })
    const {result} = renderHook(() => useChat(ORG, ASSISTANT))
    await act(async () => { await result.current.send('Create', {toolServerId: 'tickets'}) })
    expect(result.current.confirmation?.event).toMatchObject(confirm)
    expect(result.current.isStreaming).toBe(false)
    expect(callsTo(spy, 'POST /api/agents/assistant/stream')[0].body).toMatchObject({tool_server_id: 'tickets'})
    expect(callsTo(spy, route)).toHaveLength(0)
    act(() => { result.current.decide(decision); result.current.decide(decision) })
    await waitFor(() => expect(result.current.isStreaming).toBe(false))
    expect(callsTo(spy, route).map((call) => call.body)).toEqual([{decision}])
    expect(result.current.confirmation).toBeNull()
    expect(result.current.messages).toHaveLength(2)
    expect(result.current.messages.at(-1)).toMatchObject({content: 'Before after'})
  })

  it('stops a resumed action stream', async () => {
    const resumed = controlledStream()
    const spy = mockFetch({
      'POST /api/agents/assistant/stream': sse(metadata() + ev('confirmation', confirm) + DONE),
      [route]: resumed.handler,
    })
    const {result} = renderHook(() => useChat(ORG, ASSISTANT))
    await act(async () => { await result.current.send('Create') })
    act(() => result.current.decide('approve'))
    await waitFor(() => expect(callsTo(spy, route)).toHaveLength(1))
    act(() => result.current.stop())
    expect(callsTo(spy, route)[0].signal?.aborted).toBe(true)
    expect(result.current.messages.at(-1)).toMatchObject({ending: 'stopped'})
    expect(result.current.confirmation).toBeNull()
  })
})

describe('reopening a conversation (spec 014)', () => {
  it.each([
    ['assistant', ASSISTANT], ['rag', RAG], ['configured', CONFIGURED],
  ] as const)('%s keeps its thread and omits first-message choices', async (_, target) => {
    const route = ROUTES.get(target) ?? ''
    const answer = target === ASSISTANT ? token('Done') : FINAL
    const spy = mockFetch({ [route]: sse(metadata() + answer + DONE) })
    const { result } = renderHook(() => useChat(ORG, target, { id: THREAD, model: PLAN.model }))
    expect(result.current.model).toEqual(PLAN.model)
    await act(() => result.current.send('Encore', {
      modelId: 'other-model', knowledgeBaseIds: ['other-base'],
    }))
    expect(callsTo(spy, route).map((call) => call.body)).toEqual([
      { message: 'Encore', thread_id: THREAD },
    ])
  })
})

it('reports a conversation deleted in another tab during a resumed send', async () => {
  const route = ROUTES.get(ASSISTANT) ?? ''
  mockFetch({ [route]: apiError(404, 'conversation_not_found') })
  const { result } = renderHook(() => useChat(ORG, ASSISTANT, { id: THREAD, model: PLAN.model }))
  await act(() => result.current.send('Encore'))
  expect(result.current.error?.code).toBe('conversation_not_found')
  expect(result.current.model).toEqual(PLAN.model)
})

describe('fichiers joints (spec 017)', () => {
  it.each([
    [1, "1 fichier joint n'est pas encore prêt : il n'a pas été lu pour cette question."],
    [2, "2 fichiers joints ne sont pas encore prêts : ils n'ont pas été lus pour cette question."],
  ])('fichiers pas prêts (%i) : leur nombre, avec la réponse (FR-13, AC-8)', async (count, words) => {
    const notice = ev('notice', { code: 'attachments_not_ready', count })
    const { result, last } = chat(RAG, sse(metadata() + notice + FINAL + DONE))
    await act(async () => void (await result.current.send('Quelle remise ?')))
    expect(last()).toMatchObject({ filesNotReady: count, answer: { status: 'verified' } })
    expect(filesNotReadyMessage(count)).toBe(words)
  })

  it('un fichier lu en partie : la part lue, avec la réponse (spec 047, AC-3)', async () => {
    const notice = ev('notice', { code: 'attachments_partly_read', read: 34, total: 210 })
    const { result, last } = chat(RAG, sse(metadata() + notice + FINAL + DONE))
    await act(async () => void (await result.current.send('Quel total ?')))
    expect(last()).toMatchObject({ partlyRead: { read: 34, total: 210 } })
    expect(partlyReadMessage(34, 210, false)).toBe('Fichier lu en partie : 34 extraits sur 210.')
    expect(partlyReadMessage(34, 210, true)).toBe(
      'Le calcul porte sur toutes les lignes. Le reste de la réponse vient de 34 extraits sur 210.',
    )
  })

  it('un calcul impossible est dit, avec sa raison (spec 048, AC-5)', async () => {
    const failed = { cause: 'not_calculable', doubtful: true } as const
    const notice = ev('notice', { code: 'calculation_failed', ...failed })
    const { result, last } = chat(RAG, sse(metadata() + notice + FINAL + DONE))
    await act(async () => void (await result.current.send('Quel total ?')))
    expect(last()).toMatchObject({ calculationFailed: failed })
    expect(calculationFailedMessage(failed)).toContain('Vérifiez les nombres')
  })

  it('un premier fichier commence la conversation : la question y va, sans modèle ni base', async () => {
    const { result, bodies } = chat(RAG, sse(metadata() + FINAL + DONE))
    act(() => result.current.begin({ id: THREAD, model: PLAN.model }))
    expect(result.current).toMatchObject({ conversationId: THREAD, model: PLAN.model })
    await act(async () => void (await result.current.send('Bonjour', { knowledgeBaseIds: ['kb'] })))
    expect(bodies()).toEqual([{ message: 'Bonjour', thread_id: THREAD }])
    act(() => result.current.reset())
    expect(result.current.conversationId).toBeNull()
  })
})
