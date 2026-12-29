import { createHash, webcrypto } from 'node:crypto'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { askChallenge, giveCode } from '../lib/copilotExtension'
import { type FakeChrome, fakeChrome } from '../test/chrome'
import { apiError, calls, callsTo, json, mockFetch } from '../test/fetch'
import { start } from './background'
import { FORGE_ORIGIN } from './origin'

const CLAIM = 'POST /api/copilot/claim'
const CHALLENGE = { type: 'forge.copilot.challenge' }
const CODE = { type: 'forge.copilot.code', code: 'code-of-forge' }
let chrome: FakeChrome

beforeEach(() => {
  vi.stubGlobal('crypto', webcrypto)
  chrome = fakeChrome({ 7: { url: 'https://secret.example.com/' } })
  start()
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('le geste ouvre le panneau et ne transmet que le numéro de l’onglet (AC-1)', () => {
  chrome.click(7)
  expect(chrome.sidePanel.open).toHaveBeenCalledWith({ windowId: 1 })
  expect(chrome.session.kept.get('gesture')).toEqual({ tabId: 7, at: expect.any(Number) })
  expect(chrome.ran).toEqual([])
  expect(chrome.local.setAccessLevel).toHaveBeenCalledWith({ accessLevel: 'TRUSTED_CONTEXTS' })
})

describe('relier (AC-11)', () => {
  it('le secret ne part qu’avec le code, une seule fois', async () => {
    const spy = mockFetch({ [CLAIM]: json({ token: 'the-token' }) })
    const { challenge } = (await chrome.say(FORGE_ORIGIN, CHALLENGE)) as { challenge: string }
    expect(calls(spy)).toEqual([])

    expect(await chrome.say(FORGE_ORIGIN, CODE)).toEqual({ linked: true })
    const [{ body, headers }] = callsTo(spy, CLAIM)
    const { code, verifier } = body as { code: string; verifier: string }
    expect(code).toBe('code-of-forge')
    expect(createHash('sha256').update(verifier).digest('base64url')).toBe(challenge)
    expect(headers.has('Authorization')).toBe(false)
    expect(spy.mock.calls[0][1]?.credentials).toBe('omit')
    expect(chrome.local.kept.get('link')).toBe('the-token')

    expect(await chrome.say(FORGE_ORIGIN, CODE)).toEqual({ linked: false })
    expect(callsTo(spy, CLAIM)).toHaveLength(1)
  })

  it('un code refusé, ou donné trop tard : pas de lien', async () => {
    const spy = mockFetch({ [CLAIM]: apiError(404, 'copilot_link_invalid') })
    await chrome.say(FORGE_ORIGIN, CHALLENGE)
    expect(await chrome.say(FORGE_ORIGIN, CODE)).toEqual({ linked: false })
    vi.useFakeTimers({ toFake: ['Date'] })
    await chrome.say(FORGE_ORIGIN, CHALLENGE)
    vi.setSystemTime(Date.now() + 121_000)
    expect(await chrome.say(FORGE_ORIGIN, CODE)).toEqual({ linked: false })
    expect(callsTo(spy, CLAIM)).toHaveLength(1)
    expect(chrome.local.kept.has('link')).toBe(false)
  })

  it.each([
    'http://localhost:5174',
    'https://localhost:5173',
    'http://localhost:5173.example.com',
    'https://evil.example.com',
    'null',
    undefined,
  ])('une autre origine (%s) n’obtient rien', async (origin) => {
    await chrome.say(FORGE_ORIGIN, CHALLENGE)
    const kept = chrome.session.kept.get('secret')
    expect(await chrome.say(origin, CHALLENGE)).toBeUndefined()
    expect(await chrome.say(origin, CODE)).toBeUndefined()
    expect(chrome.session.kept.get('secret')).toEqual(kept)
  })

  it('un message inconnu n’obtient rien', async () => {
    for (const message of [null, 'code', {}, { type: 'forge.copilot.read' }, { type: CODE.type }]) {
      expect(await chrome.say(FORGE_ORIGIN, message)).toBeUndefined()
    }
  })
})

describe('du côté de Forge', () => {
  it('parle à l’extension, ou dit qu’elle est absente', async () => {
    chrome.runtime.sendMessage.mockImplementation(
      (_id: string, message: unknown, reply: (answer: unknown) => void) => {
        void chrome.say(FORGE_ORIGIN, message).then(reply)
      },
    )
    mockFetch({ [CLAIM]: json({ token: 't' }) })
    expect(await askChallenge()).toMatch(/^[\w-]{43}$/)
    expect(await giveCode('c')).toBe(true)
    chrome.runtime.sendMessage.mockImplementation((_id, _message, reply) => reply(undefined))
    expect(await askChallenge()).toBeNull()
    vi.stubGlobal('chrome', undefined)
    expect(await askChallenge()).toBeNull()
    expect(await giveCode('c')).toBe(false)
  })
})
