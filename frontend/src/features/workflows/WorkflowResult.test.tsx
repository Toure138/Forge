import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ActiveOrganization, WorkflowFinal } from '../../lib/api'
import { CITATION, FIVE_SOURCES } from '../../test/analysis'
import {
  CHARTED,
  CHARTED_BLOCKS,
  FORMED,
  RAW,
  expectChart,
  expectClosedSources,
  expectFormed,
} from '../../test/answer'
import { type Handler, callsTo, json, mockFetch, sse } from '../../test/fetch'
import { AS_MEMBER, HOSTILE_NAME, LAUNCH_PREVIEW, WORKFLOW } from '../../test/fixtures'
import {
  APPROVE_RUN,
  READ_RUN,
  RUN,
  RUN_RESULT,
  RUN_STARTED,
  finalEvent,
  waitingRun,
} from '../../test/workflowRun'
import { WorkflowScreen } from './WorkflowScreen'

const SOURCE = `GET /api/workflow-runs/${RUN}/sources/1`

/** The run of the list approved, up to its result. */
async function finished(
  changes: Partial<WorkflowFinal> = {},
  routes: Record<string, Handler> = {},
  organization: ActiveOrganization = AS_MEMBER,
) {
  const fetch = mockFetch({
    [READ_RUN]: json(waitingRun()),
    [APPROVE_RUN]: sse(RUN_STARTED + finalEvent({ ...RUN_RESULT, ...changes })),
    ...routes,
  })
  const { workflow_id: workflowId, name } = LAUNCH_PREVIEW
  render(
    <WorkflowScreen
      organization={organization}
      initial={{ screen: 'run', workflowId, owner: WORKFLOW, name, runId: RUN }}
      onChanged={vi.fn()}
      onClose={vi.fn()}
    />,
  )
  await userEvent.click(await screen.findByRole('button', { name: 'Approuver' }))
  const region = await screen.findByRole('region', { name: /Résultat|Aucun document|Aucun courriel|Aucun événement/ })
  return { fetch, region, title: within(region).getByRole('heading', { level: 2 }) }
}
/** Whether `text` is said before the table of the result. */
const isBeforeText = (region: HTMLElement, text: string | RegExp) =>
  within(region)
    .getByText(text)
    .compareDocumentPosition(within(region).getByRole('table')) ===
  Node.DOCUMENT_POSITION_FOLLOWING

afterEach(() => vi.restoreAllMocks())

describe('résultat (FR-20, AC-14)', () => {
  it('montre le texte, les documents lus, le coût réel, et qu’il ne sera pas gardé (H9)', async () => {
    const { region, title } = await finished()
    expect(title).toHaveTextContent(/^Résultat$/)
    expect(title).toHaveFocus()
    expect(within(region).getByRole('heading', { name: 'Préavis' })).toBeInTheDocument()
    expect(within(region).getByRole('cell', { name: /Trois mois/ })).toBeInTheDocument()
    expect(within(region).getByText('2 lus en entier')).toBeInTheDocument()
    expect((region.textContent ?? '').replace(/\s/g, ' ')).toContain(
      "Coût réel de l'exécution : 1,24 $.",
    )
    expect(isBeforeText(region, /il ne\s+pourra pas être rouvert/)).toBe(true)
    // Nothing holds the person back any more.
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true)
  })

  it('une source s’ouvre avec les droits du moment ; [7] n’en est pas une', async () => {
    const { fetch } = await finished({}, { [SOURCE]: json({ status: 'access_removed', citation: null }) })
    await userEvent.click(screen.getByRole('button', { name: 'Ouvrir la source 1' }))
    expect(await screen.findByText(/^Accès retiré/)).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(CITATION.text)
    expect(callsTo(fetch, SOURCE)).toHaveLength(1)
    expect(screen.queryByRole('button', { name: 'Ouvrir la source 7' })).not.toBeInTheDocument()
  })

  it('Voir en graphique (spec 027, AC-1)', async () => {
    const { region } = await finished({ text: CHARTED, blocks: CHARTED_BLOCKS })
    await expectChart(region)
  })

  it('Sources (5), liste fermée', async () => {
    const { region } = await finished({ citations: FIVE_SOURCES })
    expectClosedSources(region)
  })

  it('se copie avec ou sans ses numéros, sans autre différence (FR-21)', async () => {
    const user = userEvent.setup() // gives the page a clipboard
    const { region } = await finished()
    const write = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    await user.click(within(region).getByRole('button', { name: 'Copier avec les numéros' }))
    await user.click(within(region).getByRole('button', { name: 'Copier sans les numéros' }))

    expect(write.mock.calls).toEqual([[RUN_RESULT.text], [RUN_RESULT.text.replace(' [1]', '')]])
    await waitFor(() => expect(within(region).getAllByText('Texte copié.')).toHaveLength(2))
  })

  it('même affichage ; passage et nom en texte brut (spec 025, AC-1)', async () => {
    const [document_] = RUN_RESULT.readings
    const { region } = await finished(
      { text: FORMED, readings: [{ ...document_, name: RAW }] },
      { [SOURCE]: json({ status: 'available', citation: { ...CITATION, text: RAW } }) },
    )
    expectFormed(region)
    await userEvent.click(within(region).getByRole('button', { name: 'Ouvrir la source 1' }))
    // The name of the document read, then the passage.
    await waitFor(() => expect(within(region).getAllByText(RAW)).toHaveLength(2))
  })

  it('HTML et image restent du texte', async () => {
    const [document_] = RUN_RESULT.readings
    const { region } = await finished({
      text: `# Titre\n\n${HOSTILE_NAME}`,
      readings: [{ ...document_, name: HOSTILE_NAME }],
    })
    expect(region).toHaveTextContent('<script>')
    expect(document.querySelector('script, img, a[href]')).toBeNull()
  })
})

describe('résultat incomplet, ou aucun (FR-20, FR-23 à FR-25, AC-15 à AC-17)', () => {
  it('limite atteinte et texte coupé : dits avant le texte, avec ce qui n’a pas été lu', async () => {
    const [nord, sud] = RUN_RESULT.readings
    const { region, title } = await finished({
      limits: ['volume', 'cost'],
      incomplete: true,
      truncated: true,
      readings: [{ ...nord, reading: 'partial' }, { ...sud, reading: 'unread' }],
    })
    expect(title).toHaveTextContent('Résultat incomplet')
    expect(isBeforeText(region, 'Limites atteintes : volume lu, coût.')).toBe(true)
    expect(isBeforeText(region, 'Le texte ci-dessous a été coupé avant la fin.')).toBe(true)
    const documents = within(region).getByRole('list', { name: 'Documents lus' })
    expect(documents).toBeVisible()
    expect(within(documents).getAllByRole('listitem').map((d) => d.textContent)).toEqual([
      'Contrat Nord.pdf lu en partie',
      'Contrat Sud.pdf non lu',
    ])
  })

  it('étape en échec : la nomme, et montre le dernier texte terminé', async () => {
    const { region, title } = await finished({ incomplete: true, failed_step: 4 })
    expect(title).toHaveTextContent('Résultat incomplet')
    expect(region).toHaveTextContent(
      "L'étape 5, Rédiger : Tableau des différences, a échoué. Voici le dernier texte terminé avant elle.",
    )
    expect(within(region).getByRole('table')).toBeInTheDocument()
  })

  it.each<[string, Partial<WorkflowFinal>, string]>([
    ['aucune source valide', { outcome: 'no_source' }, "Je n'ai pas trouvé de source vérifiable"],
    [
      'aucun document',
      { outcome: 'no_documents', readings: [], cost_usd: 0 },
      'Aucun document ne correspond dans les bases de ce workflow.',
    ],
  ])('%s : le message habituel, rien à copier', async (_, changes, message) => {
    const { region } = await finished({ text: '', citations: [], ...changes })
    expect(region).toHaveTextContent(message)
    expect(within(region).queryByRole('button', { name: /^Copier/ })).not.toBeInTheDocument()
    expect(region).not.toHaveTextContent('pourra pas être rouvert')
  })
})

describe('envoi : Docs toujours, Sheets avec un tableau, rien pour un Invité ni si l’organisation a coupé, inactifs avec la raison si confidentiel (spec 022)', () => {
  const CHECK = `GET /api/workflow-runs/${RUN}/exports/check`
  const sending = (region: HTMLElement) =>
    within(region)
      .queryAllByRole('button', { name: /^Envoyer vers/ })
      .map((b) => b.textContent)

  it('Docs toujours ; Sheets seulement avec un tableau, y compris celui d’un graphique (FR-1, AC-2)', async () => {
    const { region, fetch } = await finished()
    expect(sending(region)).toEqual(['Envoyer vers Google Docs', 'Envoyer vers Google Sheets'])
    // Nothing is asked of the server before a click.
    expect(callsTo(fetch, CHECK)).toHaveLength(0)
  })

  it('sans tableau : Docs seulement', async () => {
    const { region } = await finished({ text: '# Faits\n\nLe préavis est de trois mois [1].' })
    expect(sending(region)).toEqual(['Envoyer vers Google Docs'])
  })

  it('le tableau d’un graphique compte', async () => {
    const { region } = await finished({ text: CHARTED, blocks: CHARTED_BLOCKS })
    expect(sending(region)).toEqual(['Envoyer vers Google Docs', 'Envoyer vers Google Sheets'])
  })

  it('rien pour un Invité, ni si l’organisation a coupé l’envoi, ni sans texte (FR-14, FR-15, AC-9, AC-10)', async () => {
    const guest = { ...AS_MEMBER, permissions: AS_MEMBER.permissions.filter((p) => p !== 'results:export') }
    const first = await finished({}, {}, guest)
    expect(sending(first.region)).toEqual([])
    cleanup()
    vi.restoreAllMocks()

    const second = await finished({}, {}, { ...AS_MEMBER, result_export_enabled: false })
    expect(sending(second.region)).toEqual([])
    cleanup()
    vi.restoreAllMocks()

    const third = await finished({ text: '', citations: [], outcome: 'no_source' })
    expect(sending(third.region)).toEqual([])
  })

  it('confidentiel : boutons visibles mais inactifs, avec la raison (FR-13, AC-8)', async () => {
    const { region, fetch } = await finished(
      {},
      { [CHECK]: json({ allowed: false, reason: 'result_confidential', authorized: true }) },
    )
    const docs = within(region).getByRole('button', { name: 'Envoyer vers Google Docs' })
    await userEvent.click(docs)

    const reason = "Ce résultat vient d'une base confidentielle : il ne peut pas sortir de Forge."
    await waitFor(() => expect(docs).toHaveAttribute('aria-disabled', 'true'))
    const sheets = within(region).getByRole('button', { name: 'Envoyer vers Google Sheets' })
    expect(sheets).toHaveAttribute('aria-disabled', 'true')
    expect(docs).toHaveAccessibleDescription(reason)
    expect(sheets).toHaveAccessibleDescription(reason)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(docs).toHaveFocus()

    await userEvent.click(sheets)
    expect(callsTo(fetch, CHECK)).toHaveLength(1)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})


it('annonce qu’aucun courriel ne correspond', async () => {
  const { title } = await finished({ source: 'mail', text: '', outcome: 'no_documents', citations: [], email_sources: [], readings: [], seal: null })
  expect(title).toHaveTextContent('Aucun courriel ne correspond')
})


it('nomme les courriels lus en partie', async () => {
  const { region } = await finished({ source: 'mail', citations: [], email_sources: [],
    readings: [{ document_id: 'mail-1', name: 'Contrat', reading: 'partial' }], incomplete: true, seal: null })
  expect(within(region).getByText('Courriels :')).toBeInTheDocument()
  expect(within(region).getByText('1 lu en partie')).toBeInTheDocument()
})

it("agenda : rien trouvé, puis un événement disparu depuis l'accord (spec 029, FR-10)", async () => {
  const empty: Partial<WorkflowFinal> = { source: 'calendar', citations: [], event_sources: [], seal: null }
  const { title } = await finished({ ...empty, text: '', outcome: 'no_documents', readings: [] })
  expect(title).toHaveTextContent('Aucun événement ne correspond')
  cleanup()
  const { region } = await finished({ ...empty, incomplete: true,
    readings: [{ document_id: 'event-1', name: '', reading: 'unread' }, { document_id: 'event-2', name: 'Point Acme', reading: 'full' }] })
  const list = within(region).getByRole('list', { name: 'Événements lus' })
  expect(within(list).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['Un événement non lu', 'Point Acme lu en entier'])
})
