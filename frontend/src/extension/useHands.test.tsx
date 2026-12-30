import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { type FakeTab, fakeChrome } from '../test/chrome'
import {
  ACTING,
  CRM,
  FILLED,
  FORM_ELEMENTS,
  actionOf,
  actionRoutes,
  proposalOf,
  seenAs,
  setupOf,
} from '../test/copilot'
import { type Handler, apiError, calls, callsTo, json, mockFetch } from '../test/fetch'
import type { CopilotActionsProposal } from './copilotApi'
import type { Order } from './hands'
import { useCopilot } from './useCopilot'
import { useHands } from './useHands'

const PROPOSE = 'POST /api/copilot/actions'
const DONE = 'POST /api/copilot/actions/done'
const SETUP = 'GET /api/copilot/setup'
const LATER = { timeout: 3_000 }

afterEach(() => {
  cleanup() // before `chrome` goes
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

interface Setting {
  proposal?: CopilotActionsProposal
  routes?: Record<string, Handler | Handler[]>
  tab?: Partial<FakeTab>
}
async function shared({ proposal, routes, tab }: Setting = {}) {
  const browser = fakeChrome({ 1: { url: CRM, elements: FORM_ELEMENTS, ...tab }, 2: { url: CRM } })
  await browser.local.set({ link: 'the-token', levels: { 'crm.example.com': 'standard' } })
  const spy = mockFetch(actionRoutes(proposal, routes))
  const { result } = renderHook(() => {
    const copilot = useCopilot()
    return { copilot, hands: useHands(copilot) }
  })
  await waitFor(() => expect(result.current.copilot.setup).not.toBeNull())
  await act(() => browser.session.set({ gesture: { tabId: 1, at: 1 } }))
  await waitFor(() => expect(result.current.copilot.page.status).toBe('ready'))
  await waitFor(() => expect(result.current.copilot.models.status).toBe('ready'))
  const state = () => result.current.hands.state
  const until = (step: string) => waitFor(() => expect(state().step).toBe(step), LATER)
  return { browser, spy, result, state, until }
}
type Shared = Awaited<ReturnType<typeof shared>>

async function proposed(setting: Setting = {}) {
  const all = await shared(setting)
  let answer: { refused: string } | null = null
  await act(async () => {
    answer = await all.result.current.hands.propose('Remplis la fiche')
  })
  return { ...all, answer: answer as { refused: string } | null }
}
/** The gestures done in the page: never the outlines nor the readings. */
const done = ({ browser }: Shared) => browser.orders.filter((order) => order.do === 'act')
const accept = ({ result }: Shared) =>
  act(async () => {
    void result.current.hands.accept()
  })
const confirm = ({ result }: Shared, isAgreed = true) =>
  act(async () => result.current.hands.confirm(isAgreed))
const states = ({ state }: Shared) => {
  const now = state()
  return 'items' in now ? now.items.map((one) => one.state) : []
}

describe('demander (AC-1, AC-11)', () => {
  it('les éléments partent sans ce qui est déjà écrit, sans l’adresse ni les signes', async () => {
    const all = await proposed()
    const [{ body }] = callsTo(all.spy, PROPOSE)
    expect(body).toMatchObject({ question: 'Remplis la fiche', knowledge_base_ids: [] })
    expect((body as { elements: unknown[] }).elements).toEqual([
      { n: 1, kind: 'text', label: 'Nom', options: [], filled: true, blocked: false },
      { n: 2, kind: 'choice', label: 'Civilité', options: ['—', 'Madame', 'Monsieur'], filled: false, blocked: false },
      { n: 3, kind: 'button', label: 'Envoyer', options: [], filled: false, blocked: false },
      { n: 4, kind: 'button', label: 'Payer', options: [], filled: false, blocked: true },
      { n: 5, kind: 'button', label: 'Détails', options: [], filled: false, blocked: false },
    ])
    expect(JSON.stringify(calls(all.spy))).not.toContain('TEMOIN')
    expect(JSON.stringify([...all.browser.local.kept, ...all.browser.session.kept])).not.toContain('TEMOIN')
  })

  it.each([
    ['hors de la liste', { ...ACTING, action_sites: ['autre.example.com'] }],
    ['coupé', setupOf()],
    ['avec un ancien lien', { ...ACTING, may_act: false, needs_new_link: true }],
  ])('%s : rien n’est relevé, rien ne part, même demandé', async (_, setup) => {
    const all = await shared({ routes: { [SETUP]: json(setup) } })
    expect(all.result.current.hands.canAct).toBe(false)
    expect(all.result.current.hands.needsNewLink).toBe(setup.needs_new_link)
    await act(async () => void (await all.result.current.hands.propose('Remplis')))
    expect([callsTo(all.spy, PROPOSE), all.browser.orders]).toEqual([[], []])
  })

  it('un refus se dit, et rien n’est montré', async () => {
    const all = await proposed({ routes: { [PROPOSE]: apiError(502, 'copilot_no_proposal') } })
    expect(all.answer?.refused).toMatch(/rien pu proposer/)
    expect(all.state().step).toBe('idle')
  })
})

describe('Forge n’est pas cru sur parole (AC-2, AC-5)', () => {
  it.each([
    ['onze gestes', Array.from({ length: 11 }, () => actionOf(5, 'scroll'))],
    ['un élément jamais montré', [actionOf(77, 'fill', 'x')]],
    ['un geste qui ne va pas', [actionOf(1, 'click')]],
    ['deux fois le même champ', [actionOf(1, 'fill', 'a'), actionOf(1, 'fill', 'b')]],
    ['une valeur sans origine', [actionOf(1, 'fill', 'a', { origin: null })]],
    ['une option inconnue', [actionOf(2, 'choose', 'Docteur')]],
    ['un geste inconnu', [actionOf(1, 'open' as never, 'https://x.example')]],
  ])('%s : tout est refusé', async (_, actions) => {
    const all = await proposed({ proposal: proposalOf(actions) })
    expect(all.answer?.refused).toMatch(/rien pu proposer/)
    expect(all.browser.orders.map((order) => order.do)).toEqual(['look'])
  })

  it('payer, ou écrire une carte, reste à la personne', async () => {
    const all = await proposed({
      proposal: proposalOf([actionOf(4, 'click'), actionOf(1, 'fill', '4111 1111 1111 1111')]),
    })
    expect(all.state()).toMatchObject({ step: 'proposed', items: [], byHand: ['Payer', 'Nom'] })
    await accept(all)
    expect(done(all)).toEqual([])
  })
})

describe('faire (AC-3, AC-4)', () => {
  it('rien avant l’accord ; ensuite les valeurs affichées, corrections comprises', async () => {
    const all = await proposed()
    expect(all.browser.orders.map((order) => order.do)).toEqual(['look', 'mark'])
    // The page gets outlines and numbers, never a value.
    expect(JSON.stringify(all.browser.orders)).not.toMatch(/Pangolin|Madame/)
    act(() => all.result.current.hands.edit('1', 'Corrigé'))
    expect(all.state()).toMatchObject({ items: [{ origin: 'person', value: 'Corrigé' }, {}, {}] })
    await accept(all)
    await all.until('confirming')
    expect(all.browser.permissions.request).toHaveBeenCalledWith({ origins: ['https://crm.example.com/*'] })
    expect(done(all)).toEqual([
      { do: 'act', n: 1, kind: 'fill', value: 'Corrigé' },
      { do: 'act', n: 2, kind: 'choose', value: 'Madame' },
    ])
    expect(callsTo(all.spy, DONE)).toEqual([])

    await confirm(all)
    await all.until('over')
    expect(done(all).at(-1)).toEqual({ do: 'act', n: 3, kind: 'click', value: '' })
    expect(all.state()).toMatchObject({ ending: 'done', canUndo: false })
    expect(callsTo(all.spy, DONE).map((call) => call.body)).toEqual([
      {
        filled: 1, chosen: 1, checked: 0, clicked: 1, confirmed: 1, refused: 0, uncertain: 0,
        undone: false, ending: 'done', model_id: FILLED.model.id,
      },
    ])
  })

  it('le clic qui engage refusé n’est pas fait ; un clic sans effet part avec la liste', async () => {
    const all = await proposed({ proposal: proposalOf([actionOf(3, 'click'), actionOf(5, 'click')]) })
    await accept(all)
    await all.until('confirming')
    expect(done(all).map((order) => 'n' in order && order.n)).toEqual([5])
    await confirm(all, false)
    await all.until('over')
    expect(states(all)).toEqual(['done', 'declined'])
    expect(done(all)).toHaveLength(1)
  })

  it('ce qui part a changé pendant la confirmation : arrêt', async () => {
    let read = 0
    const answers = (order: Order) =>
      order.do === 'form' ? { to: null, more: 0, hidden: 0, fields: [{ label: String(++read) }] } : undefined
    const all = await proposed({ proposal: proposalOf([actionOf(3, 'click')]), tab: { answers } })
    await accept(all)
    await all.until('confirming')
    await confirm(all)
    await all.until('over')
    expect([done(all), all.state()]).toMatchObject([[], { ending: 'changed' }])
  })

  it('deux clics sur l’accord ne font la liste qu’une fois', async () => {
    const all = await proposed({ proposal: proposalOf([actionOf(5, 'click')]) })
    await act(async () => {
      void all.result.current.hands.accept()
      void all.result.current.hands.accept()
    })
    await all.until('over')
    expect(done(all)).toHaveLength(1)
    expect(callsTo(all.spy, DONE)).toHaveLength(1)
  })

  it('une autre page donnée pendant la question de Chrome : rien ne se fait', async () => {
    const all = await proposed()
    let give: (isGiven: boolean) => void = () => {}
    all.browser.permissions.request.mockReturnValue(new Promise<boolean>((resolve) => (give = resolve)))
    await accept(all)
    await act(() => all.browser.session.set({ gesture: { tabId: 2, at: 2 } }))
    await all.until('idle')
    await act(async () => give(true))
    expect([done(all), all.state().step]).toEqual([[], 'idle'])
  })

  it('Chrome refuse le site : rien n’est fait, la liste reste', async () => {
    const all = await proposed()
    all.browser.permissions.request.mockResolvedValue(false)
    await accept(all)
    expect(all.state()).toMatchObject({ step: 'proposed', refused: expect.stringMatching(/Chrome/) })
    expect(done(all)).toEqual([])
  })
})

describe('s’arrêter (AC-1, AC-6)', () => {
  it.each(['changed', 'unseen', 'interrupted'])('« %s » arrête la suite', async (answer) => {
    const answers = (order: Order) => (order.do === 'act' ? answer : undefined)
    const all = await proposed({ tab: { answers } })
    await accept(all)
    await all.until('over')
    expect(states(all)).toEqual([answer, 'waiting', 'waiting'])
    expect(done(all)).toHaveLength(1)
  })

  it.each([
    ['un autre onglet', { active: false }],
    ['une autre page du site', { url: 'https://crm.example.com/autre' }],
  ])('%s arrête tout', async (_, change) => {
    const all = await proposed()
    Object.assign(all.browser.tabs[1], change)
    await accept(all)
    await all.until('over')
    expect([done(all), all.state()]).toMatchObject([[], { ending: 'changed' }])
  })

  it.each([
    [setupOf(), /n'autorise pas le copilote à agir/],
    [{ ...ACTING, action_sites: [] }, /ne peut pas agir sur ce site/],
    [{ ...ACTING, forbidden_sites: ['example.com'] }, /interdit/],
  ])('le réglage changé depuis est obéi', async (now, said) => {
    const all = await proposed({ routes: { [SETUP]: [json(ACTING), json(ACTING), json(now)] } })
    await accept(all)
    await all.until('over')
    expect([done(all), all.state()]).toMatchObject([[], { message: expect.stringMatching(said) }])
  })

  it('« Arrêter » pendant une confirmation : le clic n’est pas fait', async () => {
    const all = await proposed()
    await accept(all)
    await all.until('confirming')
    act(() => all.result.current.hands.stop())
    await all.until('over')
    expect(all.state()).toMatchObject({ ending: 'stopped', canUndo: true })
    expect(done(all)).toHaveLength(2)
  })

  it('une autre page donnée : l’ancienne est oubliée, et rien d’elle ne se fait plus', async () => {
    const all = await proposed()
    await accept(all)
    await all.until('confirming')
    await act(() => all.browser.session.set({ gesture: { tabId: 2, at: 2 } }))
    await all.until('idle')
    await waitFor(() => expect(callsTo(all.spy, DONE)).toHaveLength(1))
    expect(callsTo(all.spy, DONE)[0].body).toMatchObject({ filled: 1, clicked: 0, ending: 'stopped' })
    expect(all.browser.orders.some((order) => order.do === 'forget')).toBe(true)
    expect(done(all)).toHaveLength(2)
    expect(all.state().step).toBe('idle')
  })
})

describe('après (AC-7, AC-11)', () => {
  it('un clic incertain n’est jamais refait, et ce que dit la page est cité', async () => {
    const answers = (order: Order) =>
      order.do === 'act' ? 'uncertain' : order.do === 'said' ? ['Bien reçu'] : undefined
    const all = await proposed({ proposal: proposalOf([actionOf(3, 'click')]), tab: { answers } })
    await accept(all)
    await all.until('confirming')
    await confirm(all)
    await all.until('over')
    expect(all.state()).toMatchObject({ said: ['Bien reçu'], canUndo: false })
    expect([done(all).length, states(all)]).toEqual([1, ['uncertain']])
  })

  it('remettre comme avant, une fois ; dit en nombres ; la page est ensuite rendue', async () => {
    const all = await proposed({ proposal: proposalOf([actionOf(1, 'fill', 'Pangolin')]) })
    await accept(all)
    await all.until('over')
    expect([all.state(), callsTo(all.spy, DONE)]).toMatchObject([{ canUndo: true }, []])
    await act(() => all.result.current.hands.undo())
    expect(all.state()).toMatchObject({ canUndo: false, undone: { restored: 1, kept: 0 } })
    expect(callsTo(all.spy, DONE).map((call) => call.body)).toMatchObject([{ filled: 1, undone: true }])
    act(() => all.result.current.hands.close())
    expect([all.state().step, all.result.current.copilot.page.status]).toEqual(['idle', 'none'])
    expect(callsTo(all.spy, DONE)).toHaveLength(1)
    expect(all.browser.orders.at(-1)).toEqual({ do: 'forget' })
  })

  it('un champ que la page traite dès qu’il change a sa propre confirmation', async () => {
    const reacting = seenAs(1, 'text', 'Quantité', {}, { reacts: true })
    const all = await proposed({
      proposal: proposalOf([actionOf(1, 'fill', '3')]),
      tab: { elements: [reacting] },
    })
    await accept(all)
    await all.until('confirming')
    expect(done(all)).toEqual([])
  })
})
