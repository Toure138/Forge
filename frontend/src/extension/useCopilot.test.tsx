import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { type FakeChrome, PAGE_TEXT, fakeChrome } from '../test/chrome'
import { RULES, copilotRoutes, setupOf, usable } from '../test/copilot'
import { type FetchSpy, type Handler, apiError, calls, callsTo, json, mockFetch } from '../test/fetch'
import { OPUS_MODEL, QWEN_MODEL } from '../test/fixtures'
import { MAX_TEXT } from './pageAccess'
import { useCopilot } from './useCopilot'

const ASK = 'POST /api/copilot/ask'
const MODELS = 'POST /api/copilot/models'
const ADDRESS = 'https://guide.example.com/eleve?id=TEMOIN'
const PAGE = { site: 'guide.example.com', title: 'Guide des achats', text: PAGE_TEXT }

afterEach(() => {
  cleanup() // before `chrome` goes
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

async function opened(
  tabs: Parameters<typeof fakeChrome>[0] = { 1: { url: ADDRESS } },
  routes: Record<string, Handler | Handler[]> = {},
) {
  const browser = fakeChrome(tabs)
  await browser.local.set({ link: 'the-token' })
  const spy = mockFetch(copilotRoutes(routes))
  const { result } = renderHook(() => useCopilot())
  await waitFor(() => expect(result.current.setup).not.toBeNull())
  await waitFor(() => expect(result.current.models.status).not.toBe('loading'))
  return { browser, spy, result }
}
type Opened = Awaited<ReturnType<typeof opened>>

/** The gesture, until the page is read or refused. */
async function share({ browser, result }: Opened, tabId = 1) {
  await gesture(browser, tabId)
  await waitFor(() => expect(['none', 'reading']).not.toContain(result.current.page.status))
}
const gesture = (browser: FakeChrome, tabId: number) =>
  act(() => browser.session.set({ gesture: { tabId, at: Math.random() } }))

const send = ({ result }: Opened, question = 'Quel est le plafond ?') =>
  act(() => result.current.send(question))
const sent = (spy: FetchSpy) => callsTo(spy, ASK).map((call) => call.body)

describe('ce qui part (AC-3, AC-4)', () => {
  it('exactement le texte affiché, le titre et le site', async () => {
    const all = await opened()
    await share(all)
    const { page } = all.result.current
    if (page.status !== 'ready') throw new Error(page.status)
    act(() => all.result.current.chooseLevel('standard'))
    await send(all)
    expect(sent(all.spy)).toEqual([
      {
        question: 'Quel est le plafond ?',
        page: { ...PAGE, text: page.page.text, level: 'standard' },
        knowledge_base_ids: [],
        model_id: OPUS_MODEL.id,
      },
    ])
    expect(JSON.stringify(calls(all.spy).map((call) => call.body))).not.toContain('TEMOIN')
    for (const { headers } of callsTo(all.spy, ASK)) {
      expect(headers.get('Authorization')).toBe('Bearer the-token')
      expect(headers.has('X-CSRF-Token')).toBe(false)
    }
    expect(all.spy.mock.calls.every(([, init]) => init?.credentials === 'omit')).toBe(true)
  })

  it('rien d’une page retirée ; sans page ni base, rien ne part', async () => {
    const all = await opened()
    await share(all)
    act(() => all.result.current.removePage())
    expect(all.result.current.canAsk).toBe(false)
    await send(all)
    expect(sent(all.spy)).toEqual([])
    act(() => all.result.current.setBases([RULES.id]))
    await waitFor(() => expect(all.result.current.canAsk).toBe(true))
    await send(all)
    expect(sent(all.spy)).toMatchObject([{ page: null, knowledge_base_ids: [RULES.id] }])
  })

  it('une longue page coupée, et rien d’une page presque vide', async () => {
    const all = await opened({
      1: { url: ADDRESS, read: { text: 'é'.repeat(MAX_TEXT), cut: true } },
      2: { url: ADDRESS, read: { text: 'Vide' } },
    })
    await share(all)
    expect(all.result.current.page).toMatchObject({ page: { cut: true } })
    await share(all, 2)
    await waitFor(() =>
      expect(all.result.current.page).toEqual({ status: 'refused', refusal: 'empty' }),
    )
    expect(all.result.current.canAsk).toBe(false)
    expect(sent(all.spy)).toEqual([])
  })
})

describe('le geste (AC-2)', () => {
  it('sans nouveau geste, aucun autre onglet n’est lu', async () => {
    const all = await opened({ 1: { url: ADDRESS }, 2: { url: 'https://b.example/' } })
    await share(all)
    const before = calls(all.spy).length
    // The person goes to other tabs, other pages; the panel is told nothing, and asks nothing.
    all.browser.tabs[1].url = 'https://guide.example.com/autre'
    await act(() => all.browser.session.set({ other: 1 }))
    expect(all.browser.ran).toEqual(['inspect 1', 'read 1'])
    expect(all.browser.session.kept.has('gesture')).toBe(false)
    expect(all.result.current.page).toMatchObject({ page: { site: 'guide.example.com' } })
    expect(calls(all.spy)).toHaveLength(before)
  })

  it('les réglages sont relus à chaque geste : coupé, un site interdit, et rien n’est lu', async () => {
    const all = await opened(
      { 1: { url: ADDRESS } },
      {
        'GET /api/copilot/setup': [
          json(setupOf()),
          json(setupOf({ access: 'off' })),
          json(setupOf({ forbidden_sites: ['example.com'] })),
        ],
      },
    )
    await share(all)
    expect(all.result.current.page).toMatchObject({ status: 'failed' })
    await gesture(all.browser, 1)
    await waitFor(() =>
      expect(all.result.current.page).toEqual({
        status: 'refused',
        refusal: 'copilot_site_forbidden',
      }),
    )
    expect(all.browser.ran).toEqual([])
  })

  it('un site que la personne interdit', async () => {
    const all = await opened()
    await share(all)
    await act(() => all.result.current.forbidSite())
    expect(all.result.current.page.status).toBe('none')
    expect(all.result.current.mySites).toEqual(['guide.example.com'])
    await share(all)
    expect(all.result.current.page).toMatchObject({ refusal: 'copilot_site_forbidden' })
    expect(all.browser.ran).toHaveLength(2)
  })
})

describe('niveau et modèle (AC-6)', () => {
  it('aucun envoi sans niveau ; choisi une fois, il est retenu pour ce site', async () => {
    const all = await opened()
    await share(all)
    expect(all.result.current.page).toMatchObject({ level: null })
    expect(all.result.current.canAsk).toBe(false)
    act(() => all.result.current.chooseLevel('confidential'))
    await waitFor(() => expect(all.result.current.canAsk).toBe(true))
    expect(callsTo(all.spy, MODELS).at(-1)?.body).toEqual({
      knowledge_base_ids: [],
      confidential_page: true,
    })
    await share(all)
    expect(all.result.current.page).toMatchObject({ level: 'confidential' })
  })

  it('un modèle choisi qui n’est plus permis n’est jamais remplacé', async () => {
    const all = await opened(
      { 1: { url: ADDRESS } },
      {
        [MODELS]: (call) =>
          json(
            (call.body as { confidential_page: boolean }).confidential_page
              ? usable({ models: [QWEN_MODEL], default_model_id: null })
              : usable(),
          )(call),
      },
    )
    act(() => all.result.current.chooseModel(OPUS_MODEL.id))
    await share(all)
    act(() => all.result.current.chooseLevel('confidential'))
    await waitFor(() => expect(all.result.current.selected).toBeUndefined())
    expect(all.result.current.canAsk).toBe(false)
  })

  it('page confidentielle non autorisée par l’organisation', async () => {
    const all = await opened(
      { 1: { url: ADDRESS } },
      { 'GET /api/copilot/setup': json(setupOf({ access: 'standard' })) },
    )
    await share(all)
    act(() => all.result.current.chooseLevel('confidential'))
    expect(all.result.current.isLevelAllowed).toBe(false)
    expect(all.result.current.canAsk).toBe(false)
  })
})

describe('la conversation', () => {
  it('se poursuit sans redire bases ni modèle ; un refus rend la question', async () => {
    const all = await opened()
    await share(all)
    act(() => all.result.current.chooseLevel('standard'))
    await send(all)
    expect(all.result.current.exchanges).toMatchObject([
      { status: 'done', text: 'Le plafond est de 800 euros [1].', site: 'guide.example.com' },
    ])
    await send(all, 'Et après ?')
    expect(sent(all.spy)[1]).toEqual({
      question: 'Et après ?',
      page: { ...PAGE, level: 'standard' },
      thread_id: 'thread-1',
    })
    all.spy.mockRestore()
    mockFetch(copilotRoutes({ [ASK]: apiError(403, 'copilot_off') }))
    const refused = await send(all, 'Encore ?')
    expect(refused).toEqual({ refused: 'Le copilote est coupé dans votre organisation.' })
    expect(all.result.current.exchanges).toHaveLength(2)
  })

  it('lien coupé : le jeton est oublié et plus rien ne reste', async () => {
    const all = await opened({ 1: { url: ADDRESS } }, { [ASK]: apiError(401, 'copilot_link_invalid') })
    await share(all)
    act(() => all.result.current.chooseLevel('standard'))
    await send(all)
    await waitFor(() => expect(all.result.current.link).toBe('unlinked'))
    expect(all.browser.local.kept.has('link')).toBe(false)
    expect(all.result.current).toMatchObject({ page: { status: 'none' }, exchanges: [] })
  })
})

it('aucun texte ni titre de page dans la mémoire du navigateur (AC-15)', async () => {
  const all = await opened()
  await share(all)
  act(() => all.result.current.chooseLevel('confidential'))
  await waitFor(() => expect(all.result.current.canAsk).toBe(true))
  await send(all)
  const { local, session } = all.browser
  const written = JSON.stringify([
    ...local.set.mock.calls,
    ...session.set.mock.calls,
    ...local.kept,
    { ...localStorage },
    { ...sessionStorage },
  ])
  expect(written).toContain('guide.example.com')
  expect(written).not.toMatch(/plafond|Guide des achats|TEMOIN|800/)
})
