import { renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { apiError, calls, mockFetch } from '../../test/fetch'
import { jpeg, previewId, previewRoute, stubObjectUrls } from '../../test/previews'
import { usePreview } from './usePreview'

let urls: ReturnType<typeof stubObjectUrls>
beforeEach(() => (urls = stubObjectUrls()))
afterEach(() => {
  urls.restore()
  vi.restoreAllMocks()
})

const show = (id = previewId(1)) => renderHook(() => usePreview('org-acme', id))

it('chaque montage redemande, sans cache, et oublie l’image en partant (FR-20, FR-22)', async () => {
  const spy = mockFetch({ [previewRoute(1)]: jpeg })
  for (const n of [1, 2]) {
    const { result, unmount } = show()
    expect(result.current).toEqual({ status: 'loading' })
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', url: `blob:made-${n}` }))
    expect(urls.revoked).toHaveLength(n - 1)
    unmount()
    expect(urls.revoked).toHaveLength(n)
  }
  expect(calls(spy).map((call) => `${call.method} ${call.path}`)).toEqual([
    previewRoute(1),
    previewRoute(1),
  ])
  for (const [, init] of spy.mock.calls) {
    expect(init?.cache).toBe('no-store')
    expect(new Headers(init?.headers).get('X-Organization-Id')).toBe('org-acme')
  }
})

it('identifiant en forme d’adresse : aucune requête (FR-21)', async () => {
  const spy = mockFetch({})
  const { result } = show('https://attaquant.example/x.jpg')
  await waitFor(() => expect(result.current.status).toBe('refused'))
  expect(spy).not.toHaveBeenCalled()
  expect(urls.made()).toBe(0)
})

it('fermée avant l’arrivée : requête annulée, aucune image faite', async () => {
  let answer: () => void = () => {}
  const spy = mockFetch({
    [previewRoute(1)]: (call) => new Promise((resolve) => (answer = () => resolve(jpeg(call)))),
  })
  const { unmount } = show()
  await waitFor(() => expect(spy).toHaveBeenCalled())
  unmount()
  expect(calls(spy)[0].signal?.aborted).toBe(true)
  answer()
  await new Promise((resolve) => setTimeout(resolve, 0))
  expect(urls.made()).toBe(0)
})

it('refus : son code, et si l’image est hors d’atteinte ou le serveur en panne', async () => {
  mockFetch({
    [previewRoute(1)]: apiError(403, 'not_a_knowledge_base_member'),
    [previewRoute(2)]: apiError(500, 'internal_error'),
  })
  const gone = show()
  await waitFor(() =>
    expect(gone.result.current).toEqual({
      status: 'refused',
      code: 'not_a_knowledge_base_member',
      isGone: true,
    }),
  )
  const failed = show(previewId(2))
  await waitFor(() => expect(failed.result.current).toMatchObject({ isGone: false }))
})
