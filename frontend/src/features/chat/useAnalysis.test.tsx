import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCsrfToken } from '../../lib/api'
import {
  APPROVE,
  METADATA,
  NORD,
  PLAN,
  PREPARE,
  REFUSE,
  RESULT,
  SMALL_PLAN,
  STOP,
  SUD,
  THREAD,
  analyzed,
  controlledStream,
  endedBy,
  ev,
  planned,
  read,
} from '../../test/analysis'
import { type Handler, apiError, callsTo, mockFetch, noContent, sse } from '../../test/fetch'
import { MY_LIMIT_REACHED, refusedByLimit } from '../../test/fixtures'
import { useAnalysis } from './useAnalysis'

const ORG = 'org-acme'
const KEPT = [NORD.document_id, SUD.document_id]
const START = { modelId: PLAN.model.id, knowledgeBaseIds: ['kb-1'] }

/** The Analyst with its first plan on screen; `routes` answer what follows. */
async function withPlan(routes: Record<string, Handler | Handler[]> = {}) {
  const spy = mockFetch({ [PREPARE]: planned(SMALL_PLAN), ...routes })
  const hook = renderHook(() => useAnalysis(ORG))
  await act(() => hook.result.current.send('Compare les préavis', START))
  expect(state(hook)).toMatchObject({ status: 'planned', plan: SMALL_PLAN, refusal: null })
  return { spy, ...hook }
}

type Hook = { result: { current: ReturnType<typeof useAnalysis> } }
const state = ({ result }: Hook) => result.current.turns.at(-1)?.state

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('useAnalysis', () => {
  it("un plan, l'accord pour les documents gardés, puis le résultat", async () => {
    const stream = controlledStream()
    const { spy, result } = await withPlan({ [APPROVE]: stream.handler })
    expect(result.current.model).toEqual(PLAN.model)

    let over: Promise<void> | undefined
    act(() => {
      over = result.current.approve([SUD.document_id])
    })
    expect(state({ result })).toMatchObject({ status: 'planned', busy: 'approving' })
    act(() => stream.push(METADATA + read(0, 1)))
    await waitFor(() =>
      expect(state({ result })).toEqual({
        status: 'reading',
        documents: [SUD],
        progress: { step: 'read', documents_read: 0, documents_total: 1 },
        stopping: false,
      }),
    )
    expect(result.current.isBusy).toBe(true)
    act(() => {
      stream.push(ev('final', RESULT) + ev('done'))
      stream.end()
    })
    await act(async () => over)

    expect(state({ result })).toEqual({
      status: 'finished',
      documents: [SUD],
      final: RESULT,
      conversationId: THREAD,
    })
    expect(result.current.isBusy).toBe(false)
    expect(callsTo(spy, APPROVE).map((c) => c.body)).toEqual([
      { document_ids: [SUD.document_id] },
    ])
  })

  it("un nouveau message remplace le plan, qui ne peut plus être approuvé", async () => {
    const stream = controlledStream()
    const { spy, result } = await withPlan({
      [PREPARE]: [planned(SMALL_PLAN), stream.handler],
      [APPROVE]: analyzed(),
    })
    act(() => void result.current.send('Et pour les pénalités ?', START))
    // Until the server accepts the message, the plan is still there, but can no longer be used.
    expect(result.current.turns.map((t) => t.state)).toMatchObject([
      { status: 'planned', busy: 'replacing' },
      { status: 'preparing' },
    ])
    await act(() => result.current.approve(KEPT))
    act(() => stream.push(METADATA))
    await waitFor(() =>
      expect(result.current.turns.map((t) => t.state.status)).toEqual(['replaced', 'preparing']),
    )
    await act(() => result.current.approve(KEPT))

    expect(callsTo(spy, APPROVE)).toHaveLength(0)
    // The next message belongs to the same conversation: neither the bases nor the model again.
    expect(callsTo(spy, PREPARE)[1].body).toEqual({
      message: 'Et pour les pénalités ?',
      thread_id: THREAD,
    })
  })

  it('un double clic sur « Approuver » ne demande la lecture qu\'une fois', async () => {
    const { spy, result } = await withPlan({ [APPROVE]: analyzed() })
    await act(async () => {
      await Promise.all([result.current.approve(KEPT), result.current.approve(KEPT)])
    })
    expect(callsTo(spy, APPROVE)).toHaveLength(1)
    expect(state({ result })).toMatchObject({ status: 'finished' })
  })

  it('refuser le plan : rien n\'est lu', async () => {
    const { spy, result } = await withPlan({ [REFUSE]: noContent() })
    await act(() => result.current.refuse())
    expect(state({ result })).toEqual({ status: 'refused' })
    await act(() => result.current.approve(KEPT))
    expect(callsTo(spy, APPROVE)).toHaveLength(0)
  })

  it.each([
    ['analysis_already_running', 409],
    ['documents_not_in_plan', 422],
    ['conversation_model_not_confidential', 409],
    ['no_readable_knowledge_base', 409],
  ])('refus %s : le plan reste en attente', async (code, status) => {
    const { spy, result } = await withPlan({ [APPROVE]: [apiError(status, code), analyzed()] })
    await act(() => result.current.approve(KEPT))
    expect(state({ result })).toEqual({
      status: 'planned',
      plan: SMALL_PLAN,
      busy: null,
      refusal: { code },
    })
    await act(() => result.current.approve(KEPT))
    expect(state({ result })).toMatchObject({ status: 'finished' })
    expect(callsTo(spy, APPROVE)).toHaveLength(2)
  })

  it("limite atteinte à l'accord : le plan attend encore, avec les montants", async () => {
    const spending = { ...MY_LIMIT_REACHED, needed_usd: 1.71, available_usd: 0.4 }
    const { result } = await withPlan({ [APPROVE]: [refusedByLimit(spending), analyzed()] })
    await act(() => result.current.approve(KEPT))
    expect(state({ result })).toEqual({
      status: 'planned',
      plan: SMALL_PLAN,
      busy: null,
      refusal: { code: 'spending_limit_reached', spending },
    })
    await act(() => result.current.approve(KEPT))
    expect(state({ result })).toMatchObject({ status: 'finished' })
  })

  it('message suivant refusé par une limite : le plan précédent sert encore', async () => {
    const { spy, result } = await withPlan({
      [PREPARE]: [planned(SMALL_PLAN), refusedByLimit()],
      [APPROVE]: analyzed(),
    })
    let sent: boolean | undefined
    await act(async () => void (sent = await result.current.send('Et les pénalités ?', START)))
    expect(sent).toBe(false)
    expect(result.current.refusal).toEqual({
      code: 'spending_limit_reached',
      spending: MY_LIMIT_REACHED,
    })
    expect(result.current.turns).toHaveLength(1)
    expect(state({ result })).toMatchObject({ status: 'planned', busy: null })

    await act(() => result.current.approve(KEPT))
    expect(callsTo(spy, APPROVE)).toHaveLength(1)
    expect(state({ result })).toMatchObject({ status: 'finished' })
    expect(result.current.refusal).toBeNull()
  })

  it('autre refus du message suivant : le plan est remplacé, comme avant', async () => {
    const { result } = await withPlan({
      [PREPARE]: [planned(SMALL_PLAN), apiError(503, 'embedding_model_unavailable')],
    })
    await act(() => result.current.send('Et les pénalités ?', START))
    expect(result.current.turns.map((t) => t.state.status)).toEqual(['replaced', 'failed'])
  })

  it('plan_not_pending : le plan ne sert plus', async () => {
    const { spy, result } = await withPlan({ [APPROVE]: apiError(409, 'plan_not_pending') })
    await act(() => result.current.approve(KEPT))
    expect(state({ result })).toEqual({ status: 'failed', code: 'plan_not_pending' })
    await act(() => result.current.approve(KEPT))
    expect(callsTo(spy, APPROVE)).toHaveLength(1)
  })

  it("arrêter : la route d'arrêt d'abord, puis le flux est fermé, sans résultat", async () => {
    const stream = controlledStream()
    let cutBeforeTheRoute: boolean | undefined
    const { spy, result } = await withPlan({
      [APPROVE]: stream.handler,
      [STOP]: () => {
        cutBeforeTheRoute = callsTo(spy, APPROVE)[0].signal?.aborted
        return new Response(null, { status: 204 })
      },
    })
    act(() => void result.current.approve(KEPT))
    act(() => stream.push(METADATA + read(1, 2)))
    await waitFor(() => expect(state({ result })).toMatchObject({ status: 'reading' }))
    await act(async () => {
      await Promise.all([result.current.stop(), result.current.stop()])
    })

    expect(callsTo(spy, STOP)).toHaveLength(1)
    expect(cutBeforeTheRoute).toBe(false)
    expect(callsTo(spy, APPROVE)[0].signal?.aborted).toBe(true)
    expect(state({ result })).toEqual({ status: 'stopped', during: 'analysis' })
    expect(result.current.isBusy).toBe(false)
  })

  it("résultat reçu pendant l'arrêt : il était déjà enregistré, il s'affiche", async () => {
    const stream = controlledStream()
    const { result } = await withPlan({
      [APPROVE]: stream.handler,
      [STOP]: async () => {
        stream.push(ev('final', RESULT)) // the stream is not closed yet
        await waitFor(() => expect(state({ result })).toMatchObject({ status: 'finished' }))
        return new Response(null, { status: 204 })
      },
    })
    act(() => void result.current.approve(KEPT))
    act(() => stream.push(METADATA))
    await waitFor(() => expect(state({ result })).toMatchObject({ status: 'reading' }))
    await act(() => result.current.stop())
    expect(state({ result })).toMatchObject({ status: 'finished', final: RESULT })
  })

  it("la route d'arrêt en échec : le flux est fermé quand même", async () => {
    const stream = controlledStream()
    const { spy, result } = await withPlan({
      [APPROVE]: stream.handler,
      [STOP]: apiError(500, 'internal_error'),
    })
    act(() => void result.current.approve(KEPT))
    act(() => stream.push(METADATA))
    await waitFor(() => expect(state({ result })).toMatchObject({ status: 'reading' }))
    await act(() => result.current.stop())
    expect(callsTo(spy, APPROVE)[0].signal?.aborted).toBe(true)
    expect(state({ result })).toEqual({ status: 'stopped', during: 'analysis' })
  })

  it('arrêter la préparation : le flux est fermé, sans analyse à arrêter', async () => {
    const stream = controlledStream()
    const spy = mockFetch({ [PREPARE]: stream.handler })
    const { result } = renderHook(() => useAnalysis(ORG))
    act(() => void result.current.send('Compare', START))
    act(() => stream.push(METADATA + ev('step', { step: 'search' })))
    await waitFor(() =>
      expect(state({ result })).toEqual({ status: 'preparing', progress: { step: 'search' } }),
    )
    await act(() => result.current.stop())
    expect(callsTo(spy, PREPARE)[0].signal?.aborted).toBe(true)
    expect(state({ result })).toEqual({ status: 'stopped', during: 'preparation' })
  })

  it("quitter l'écran ferme le flux", async () => {
    const stream = controlledStream()
    const { spy, result, unmount } = await withPlan({ [APPROVE]: stream.handler })
    act(() => void result.current.approve(KEPT))
    act(() => stream.push(METADATA + read(0, 2)))
    await waitFor(() => expect(state({ result })).toMatchObject({ status: 'reading' }))
    expect(callsTo(spy, APPROVE)[0].signal?.aborted).toBe(false)
    unmount()
    expect(callsTo(spy, APPROVE)[0].signal?.aborted).toBe(true)
  })

  it('erreur avant le flux de la préparation : son code, aucun plan', async () => {
    mockFetch({ [PREPARE]: apiError(503, 'embedding_model_unavailable') })
    const { result } = renderHook(() => useAnalysis(ORG))
    await act(() => result.current.send('Compare', START))
    expect(state({ result })).toEqual({ status: 'failed', code: 'embedding_model_unavailable' })
    expect(result.current.model).toBeNull()
  })

  it('sans la permission : la conversation ne peut plus servir', async () => {
    mockFetch({ [PREPARE]: apiError(403, 'permission_denied') })
    const { result } = renderHook(() => useAnalysis(ORG))
    await act(() => result.current.send('Compare', START))
    expect(result.current.forbidden).toBe(true)
  })

  it.each([
    ['analysis_access_lost', { status: 'failed', code: 'analysis_access_lost' }],
    ['analysis_model_not_allowed', { status: 'failed', code: 'analysis_model_not_allowed' }],
    ['analysis_stopped', { status: 'stopped', during: 'analysis' }],
  ])('erreur %s pendant la lecture : aucun résultat', async (code, expected) => {
    const { result } = await withPlan({ [APPROVE]: endedBy(code) })
    await act(() => result.current.approve(KEPT))
    expect(state({ result })).toEqual(expected)
  })

  it.each([
    ['absent', METADATA + read(0, 2) + ev('done')],
    ['mal formé', METADATA + ev('final', { ...RESULT, readings: undefined }) + ev('done')],
    ['après une erreur', METADATA + ev('error', { code: 'agent_error' }) + ev('final', RESULT)],
  ])('`final` %s : aucun résultat', async (_, body) => {
    const { result } = await withPlan({ [APPROVE]: sse(body) })
    await act(() => result.current.approve(KEPT))
    expect(state({ result })).toEqual({ status: 'failed', code: 'agent_error' })
  })

  it.each([
    ['un résultat sans accord', METADATA + ev('final', RESULT) + ev('done')],
    ['un plan sans conversation', ev('plan', SMALL_PLAN) + ev('done')],
  ])('préparation, %s : ignoré', async (_, body) => {
    mockFetch({ [PREPARE]: sse(body) })
    const { result } = renderHook(() => useAnalysis(ORG))
    await act(() => result.current.send('Compare', START))
    expect(state({ result })).toEqual({ status: 'failed', code: 'agent_error' })
  })

  it('connexion perdue pendant la lecture : une erreur, et le plan ne sert plus', async () => {
    const stream = controlledStream()
    const { result } = await withPlan({ [APPROVE]: stream.handler })
    act(() => void result.current.approve(KEPT))
    act(() => stream.push(METADATA + read(0, 2)))
    await waitFor(() => expect(state({ result })).toMatchObject({ status: 'reading' }))
    act(() => stream.cut())
    await waitFor(() =>
      expect(state({ result })).toEqual({ status: 'failed', code: 'network_error' }),
    )
  })

  it('« Nouveau » ferme le flux et oublie la conversation', async () => {
    const stream = controlledStream()
    const { spy, result } = await withPlan({
      [PREPARE]: [planned(SMALL_PLAN), planned()],
      [APPROVE]: stream.handler,
    })
    act(() => void result.current.approve(KEPT))
    act(() => stream.push(METADATA))
    await waitFor(() => expect(state({ result })).toMatchObject({ status: 'reading' }))
    act(() => result.current.reset())
    expect(callsTo(spy, APPROVE)[0].signal?.aborted).toBe(true)
    expect(result.current.turns).toEqual([])
    expect(result.current.model).toBeNull()

    await act(() => result.current.send('Autre demande', START))
    expect(callsTo(spy, PREPARE)[1].body).toMatchObject({ knowledge_base_ids: ['kb-1'] })
    expect(result.current.turns).toHaveLength(1)
  })
})

it('reopens an Analyst thread without sending a model or bases (spec 014)', async () => {
  const spy = mockFetch({ [PREPARE]: planned(SMALL_PLAN) })
  const { result } = renderHook(() => useAnalysis(ORG, { id: THREAD, model: PLAN.model }))
  expect(result.current.model).toEqual(PLAN.model)
  await act(() => result.current.send('Encore', START))
  expect(callsTo(spy, PREPARE).map((call) => call.body)).toEqual([
    { message: 'Encore', thread_id: THREAD },
  ])
})
