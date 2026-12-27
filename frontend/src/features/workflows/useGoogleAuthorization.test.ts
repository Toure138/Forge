import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCsrfToken } from '../../lib/api'
import { type Handler, calls, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { useGoogleAuthorization } from './useGoogleAuthorization'

const CONNECTION = 'GET /api/drive/mail-connection'
const AUTHORIZE = 'POST /api/drive/mail-authorizations'
const NONE = json({ status: 'none', google_email: null })
const ACTIVE = json({ status: 'active', google_email: 'carole@acme.test' })

function start(connection: Handler | Handler[], opened: Window | null = {} as Window) {
  const fetch = mockFetch({ [AUTHORIZE]: noContent(), [CONNECTION]: connection })
  const open = vi.fn((..._args: unknown[]) => {
    // The window opens only after the authorization is prepared, once per start.
    expect(callsTo(fetch, AUTHORIZE)).toHaveLength(open.mock.calls.length)
    return opened
  })
  vi.stubGlobal('open', open)
  const onAuthorized = vi.fn()
  const hook = renderHook(() => useGoogleAuthorization('mail', onAuthorized))
  return { fetch, open, onAuthorized, hook }
}

beforeEach(() => {
  setCsrfToken('csrf-carole')
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  setCsrfToken(null)
})

describe('useGoogleAuthorization', () => {
  it('fenêtre ouverte après le POST, sur l’adresse fixe ; relue toutes les 2 s ; reprend une fois', async () => {
    const { fetch, open, onAuthorized, hook } = start([NONE, NONE, ACTIVE])
    await act(() => hook.result.current.start())

    expect(open).toHaveBeenCalledOnce()
    expect(open.mock.calls[0][0]).toBe('/api/drive/mail-authorize')
    expect(callsTo(fetch, AUTHORIZE)[0].headers.get('X-CSRF-Token')).toBe('csrf-carole')
    expect(hook.result.current.state).toEqual({ status: 'waiting', blocked: false })

    await act(() => vi.advanceTimersByTimeAsync(1_999))
    expect(callsTo(fetch, CONNECTION)).toHaveLength(0)
    await act(() => vi.advanceTimersByTimeAsync(1))
    expect(callsTo(fetch, CONNECTION)).toHaveLength(1)
    await act(() => vi.advanceTimersByTimeAsync(4_000))
    expect(callsTo(fetch, CONNECTION)).toHaveLength(3)
    expect(onAuthorized).toHaveBeenCalledOnce()
    expect(hook.result.current.state).toEqual({ status: 'idle' })

    await act(() => vi.advanceTimersByTimeAsync(60_000))
    expect(callsTo(fetch, CONNECTION)).toHaveLength(3)
    expect(onAuthorized).toHaveBeenCalledOnce()
  })

  it('fenêtre bloquée : l’état le dit (un lien l’ouvrira) et la relecture continue', async () => {
    const { onAuthorized, hook } = start([NONE, ACTIVE], null)
    await act(() => hook.result.current.start())
    expect(hook.result.current.state).toEqual({ status: 'waiting', blocked: true })
    await act(() => vi.advanceTimersByTimeAsync(4_000))
    expect(onAuthorized).toHaveBeenCalledOnce()
  })

  it('délai : 5 minutes au plus, puis plus aucune requête', async () => {
    const { fetch, onAuthorized, hook } = start(NONE)
    await act(() => hook.result.current.start())
    await act(() => vi.advanceTimersByTimeAsync(5 * 60_000))
    expect(hook.result.current.state).toEqual({ status: 'expired' })
    const seen = calls(fetch).length
    await act(() => vi.advanceTimersByTimeAsync(60_000))
    expect(calls(fetch)).toHaveLength(seen)
    expect(callsTo(fetch, CONNECTION).length).toBeLessThanOrEqual(150)
    expect(onAuthorized).not.toHaveBeenCalled()
  })

  it('annuler, ou quitter l’écran, arrête la relecture', async () => {
    const { fetch, hook } = start(NONE)
    await act(() => hook.result.current.start())
    act(() => hook.result.current.cancel())
    expect(hook.result.current.state).toEqual({ status: 'idle' })
    await act(() => vi.advanceTimersByTimeAsync(10_000))
    expect(callsTo(fetch, CONNECTION)).toHaveLength(0)

    await act(() => hook.result.current.start())
    hook.unmount()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(callsTo(fetch, CONNECTION)).toHaveLength(0)
  })

  it('préparation refusée : le code, aucune fenêtre', async () => {
    mockFetch({ [AUTHORIZE]: json({ code: 'drive_unavailable', message: 'x' }, 503) })
    const open = vi.fn()
    vi.stubGlobal('open', open)
    const { result } = renderHook(() => useGoogleAuthorization('mail', vi.fn()))
    await act(() => result.current.start())
    expect(result.current.state).toEqual({ status: 'failed', code: 'drive_unavailable' })
    expect(open).not.toHaveBeenCalled()
  })
})
