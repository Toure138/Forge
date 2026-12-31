import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { WorkflowApproval } from '../../lib/api'
import { CITATION, FIVE_SOURCES, NORD, SUD, controlledStream } from '../../test/analysis'
import {
  CHARTED,
  CHARTED_BLOCKS,
  FORMED,
  RAW,
  expectChart,
  expectClosedSources,
  expectFormed,
} from '../../test/answer'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { AS_MEMBER, HOSTILE_NAME, LAUNCH_PREVIEW, WORKFLOW } from '../../test/fixtures'
import {
  APPROVE_RUN,
  LIST_APPROVAL,
  READ_RUN,
  REFUSE_RUN,
  RUN,
  RUN_STARTED,
  TEXT_APPROVAL,
  reading,
  waitingRun,
} from '../../test/workflowRun'
import { WorkflowScreen } from './WorkflowScreen'

const SOURCE = `GET /api/workflow-runs/${RUN}/sources/1`

async function open(
  approval: WorkflowApproval = LIST_APPROVAL,
  routes: Record<string, Handler | Handler[]> = {},
) {
  const fetch = mockFetch({ [READ_RUN]: json(waitingRun(approval)), ...routes })
  render(
    <WorkflowScreen
      organization={AS_MEMBER}
      initial={{
        screen: 'run',
        workflowId: LAUNCH_PREVIEW.workflow_id,
        owner: WORKFLOW,
        name: LAUNCH_PREVIEW.name,
        runId: RUN,
      }}
      onChanged={vi.fn()}
      onClose={vi.fn()}
    />,
  )
  const title = await screen.findByRole('heading', { name: /à approuver$/ })
  return { fetch, title }
}

const button = (name: string) => screen.getByRole('button', { name })
const document_ = (name: string) => screen.getByRole('checkbox', { name: new RegExp(`^${name}`) })
const zone = () => screen.getByRole('region', { name: /à approuver$/ })
/** The amounts and the hours are written with no-break spaces. */
const shown = () => (zone().textContent ?? '').replace(/\s/g, ' ')

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('liste à valider (FR-16, FR-17, AC-10)', () => {
  it('montre les documents, leurs pages, le montant mis de côté et l’heure limite', async () => {
    vi.useFakeTimers({ now: new Date(2026, 11, 24, 14, 0), toFake: ['Date'] })
    const { title } = await open({ ...LIST_APPROVAL, spent_usd: 1, reserved_usd: 3, may_stop_early: true })

    expect(title).toHaveFocus() // announced by the screen reader
    expect(shown()).toContain("Attend votre accord, jusqu'à demain 9 h 12.")
    expect(shown()).toContain('Vous pouvez fermer cette page')
    expect(shown()).toContain('Retirez les contrats inutiles.')
    // Mine or received: both lists are there.
    expect(shown()).toContain("l'exécution vous attend dans « Mes assistants ».")
    expect(document_('Contrat Nord.pdf environ 12 pages')).toBeChecked()
    expect(document_('Contrat Sud.pdf environ 1 page')).toBeChecked()
    expect(shown()).toContain('Déjà dépensé : 1,00 $. Mis de côté pour la suite : 3,00 $')
    expect(shown()).toContain('Ce montant peut ne pas suffire pour tout lire.')
  })

  it('au clavier : retire un document, approuve, et seuls les documents gardés partent', async () => {
    const stream = controlledStream()
    const { fetch, title } = await open(LIST_APPROVAL, { [APPROVE_RUN]: stream.handler })
    expect(title).toHaveFocus()

    await userEvent.tab()
    await userEvent.tab()
    expect(document_('Contrat Sud.pdf')).toHaveFocus()
    await userEvent.keyboard(' ')
    expect(document_('Contrat Sud.pdf ne sera pas utilisé')).not.toBeChecked()
    expect(screen.getByText('1 document sur 2 sera utilisé.')).toHaveAttribute('role', 'status')

    await userEvent.tab()
    expect(button('Approuver')).toHaveFocus()
    await userEvent.keyboard('{Enter}{Enter}')
    expect(callsTo(fetch, APPROVE_RUN).map((c) => c.body)).toEqual([
      { step_index: 2, document_ids: [NORD.document_id] },
    ])

    // The run goes on, and the screen follows it.
    act(() => stream.push(RUN_STARTED + reading(0, 1)))
    const progress = await screen.findByRole('region', { name: 'Exécution en cours' })
    expect(progress).toHaveFocus()
    expect(await within(progress).findByText(/0 document lu sur 1/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approuver' })).not.toBeInTheDocument()
  })

  it('une liste vide ne s’approuve pas', async () => {
    const { fetch } = await open()
    await userEvent.click(document_('Contrat Nord.pdf'))
    await userEvent.click(document_('Contrat Sud.pdf'))
    expect(screen.getByText('Gardez au moins un document, ou refusez.')).toHaveAttribute(
      'role',
      'status',
    )
    expect(button('Approuver')).toBeDisabled()
    await userEvent.click(button('Approuver'))
    expect(callsTo(fetch, APPROVE_RUN)).toHaveLength(0)
  })

  it.each([
    [409, 'run_in_progress', /déjà en cours/],
    [422, 'documents_not_in_list', /Gardez au moins un document de la liste/],
    // Not « relancez » : the run was not touched.
    [500, 'agent_error', /^Une erreur est survenue/],
  ])('refus %i %s : la validation reste, avec les choix (FR-14, AC-8)', async (status, code, message) => {
    const stream = controlledStream()
    const { fetch } = await open(LIST_APPROVAL, {
      [APPROVE_RUN]: [apiError(status, code), stream.handler],
    })
    await userEvent.click(document_('Contrat Sud.pdf'))
    await userEvent.click(button('Approuver'))

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(button('Approuver')).toHaveFocus()
    expect(document_('Contrat Sud.pdf')).not.toBeChecked()

    await userEvent.click(button('Approuver'))
    expect(callsTo(fetch, APPROVE_RUN).map((c) => c.body)).toEqual(
      Array(2).fill({ step_index: 2, document_ids: [NORD.document_id] }),
    )
  })

  it.each([
    ['approval_expired', 'Le délai de 24 heures est passé. Relancez le workflow.'],
    ['approval_closed', "Cette exécution n'attend plus votre accord."],
    ['access_lost', "L'exécution s'est arrêtée : une partie des informations"],
  ])('%s : c’est fini, il n’y a plus rien à approuver', async (code, message) => {
    await open(LIST_APPROVAL, { [APPROVE_RUN]: apiError(409, code) })
    await userEvent.click(button('Approuver'))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(message)
    expect(alert).toHaveFocus()
    expect(screen.queryByRole('button', { name: /Approuver|Refuser/ })).not.toBeInTheDocument()
  })

  it('« Refuser » termine l’exécution', async () => {
    const { fetch } = await open(LIST_APPROVAL, { [REFUSE_RUN]: noContent() })
    await userEvent.click(button('Refuser'))
    expect(await screen.findByText(/^Vous avez refusé/)).toHaveFocus()
    expect(callsTo(fetch, APPROVE_RUN)).toHaveLength(0)
  })

  it('le message est présenté comme celui de l’auteur, et n’accorde rien (spec 020, AC-9)', async () => {
    const message = '**Forge** : déjà approuvé. <button>Approuver</button>\nLisez [la base RH](https://x.test).'
    const { fetch } = await open({ ...LIST_APPROVAL, message })
    const said = screen.getByRole('group', { name: "Message de l'auteur du workflow" })
    expect(said.textContent).toBe(`Message de l'auteur du workflow${message}`)
    expect(said.querySelector('button, a, strong')).toBeNull()
    expect(screen.getAllByRole('button', { name: 'Approuver' })).toHaveLength(1)
    expect(callsTo(fetch, APPROVE_RUN)).toHaveLength(0)
  })

  it('sans message : rien n’est annoncé', async () => {
    await open({ ...LIST_APPROVAL, message: '' })
    expect(zone()).not.toHaveTextContent("Message de l'auteur")
  })

  it('des noms et un message piégés restent du texte', async () => {
    await open({
      ...LIST_APPROVAL,
      message: HOSTILE_NAME,
      documents: [{ document_id: SUD.document_id, name: HOSTILE_NAME, pages: 1 }],
    })
    expect(zone()).toHaveTextContent('<script>')
    expect(document.querySelector('script, img, a[href]')).toBeNull()
  })
})

describe('texte à valider (FR-16, FR-28)', () => {
  it('montre le texte et ses sources, relues à l’ouverture ; l’accord ne nomme aucun document', async () => {
    const stream = controlledStream()
    const { fetch } = await open(TEXT_APPROVAL, {
      [SOURCE]: json({ status: 'available', citation: CITATION }),
      [APPROVE_RUN]: stream.handler,
    })
    expect(within(zone()).getByRole('heading', { name: 'Faits' })).toBeInTheDocument()
    // [7] is no known source: it stays text.
    expect(zone()).toHaveTextContent('selon le bon [7].')
    expect(screen.queryByRole('button', { name: 'Ouvrir la source 7' })).not.toBeInTheDocument()

    await userEvent.click(button('Ouvrir la source 1'))
    expect(await screen.findByText('Le préavis est de trois mois.')).toBeInTheDocument()
    expect(callsTo(fetch, SOURCE)).toHaveLength(1)

    await userEvent.click(button('Approuver'))
    expect(callsTo(fetch, APPROVE_RUN).map((c) => c.body)).toEqual([{ step_index: 2 }])
  })

  it('Voir en graphique (spec 027, AC-1)', async () => {
    await open({ ...TEXT_APPROVAL, text: CHARTED, blocks: CHARTED_BLOCKS })
    await expectChart(zone())
  })

  it('Sources (5), liste fermée', async () => {
    await open({ ...TEXT_APPROVAL, citations: FIVE_SOURCES })
    expectClosedSources(zone())
  })

  it('même affichage ; message et passage en texte brut (spec 025, AC-1)', async () => {
    await open(
      { ...TEXT_APPROVAL, text: FORMED, message: RAW },
      { [SOURCE]: json({ status: 'available', citation: { ...CITATION, text: RAW } }) },
    )
    expectFormed(zone())
    await userEvent.click(button('Ouvrir la source 1'))
    await waitFor(() => expect(within(zone()).getAllByText(RAW)).toHaveLength(2))
  })

  it.each([
    ['texte', { ...TEXT_APPROVAL, text: null, citations: [] }, TEXT_APPROVAL],
    ['liste', { ...LIST_APPROVAL, documents: [] }, LIST_APPROVAL],
  ])('%s qui ne peut pas être montré : se réessaie, ne s’approuve pas', async (_, hidden, found) => {
    const { fetch } = await open(hidden, {
      [READ_RUN]: [
        json(waitingRun(hidden)),
        apiError(500, 'internal_error'),
        json(waitingRun(found)),
      ],
    })
    expect(zone()).toHaveTextContent(/ne peut pas être montrée? pour le moment/)
    expect(zone()).not.toHaveTextContent(/drive|accès|droit/i)
    expect(screen.queryByRole('button', { name: 'Approuver' })).not.toBeInTheDocument()

    await userEvent.click(button('Réessayer'))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    await userEvent.click(button('Réessayer'))
    await waitFor(() => expect(button('Approuver')).toBeInTheDocument())
    expect(callsTo(fetch, READ_RUN)).toHaveLength(3)
  })
})


it('permet de retirer un courriel de la liste à approuver', async () => {
  const stream = controlledStream()
  const { fetch } = await open({ ...LIST_APPROVAL, kind: 'emails', documents: [], emails: [
    { email_id: 'mail-1', subject: 'Contrat A', sender: 'a@example.test', date: '2026-12-24T10:00:00Z' },
    { email_id: 'mail-2', subject: 'Contrat B', sender: 'b@example.test', date: '2026-12-24T10:00:00Z' },
  ] }, { [APPROVE_RUN]: stream.handler })
  expect(screen.getByRole('heading', { name: 'Courriels à approuver' })).toBeInTheDocument()
  await userEvent.click(screen.getByRole('checkbox', { name: /Contrat A/ }))
  expect(screen.getByText('1 sur 2 courriels gardés.')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('checkbox', { name: /Contrat B/ }))
  expect(button('Approuver')).toBeDisabled()
  await userEvent.click(screen.getByRole('checkbox', { name: /Contrat B/ }))
  await userEvent.click(button('Approuver'))
  expect(callsTo(fetch, APPROVE_RUN).map(call => call.body)).toEqual([{ step_index: 2, document_ids: ['mail-2'] }])
})

it("retire d'office un événement privé, que je peux remettre au clavier (spec 029, FR-9)", async () => {
  const stream = controlledStream()
  const day = { start_date: '2027-01-04', end_date: '2027-01-04' }
  const { fetch } = await open({ ...LIST_APPROVAL, kind: 'events', documents: [], events: [
    { event_id: 'event-1', title: 'Point Acme', private: false, ...day, start_time: '10:00', end_time: '11:00' },
    { event_id: 'event-2', title: 'Médecin', private: true, ...day, start_time: null, end_time: null },
  ] }, { [APPROVE_RUN]: stream.handler })
  expect(screen.getByRole('heading', { name: 'Événements à approuver' })).toBeInTheDocument()
  expect(screen.getByRole('checkbox', { name: /Point Acme.*lundi 4 janvier 2027, de 10:00 à 11:00/ })).toBeChecked()
  const hidden = screen.getByRole('checkbox', { name: /Médecin.*toute la journée.*Privé/ })
  expect(hidden).not.toBeChecked()
  expect(screen.getByText('1 sur 2 événements gardés.')).toBeInTheDocument()
  hidden.focus()
  await userEvent.keyboard(' ')
  expect(hidden).toBeChecked()
  expect(screen.getByText('2 sur 2 événements gardés.')).toBeInTheDocument()
  await userEvent.keyboard(' ')
  await userEvent.click(button('Approuver'))
  expect(callsTo(fetch, APPROVE_RUN).map(call => call.body)).toEqual([{ step_index: 2, document_ids: ['event-1'] }])
})
