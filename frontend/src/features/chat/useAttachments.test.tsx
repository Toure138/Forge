import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCsrfToken } from '../../lib/api'
import { PLAN, THREAD } from '../../test/analysis'
import { ADD, ADD_RAG, LIST, added, attachment, listed, pdf } from '../../test/attachments'
import { type Handler, apiError, callsTo, json, jsonResponse, mockFetch, noContent } from '../../test/fetch'
import { REFRESH_INTERVAL_MS, useAttachments } from './useAttachments'

const started = vi.fn()
/** Lets the answers already given be read. */
const settle = () => act(() => vi.advanceTimersByTimeAsync(0))
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

/** The hook of a conversation, whose first file may create it, as `useChat` does. */
function open(id: string | null, routes: Record<string, Handler | Handler[]>) {
  const spy = mockFetch(routes)
  const view = renderHook(
    ({ conversation }) => useAttachments('org-acme', conversation, started, id !== null),
    { initialProps: { conversation: id } },
  )
  started.mockImplementation(({ id: created }) => view.rerender({ conversation: created }))
  return { ...view, spy, files: () => view.result.current }
}

beforeEach(() => {
  setCsrfToken('csrf-carole')
  vi.useFakeTimers()
  started.mockReset()
})
afterEach(() => {
  setCsrfToken(null)
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('useAttachments (spec 017)', () => {
  it('relit la liste toutes les 3 s tant qu’un fichier n’est pas lu, puis plus (FR-12)', async () => {
    const { files, spy } = open(THREAD, {
      [LIST]: [
        json(listed(attachment({ status: 'pending' }))),
        json(listed(attachment({ status: 'processing' }))),
        json(listed(attachment())),
      ],
    })
    await settle()
    expect(files().list?.attachments[0].status).toBe('pending')
    await wait(REFRESH_INTERVAL_MS - 1)
    expect(callsTo(spy, LIST)).toHaveLength(1)
    await wait(1)
    expect(files().announcement).toBe('Offre.pdf : En cours')
    await wait(REFRESH_INTERVAL_MS)
    expect(files().announcement).toBe('Offre.pdf : Prêt')
    await wait(10 * REFRESH_INTERVAL_MS)
    expect(callsTo(spy, LIST)).toHaveLength(3)
  })

  it('une relecture ratée garde les états et recommence ; plus rien une fois l’écran quitté', async () => {
    const { files, spy, unmount } = open(THREAD, {
      [LIST]: [json(listed(attachment({ status: 'pending' }))), apiError(503, 'unavailable')],
    })
    await settle()
    await wait(REFRESH_INTERVAL_MS)
    expect(files().error).toBe('unavailable')
    expect(files().list?.attachments).toHaveLength(1)
    await wait(REFRESH_INTERVAL_MS)
    expect(callsTo(spy, LIST)).toHaveLength(3)
    unmount()
    await vi.advanceTimersByTimeAsync(5 * REFRESH_INTERVAL_MS)
    expect(callsTo(spy, LIST)).toHaveLength(3)
  })

  it('ne demande rien pour une conversation neuve sans fichier', async () => {
    const { rerender, spy } = open(null, {})
    rerender({ conversation: THREAD }) // started by a question
    await settle()
    expect(spy).not.toHaveBeenCalled()
  })

  it('envoie un par un ; le premier crée la conversation, les autres y vont (FR-3)', async () => {
    let answer: (response: Response) => void = () => {}
    const { files, spy } = open(null, {
      [ADD_RAG]: () => new Promise((resolve) => (answer = resolve)),
      [ADD]: json(added({ id: 'file-2', name: 'Deux.pdf' }), 201),
      [LIST]: json(listed(attachment())),
    })
    act(() => files().choose([pdf(), pdf('Deux.pdf')]))
    const [first, second] = files().chosen
    expect(files().confidential).toBe(false)
    act(() => files().setLevel(first.key, 'standard'))
    act(() => files().setLevel(second.key, 'confidential'))
    expect(files().confidential).toBe(true)

    act(() => void files().send({ kind: 'rag', knowledgeBaseIds: ['kb-1'], modelId: 'm' }))
    await settle()
    expect(callsTo(spy, ADD)).toHaveLength(0)
    await act(async () => answer(jsonResponse(added(), 201)))
    await settle()

    expect(started).toHaveBeenCalledExactlyOnceWith({ id: THREAD, model: PLAN.model })
    const [create] = callsTo(spy, ADD_RAG)
    expect(create.query.getAll('knowledge_base_ids')).toEqual(['kb-1'])
    expect(create.query.get('model_id')).toBe('m')
    expect(create.headers.get('X-Attachment-Level')).toBe('standard')
    const [next] = callsTo(spy, ADD)
    expect(next.headers.get('X-Attachment-Level')).toBe('confidential')
    expect(next.headers.get('X-File-Name')).toBe('Deux.pdf')
    expect(files()).toMatchObject({ chosen: [], isSending: false, confidential: undefined })
  })

  it('un refus n’arrête pas les autres ; un format refusé ne part pas', async () => {
    const { files, spy } = open(THREAD, {
      [LIST]: json(listed()),
      [ADD]: [apiError(409, 'too_many_attachments'), json(added(), 201)],
    })
    await settle()
    act(() => files().choose([pdf('Un.pdf'), new File(['x'], 'virus.exe'), pdf('Deux.pdf')]))
    for (const { key } of files().chosen) act(() => files().setLevel(key, 'standard'))
    await act(() => files().send(null))
    expect(callsTo(spy, ADD)).toHaveLength(2)
    expect(files().chosen.map((f) => [f.file.name, f.status, f.refusal?.code])).toEqual([
      ['Un.pdf', 'refused', 'too_many_attachments'],
      ['virus.exe', 'refused', 'unsupported_format'],
    ])
    expect(files().hasWaiting).toBe(false)
  })

  it('supprime, annonce et relit le volume (FR-20)', async () => {
    const { files, spy } = open(THREAD, {
      [LIST]: [json(listed(attachment())), json(listed())],
      [`DELETE /api/conversations/${THREAD}/attachments/file-offre`]: noContent(),
    })
    await settle()
    await act(() => files().remove(attachment()))
    expect(files().list?.attachments).toEqual([])
    expect(files().announcement).toBe('Offre.pdf : fichier supprimé')
    expect(callsTo(spy, LIST)).toHaveLength(2)
  })

  it('« Nouveau » oublie tout et arrête l’envoi', async () => {
    let signal: AbortSignal | undefined
    const { files } = open(null, {
      [ADD_RAG]: (call) => {
        signal = call.signal
        return new Promise(() => {})
      },
    })
    act(() => files().choose([pdf()]))
    act(() => files().setLevel(files().chosen[0].key, 'standard'))
    act(() => void files().send({ kind: 'rag', knowledgeBaseIds: [] }))
    act(() => files().reset())
    expect(signal?.aborted).toBe(true)
    expect(files()).toMatchObject({ chosen: [], isSending: false, list: null })
    expect(started).not.toHaveBeenCalled()
  })
})
