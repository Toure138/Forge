import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import {
  type HistoryExchange,
  type MissionSending,
  type MissionView,
  type WebUse,
  setCsrfToken,
} from '../../lib/api'
import { MESSAGE, SOURCE, controlledStream, ev } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { HOSTILE_NAME, KB_CONTRATS } from '../../test/fixtures'
import {
  APPROVE,
  COSTS,
  FINAL,
  GET,
  METADATA,
  MISSION,
  PENDING,
  TASKS,
  step,
} from '../../test/mission'
import { MissionConversation } from './MissionConversation'
import { PastExchanges } from './PastExchanges'

/** The web in a Mission (spec 037): what is agreed, asked and cited. */
const ANSWER = `POST /api/missions/${MISSION}/sending`
const WORDS = 'indice Syntec 2026'
const PAGE = 'https://indices.example/syntec'
const WEB_PLAN: MissionView = {
  ...PENDING,
  tasks: [
    { ...TASKS[0], name: "Chercher l'indice", capability: 'web_search', instructions: WORDS, knowledge_bases: [], max_documents: null, recent_days: null },
    { ...TASKS[1], name: 'Lire la page', capability: 'web_read', after: [], addresses: [PAGE] },
    { ...TASKS[3], after: [0, 1] },
  ],
  offer: { ...PENDING.offer!, knowledge_bases: [] },
}
const ASKED: MissionSending = {
  sending_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  kind: 'search',
  texts: ['préavis Nord trois mois'],
  emails: [],
  events: [],
  tool: null,
  seconds: 600,
}
const USE: WebUse = {
  searches: [WORDS, `Seconde ${HOSTILE_NAME}`],
  sites: ['indices.example'],
  not_sent: 1,
  sources: [
    { n: 2, site: 'indices.example', title: `Indice ${HOSTILE_NAME}`, address: PAGE, read_at: '2026-12-29T11:58:00Z', extract: "L'indice vaut 312,4." },
  ],
}
const TEXT = 'Nord : trois mois [1]. Indice : 312,4 [2].'

/** A Mission of the history that waits, approved: what follows comes from `stream`. */
async function running(routes: Record<string, Handler | Handler[]> = {}) {
  const stream = controlledStream()
  const spy = mockFetch({
    'GET /api/knowledge-bases': json([KB_CONTRATS]),
    'GET /api/agents/mission/models': json({
      models: [], default_model_id: null, confidential_scope: false, not_permitted_for_confidential: [],
    }),
    [COSTS]: json([]),
    [GET]: json(WEB_PLAN),
    [APPROVE]: stream.handler,
    ...routes,
  })
  const initial = {
    id: 'conv',
    model: PENDING.offer!.model,
    automatic: false,
    waiting: { missionId: MISSION, request: 'Compare', onOver: vi.fn() },
  }
  render(<MissionConversation orgId="org-acme" initial={initial} />)
  await userEvent.click(await screen.findByRole('button', { name: 'Approuver et lancer' }))
  act(() => stream.push(METADATA + step(0, 'running')))
  await screen.findByRole('region', { name: 'Mission en cours' })
  const ask = (sending: object = {}) =>
    act(() => stream.push(ev('sending', { ...ASKED, ...sending })))
  return { spy, stream, ask }
}
const card = () => screen.findByRole('region', { name: /^Envoyer cette recherche/ })

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

it('le plan montre les mots envoyés et les adresses, sans base (AC-4)', async () => {
  mockFetch({
    'GET /api/knowledge-bases': json([]),
    'GET /api/agents/mission/models': json({
      models: [], default_model_id: null, confidential_scope: false, not_permitted_for_confidential: [],
    }),
    [COSTS]: json([]),
    [GET]: json(WEB_PLAN),
  })
  render(
    <MissionConversation
      orgId="org-acme"
      initial={{ id: 'conv', model: PENDING.offer!.model, automatic: false, waiting: { missionId: MISSION, request: 'Compare', onOver: vi.fn() } }}
    />,
  )
  const plan = within(await screen.findByRole('region', { name: 'Plan à approuver' }))
  expect(plan.getByText(WORDS, { selector: 'q' })).toBeVisible()
  expect(plan.getByRole('list', { name: 'Pages ouvertes' })).toHaveTextContent(PAGE)
  expect(plan.queryByText('Bases')).toBeNull()
})

it("l'accord : le texte exact, corrigé puis envoyé au clavier, une seule fois (AC-5, AC-13)", async () => {
  const { spy, ask } = await running({ [ANSWER]: noContent() })
  ask()
  const zone = within(await card())
  expect(zone.getByRole('heading')).toHaveFocus()
  const words = zone.getByLabelText('Mots envoyés')
  expect(words).toHaveValue('préavis Nord trois mois')

  await userEvent.tab()
  expect(words).toHaveFocus()
  await userEvent.clear(words)
  await userEvent.tab()
  await userEvent.keyboard('{Enter}')
  expect(zone.getByRole('alert')).toHaveTextContent('Écrivez les mots à chercher.')
  expect(callsTo(spy, ANSWER)).toHaveLength(0)

  await userEvent.type(words, 'durée de préavis{Enter}usuelle')
  await userEvent.tab()
  await userEvent.keyboard('{Enter}')
  const told = await screen.findByText('Accord donné.')
  expect(told).toHaveAttribute('role', 'status')
  expect(told).toHaveFocus()
  expect(callsTo(spy, ANSWER).map(({ body }) => body)).toEqual([
    { sending_id: ASKED.sending_id, agreed: true, words: 'durée de préavis usuelle', kept: null },
  ])
})

it('tel quel, refusé, ou sans réponse : ce qui est dit est ce qui est arrivé (AC-5)', async () => {
  const { spy, stream, ask } = await running({ [ANSWER]: noContent() })
  ask()
  await userEvent.click(within(await card()).getByRole('button', { name: 'Envoyer' }))
  await screen.findByText('Accord donné.')

  ask({ sending_id: 'second', kind: 'pages', texts: [PAGE] })
  const pages = await screen.findByRole('region', { name: /^Ouvrir ces pages/ })
  expect(within(pages).getByRole('list', { name: 'Adresses' })).toHaveTextContent(PAGE)
  expect(within(pages).queryByRole('textbox')).toBeNull()
  await userEvent.click(within(pages).getByRole('button', { name: 'Ne pas ouvrir' }))
  await screen.findByText("Rien n'est parti.")
  expect(callsTo(spy, ANSWER).map(({ body }) => body)).toEqual([
    { sending_id: ASKED.sending_id, agreed: true, words: null, kept: null },
    { sending_id: 'second', agreed: false, words: null, kept: null },
  ])

  ask({ sending_id: 'third' })
  await card()
  act(() => stream.push(ev('sending_over', { sending_id: 'third' })))
  expect(await screen.findByText("Sans réponse de votre part, rien n'est parti.")).toBeVisible()
  expect(screen.queryByRole('region', { name: /sur le web/ })).toBeNull()
})

it("une réponse perdue ne dit jamais que rien n'est parti", async () => {
  const lost = () => Promise.reject(new TypeError('network error'))
  const { ask } = await running({ [ANSWER]: [lost, apiError(409, 'sending_not_pending')] })
  ask()
  const send = within(await card()).getByRole('button', { name: 'Envoyer' })
  await userEvent.click(send)
  expect(await screen.findByRole('alert')).toBeVisible()
  await userEvent.click(send)
  expect(await screen.findByText("La mission n'attend plus votre réponse.")).toBeVisible()
  expect(screen.queryByText(/rien n'est parti/i)).toBeNull()
})

it('un envoi illisible ne se fait jamais approuver', async () => {
  const { ask, stream } = await running()
  ask({ texts: [] })
  ask({ texts: ['a', 3] })
  act(() => stream.push(step(0, 'done')))
  await waitFor(() => expect(screen.getAllByText(/1 tâche terminée/)).not.toHaveLength(0))
  expect(screen.queryByRole('region', { name: /sur le web/ })).toBeNull()
})

/** The sources of `TEXT`: a document, then a page (AC-1, AC-7, AC-13). */
async function expectWeb() {
  const sent = screen.getByText('Envoyé sur le web :').closest('details')!
  expect(sent).toHaveTextContent('2 recherches, 1 site')
  const lines = (name: string) =>
    within(within(sent).getByRole('list', { name, hidden: true }))
      .getAllByRole('listitem', { hidden: true })
      .map((item) => item.textContent)
  expect(lines('Recherches envoyées')).toEqual(USE.searches)
  expect(lines('Sites lus')).toEqual(USE.sites)
  expect(sent).toHaveTextContent("1 envoi n'a pas été fait.")

  await userEvent.click(screen.getByRole('button', { name: 'Sources (2)' }))
  const list = screen.getByRole('list', { name: 'Sources par document' })
  expect(within(list).getByText('Web : indices.example')).toBeVisible()
  expect(within(list).getByText(SOURCE.document_name)).toBeVisible()
  await userEvent.keyboard('{Escape}')

  const number = screen.getByRole('button', { name: 'Ouvrir la source 2' })
  number.focus()
  await userEvent.keyboard('{Enter}')
  const source = screen.getByRole('region', { name: 'Source 2' })
  expect(within(source).getByText('Source 2')).toHaveFocus()
  expect(source).toHaveTextContent(USE.sources[0].title)
  expect(source).toHaveTextContent(/Page lue le 29/)
  expect(source).toHaveTextContent("L'indice vaut 312,4.")
  // Its address opens nothing before it is confirmed.
  expect(source.querySelector('a, img, script')).toBeNull()
  await userEvent.click(within(source).getByRole('button', { name: PAGE }))
  expect(within(screen.getByRole('alertdialog')).getByRole('link')).toHaveAttribute('href', PAGE)
}

it('le résultat : pages et documents distincts, et tout ce qui est parti', async () => {
  const { spy, stream } = await running()
  act(() => {
    stream.push(ev('final', { ...FINAL, text: TEXT, web: USE }) + ev('done'))
    stream.end()
  })
  await screen.findByRole('region', { name: /^Résultat/ })
  const before = spy.mock.calls.length
  await expectWeb()
  // The page is kept with the result: nothing more is asked, to Forge nor to the site.
  expect(spy.mock.calls.length).toBe(before)
})

it("l'historique rend les mêmes sources et les mêmes envois", async () => {
  const exchange: HistoryExchange = {
    position: 0,
    question: 'Compare',
    page_site: null,
    mission: { ...WEB_PLAN, status: 'completed', offer: null, ending: 'complete' },
    answer: {
      status: 'shown', text: TEXT, outcome: 'answered', citations: [SOURCE], message_id: MESSAGE,
      blocks: [], limits: [], page_sources: [], calculations: [], web: USE, outside: null,
    },
  }
  render(
    <PastExchanges orgId="org-acme" conversationId="conv" exchanges={[exchange]} hasOlder={false}
      olderLoading={false} olderError={false} onOlder={vi.fn()} canDownload={false} />,
  )
  await expectWeb()
})
