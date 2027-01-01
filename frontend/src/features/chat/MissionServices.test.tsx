import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import {
  type HistoryExchange,
  type MissionSending,
  type MissionTool,
  type MissionView,
  type OutsideUse,
  setCsrfToken,
  toMissionEvent,
} from '../../lib/api'
import { OpenMyDriveProvider } from '../../lib/driveNavigation'
import { MESSAGE, SOURCE, THREAD, controlledStream, ev } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { HOSTILE_NAME, KB_CONTRATS } from '../../test/fixtures'
import { APPROVE, COSTS, FINAL, GET, METADATA, MISSION, PENDING, TASKS, step } from '../../test/mission'
import { ResultExportAllowed } from '../files/allowed'
import { MissionConversation } from './MissionConversation'
import { PastExchanges } from './PastExchanges'

/** The mail, the calendar and an external tool in a Mission (spec 044). */
const ANSWER = `POST /api/missions/${MISSION}/sending`
const TOOL: MissionTool = {
  server: `Chantiers ${HOSTILE_NAME}`,
  host: 'mcp.chantiers.example',
  name: 'list_sites',
  kind: 'read',
  calls: [
    [{ name: 'ville', value: 'Lyon' }],
    [{ name: 'ville', value: 'Nantes' }, { name: 'annee', value: '2026' }],
  ],
}
const none = { knowledge_bases: [], max_documents: null, recent_days: null, after: [] }
const PLAN: MissionView = {
  ...PENDING,
  tasks: [
    { ...TASKS[0], ...none, name: 'Relire les échanges', capability: 'mail', words: 'devis Nord', recent_days: 30, max_documents: 20 },
    { ...TASKS[0], ...none, name: 'Voir les visites', capability: 'calendar', words: '', period: 'next_7', max_documents: 1 },
    { ...TASKS[0], ...none, name: 'Lister les chantiers', capability: 'tool', tool: TOOL, max_documents: 2 },
    { ...TASKS[3], after: [0, 1, 2] },
  ],
  deposit: 'spreadsheet',
  closed: ['mail_not_authorized'],
}
const ASKED: MissionSending = {
  sending_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', kind: 'mail', texts: [], events: [], tool: null, seconds: 600,
  emails: [
    { email_id: 'e1', sender: 'eve@acme.test', subject: `Devis ${HOSTILE_NAME}`, date: '2026-12-20T09:00:00Z' },
    { email_id: 'e2', sender: 'bob@acme.test', subject: '', date: '2026-12-21T09:00:00Z' },
  ],
}
const event = (id: string, title: string, isPrivate: boolean) => ({
  event_id: id, title, private: isPrivate,
  start_date: '2027-01-04', start_time: '10:00', end_date: '2027-01-04', end_time: '11:00',
})
const EMAIL = ASKED.emails[0]
const USE: OutsideUse = {
  items: [
    { n: 2, source: 'mail', item_id: 'm1', email: EMAIL, event: null },
    { n: 5, source: 'mail', item_id: 'm1', email: EMAIL, event: null },
    { n: 3, source: 'calendar', item_id: 'v1', email: null, event: event('v1', 'Visite Nord', false) },
  ],
  tools: [
    { n: 4, server: TOOL.server, tool: TOOL.name, called_at: '2026-12-29T11:58:00Z', extract: 'Chantier Nord : ouvert.', cut: true },
  ],
  not_sent: 1,
}
const TEXT = '# Chantiers [1]\n\n| Ville | État |\n| --- | --- |\n| Lyon | ouvert [4] |\n\nDevis reçu [2][5], visite lundi [3].'
const source = (n: number) => `GET /api/missions/${MISSION}/sources/${n}`
const READ = {
  status: 'available', event: null,
  email: { sender: EMAIL.sender, subject: EMAIL.subject, date: EMAIL.date, text: 'Le devis est de 4 000 euros.' },
}
const EXPORTS = `/api/conversations/${THREAD}/messages/${MESSAGE}/exports`

async function planned(routes: Record<string, Handler | Handler[]> = {}, openMyDrive = vi.fn()) {
  const stream = controlledStream()
  const spy = mockFetch({
    'GET /api/knowledge-bases': json([KB_CONTRATS]),
    'GET /api/agents/mission/models': json({
      models: [], default_model_id: null, confidential_scope: false, not_permitted_for_confidential: [],
    }),
    [COSTS]: json([]),
    [GET]: json(PLAN),
    [APPROVE]: stream.handler,
    ...routes,
  })
  const initial = {
    id: THREAD,
    model: PENDING.offer!.model,
    automatic: false,
    waiting: { missionId: MISSION, request: 'Compare', onOver: vi.fn() },
  }
  render(
    <OpenMyDriveProvider value={openMyDrive}>
      <ResultExportAllowed value>
        <MissionConversation orgId="org-acme" initial={initial} />
      </ResultExportAllowed>
    </OpenMyDriveProvider>,
  )
  const approve = await screen.findByRole('button', { name: 'Approuver et lancer' })
  return { spy, stream, approve }
}
async function running(routes?: Record<string, Handler | Handler[]>) {
  const { spy, stream, approve } = await planned(routes)
  await userEvent.click(approve)
  act(() => stream.push(METADATA + step(0, 'running')))
  await screen.findByRole('region', { name: 'Mission en cours' })
  const ask = (sending: object = {}) =>
    act(() => stream.push(ev('sending', { ...ASKED, ...sending })))
  return { spy, stream, ask }
}
const bodies = (spy: Parameters<typeof callsTo>[0], route: string) =>
  callsTo(spy, route).map(({ body }) => body)

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

it('le plan dit les mots, la période, le nombre, le serveur, son hôte et tous les paramètres', async () => {
  const openMyDrive = vi.fn()
  await planned({}, openMyDrive)
  const plan = within(screen.getByRole('region', { name: 'Plan à approuver' }))
  const [mail, calendar, tool] = within(plan.getByRole('list', { name: 'Tâches du plan' })).getAllByRole('listitem')
    .filter((item) => item.parentElement?.getAttribute('aria-label') === 'Tâches du plan')
  expect(mail).toHaveTextContent('Lire mes courriels · 20 courriels au plus · 30 derniers jours')
  expect(within(mail).getByText('devis Nord', { selector: 'q' })).toBeVisible()
  expect(calendar).toHaveTextContent('1 événement au plus · Les 7 prochains jours')
  expect(calendar).toHaveTextContent('Aucun filtre de mots')
  expect(tool).toHaveTextContent(`${TOOL.server} — list_sites`)
  expect(tool).toHaveTextContent('mcp.chantiers.example · Lecture')
  for (const said of ['Lyon', 'Nantes', 'annee', '2026']) expect(tool).toHaveTextContent(said)
  expect(tool.querySelector('a, img, script')).toBeNull()

  expect(plan.getByText('Google Sheets : à confirmer avec le résultat')).toBeVisible()
  expect(plan.getByRole('list', { name: 'Services non utilisés' })).toHaveTextContent(
    "La lecture de vos courriels n'est pas autorisée.",
  )
  await userEvent.click(plan.getByRole('button', { name: 'Ouvrir Mon Drive' }))
  expect(openMyDrive).toHaveBeenCalledOnce()
})

it("un appel encore à écrire le dit ; un outil illisible n'a pas de plan à approuver", async () => {
  const [first, second, tool, last] = PLAN.tasks
  const view = (one: MissionTool | null) => ({
    ...PLAN,
    tasks: [first, second, { ...tool, tool: one }, last],
  })
  await planned({ [GET]: json(view({ ...TOOL, calls: [] })) })
  expect(screen.getByText('Paramètres écrits pendant la mission')).toBeVisible()
  const read = (one: unknown) => toMissionEvent('mission', JSON.stringify(view(one as MissionTool)))
  expect(read(TOOL)).not.toBeNull()
  expect(read(null)).toBeNull()
  expect(read({ ...TOOL, host: undefined })).toBeNull()
  expect(read({ ...TOOL, calls: [[{ name: 'ville' }]] })).toBeNull()
})

it("les courriels : gardés au clavier, un seul envoi, et l'issue annoncée (AC-2, AC-10)", async () => {
  const { spy, ask } = await running({ [ANSWER]: noContent() })
  ask()
  const card = within(await screen.findByRole('region', { name: 'Courriels à approuver' }))
  expect(card.getByRole('heading')).toHaveFocus()
  const [devis, other] = card.getAllByRole('checkbox')
  expect(devis).toBeChecked()
  expect(card.getByText(EMAIL.subject)).toBeVisible()
  expect(card.getByText('(sans objet)')).toBeVisible()
  expect(card.getByText("Sans réponse sous 10 min, rien n'est lu.")).toBeVisible()

  await userEvent.tab()
  expect(devis).toHaveFocus()
  await userEvent.keyboard(' ')
  await userEvent.tab()
  expect(other).toHaveFocus()
  await userEvent.keyboard(' ')
  expect(card.getByRole('status')).toHaveTextContent('0 sur 2 courriels gardés.')
  await userEvent.tab()
  await userEvent.keyboard('{Enter}')
  expect(card.getByRole('alert')).toHaveTextContent('Gardez au moins un courriel, ou refusez.')
  expect(callsTo(spy, ANSWER)).toHaveLength(0)

  await userEvent.click(other)
  await userEvent.tab()
  await userEvent.keyboard('{Enter}')
  expect(await screen.findByText('Accord donné.')).toHaveFocus()
  expect(bodies(spy, ANSWER)).toEqual([
    { sending_id: ASKED.sending_id, agreed: true, words: null, kept: [1] },
  ])
})

it("l'agenda : un événement privé n'est gardé que s'il est coché ; un refus ne lit rien", async () => {
  const { spy, ask } = await running({ [ANSWER]: noContent() })
  const events = [event('v1', 'Visite Nord', false), event('v2', 'Médecin', true)]
  ask({ kind: 'calendar', emails: [], events })
  const card = within(await screen.findByRole('region', { name: 'Événements à approuver' }))
  const [visit, doctor] = card.getAllByRole('checkbox')
  expect(visit).toBeChecked()
  expect(doctor).not.toBeChecked()
  expect(card.getByText('Privé')).toBeVisible()
  await userEvent.click(card.getByRole('button', { name: 'Approuver' }))
  await screen.findByText('Accord donné.')

  ask({ sending_id: 'second', kind: 'calendar', emails: [], events })
  await userEvent.click(
    within(await screen.findByRole('region', { name: 'Événements à approuver' })).getByRole('button', { name: 'Refuser' }),
  )
  expect(await screen.findByText("Rien n'a été lu.")).toBeVisible()
  expect(bodies(spy, ANSWER)).toEqual([
    { sending_id: ASKED.sending_id, agreed: true, words: null, kept: [0] },
    { sending_id: 'second', agreed: false, words: null, kept: null },
  ])
})

it("les appels : chaque paramètre montré, un seul accord pour tous, l'action signalée (AC-3, AC-4)", async () => {
  const { spy, ask } = await running({ [ANSWER]: noContent() })
  ask({ kind: 'calls', emails: [], tool: { ...TOOL, kind: 'action' } })
  const card = within(await screen.findByRole('region', { name: /^Appeler cet outil externe/ }))
  expect(card.getByText('mcp.chantiers.example · Peut agir')).toBeVisible()
  expect(card.getByText('Cet outil peut agir hors de Forge.')).toBeVisible()
  expect(card.getByRole('checkbox', { name: 'Appel 2' })).toHaveAccessibleDescription(/Nantes.*2026/)
  for (const { value } of TOOL.calls.flat()) expect(card.getByText(value)).toBeVisible()
  await userEvent.click(card.getByRole('button', { name: 'Envoyer' }))
  await screen.findByText('Accord donné.')
  expect(bodies(spy, ANSWER)).toEqual([
    { sending_id: ASKED.sending_id, agreed: true, words: null, kept: null },
  ])
})

it('une liste ou un appel illisible ne se fait jamais approuver', async () => {
  const { ask } = await running()
  ask({ emails: [] })
  ask({ emails: [EMAIL, { ...EMAIL, subject: 3 }] })
  ask({ kind: 'calendar', emails: [], events: [{ ...event('v1', 'Visite', false), private: undefined }] })
  ask({ kind: 'calls', emails: [], tool: { ...TOOL, calls: [[{ name: 'ville' }]] } })
  ask({ kind: 'calls', emails: [], tool: null })
  expect(screen.queryByRole('region', { name: /à approuver$|^Appeler/ })).toBeNull()
})

/** The sources of `TEXT` that are no document (FR-12). */
async function expectSources(known: boolean) {
  expect(screen.getByText("1 appel à l'outil externe n'a pas été fait.")).toBeVisible()
  await userEvent.click(screen.getByRole('button', { name: 'Sources (5)' }))
  const list = within(screen.getByRole('list', { name: 'Sources par document' }))
  expect(list.getByText(known ? EMAIL.subject : 'Un courriel')).toBeVisible()
  expect(list.getByText(known ? 'Visite Nord' : 'Un événement')).toBeVisible()
  expect(list.getByText('Outil externe : list_sites')).toBeVisible()
  // Two passages of one email are under it, once.
  expect(list.getAllByText(/devis|courriel/i)).toHaveLength(1)
  await userEvent.keyboard('{Escape}')

  await userEvent.click(screen.getByRole('button', { name: 'Ouvrir la source 4' }))
  const answered = screen.getByRole('region', { name: 'Source 4' })
  expect(answered).toHaveTextContent(TOOL.server)
  expect(answered).toHaveTextContent('Outil externe : list_sites')
  expect(answered).toHaveTextContent(/Appelé le 29/)
  expect(answered).toHaveTextContent('Chantier Nord : ouvert.')
  expect(answered).toHaveTextContent('Réponse coupée')

  await userEvent.click(screen.getByRole('button', { name: 'Ouvrir la source 2' }))
  expect(await screen.findByText('Le devis est de 4 000 euros.')).toBeVisible()
  const email = screen.getByRole('region', { name: 'Source 2' })
  expect(email).toHaveTextContent(EMAIL.subject)
  expect(email.querySelector('a, img, script')).toBeNull()

  await userEvent.click(screen.getByRole('button', { name: 'Ouvrir la source 3' }))
  expect(await screen.findByText("Cet événement n'est plus disponible.")).toBeVisible()
}
const SOURCES = {
  [source(2)]: json(READ),
  [source(3)]: json({ status: 'unavailable', email: null, event: null }),
}
const RESULT = { ...FINAL, text: TEXT, citations: [SOURCE], outside: USE }

it("le résultat : l'outil cité comme tel, le courriel relu chez Google à l'ouverture (AC-7)", async () => {
  const { stream } = await running(SOURCES)
  act(() => {
    stream.push(ev('final', RESULT) + ev('done'))
    stream.end()
  })
  await screen.findByRole('region', { name: /^Résultat/ })
  await expectSources(true)
})

it('le dépôt : le tableur voulu en premier, confirmé, sans renvoyer le texte (AC-5)', async () => {
  const { spy, stream } = await running({
    [`GET ${EXPORTS}/check`]: json({ allowed: true, reason: null, authorized: true }),
    [`POST ${EXPORTS}`]: json({ url: `https://docs.google.com/spreadsheets/d/${'x'.repeat(20)}/edit`, kind: 'spreadsheet' }, 201),
  })
  act(() => {
    stream.push(ev('final', RESULT) + ev('done'))
    stream.end()
  })
  await screen.findByRole('region', { name: /^Résultat/ })
  const buttons = screen.getAllByRole('button', { name: /^Envoyer vers/ })
  expect(buttons.map((one) => one.textContent)).toEqual(['Envoyer vers Google Sheets', 'Envoyer vers Google Docs'])
  expect(callsTo(spy, `GET ${EXPORTS}/check`)).toHaveLength(0)
  await userEvent.click(buttons[0])
  const dialog = within(await screen.findByRole('dialog', { name: 'Envoyer vers Google Sheets' }))
  expect(await dialog.findByLabelText('Titre du fichier')).toHaveValue('Chantiers')
  expect(callsTo(spy, `POST ${EXPORTS}`)).toHaveLength(0)
  await userEvent.click(dialog.getByRole('button', { name: 'Envoyer' }))
  expect(await dialog.findByRole('link', { name: 'Ouvrir dans Google Sheets' })).toHaveFocus()
  expect(bodies(spy, `POST ${EXPORTS}`)).toEqual([
    { kind: 'spreadsheet', title: 'Chantiers', with_sources: false, confirmation_id: expect.any(String) },
  ])
})

it('un résultat confidentiel ou retiré ne se dépose pas, et le dit (AC-5)', async () => {
  const { stream } = await running({
    [`GET ${EXPORTS}/check`]: [
      json({ allowed: false, reason: 'result_confidential', authorized: true }),
    ],
  })
  act(() => {
    stream.push(ev('final', RESULT) + ev('done'))
    stream.end()
  })
  const docs = await screen.findByRole('button', { name: 'Envoyer vers Google Docs' })
  await userEvent.click(docs)
  expect(await screen.findByText(/il ne peut pas sortir de Forge/)).toBeVisible()
  expect(docs).toHaveAttribute('aria-disabled', 'true')
  expect(docs).toHaveFocus()
  expect(screen.queryByRole('dialog')).toBeNull()
})

/** The same result, opened again (FR-14): no subject and no title is kept. */
function past(allowed: boolean) {
  const exchange: HistoryExchange = {
    position: 0,
    question: 'Compare',
    page_site: null,
    mission: { ...PLAN, status: 'completed', offer: null, ending: 'complete' },
    answer: {
      status: 'shown', text: TEXT, outcome: 'answered', citations: [SOURCE], message_id: MESSAGE,
      blocks: [], limits: [], page_sources: [], calculations: [], web: null,
      outside: { ...USE, items: USE.items.map((item) => ({ ...item, email: null, event: null })) },
    },
  }
  render(
    <ResultExportAllowed value={allowed}>
      <PastExchanges orgId="org-acme" conversationId={THREAD} exchanges={[exchange]} hasOlder={false}
        olderLoading={false} olderError={false} onOlder={vi.fn()} canDownload={false} />
    </ResultExportAllowed>,
  )
}

it("l'historique : les mêmes sources sans leur objet, et le dépôt", async () => {
  mockFetch({
    ...SOURCES,
    [`GET ${EXPORTS}/check`]: json({ allowed: true, reason: null, authorized: true }),
    [`POST ${EXPORTS}`]: apiError(404, 'conversation_not_found'),
  })
  past(true)
  await expectSources(false)
  const buttons = screen.getAllByRole('button', { name: /^Envoyer vers/ })
  expect(buttons).toHaveLength(2)
  await userEvent.click(buttons[0])
  await userEvent.click(await screen.findByRole('button', { name: 'Envoyer' }))
  expect(await screen.findByText(/^Ce résultat ne peut plus être envoyé/)).toHaveFocus()
})

it("sans le droit d'envoyer vers Google, aucun dépôt n'est proposé", () => {
  mockFetch({})
  past(false)
  expect(screen.queryByRole('button', { name: /^Envoyer vers/ })).toBeNull()
})
