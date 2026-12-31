import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type CatalogModel,
  type Permission,
  type UsableModels,
  setCsrfToken,
} from '../../lib/api'
import {
  DRIVE_MAY_BE_MISSING,
  NO_MATCHING_DOCUMENT,
  OUTCOME_MESSAGES,
  messageFor,
  partialAccessMessage,
} from '../../lib/errors'
import {
  APPROVE,
  CITATION,
  EST,
  FIVE_SOURCES,
  MESSAGE,
  METADATA,
  NORD,
  NO_DOCUMENTS,
  OUEST,
  PLAN,
  PREPARE,
  REFUSE,
  RESULT,
  SMALL_PLAN,
  STOP,
  SUD,
  THREAD,
  analyzed,
  controlledStream,
  endedBy,
  ev,
  planned,
  read,
  withoutDocuments,
} from '../../test/analysis'
import {
  CHARTED,
  CHARTED_BLOCKS,
  FORMED,
  RAW,
  RAW_TYPED,
  expectChart,
  expectClosedSources,
  expectFormed,
} from '../../test/answer'
import { type Handler, apiError, callsTo, json, mockFetch, noContent, sse } from '../../test/fetch'
import {
  GEMINI_MODEL,
  HOSTILE_NAME,
  KB_CONTRATS,
  MEMBER_PERMISSIONS,
  MY_LIMIT_REACHED,
  refusedByLimit,
} from '../../test/fixtures'
import { ChatPanel } from './ChatPanel'

const ORG = 'org-acme'
const MODELS = 'GET /api/agents/analyst/models'
const CITATION_ROUTE = `GET /api/conversations/${THREAD}/messages/${MESSAGE}/citations/1`
const GEMINI: CatalogModel = {
  ...GEMINI_MODEL,
  id: PLAN.model.id,
  display_name: PLAN.model.display_name,
  pricing: 'per_token',
  cost: { input_usd_per_mtok: 0.5, output_usd_per_mtok: 3 },
}
const USABLE: UsableModels = {
  models: [GEMINI],
  default_model_id: GEMINI.id,
  confidential_scope: false,
  not_permitted_for_confidential: [],
}
const REQUEST = 'Compare les préavis'

/** Carole's chat, open on the Analyst with « Contrats » chosen. */
async function open(
  routes: Record<string, Handler | Handler[]>,
  permissions: Permission[] = MEMBER_PERMISSIONS,
) {
  const spy = mockFetch({
    'GET /api/configured-agents': json([]),
    'GET /api/agents': json([
      { name: 'analyst', description: 'Reads whole documents' },
      { name: 'assistant', description: 'General assistant' },
      { name: 'rag', description: 'Answers from your documents' },
    ]),
    'GET /api/tool-servers': json({ available: false, servers: [] }),
    'GET /api/agents/assistant/models': json(USABLE),
    'GET /api/knowledge-bases': json([KB_CONTRATS]),
    [MODELS]: json(USABLE),
    ...routes,
  })
  const view = render(<ChatPanel orgId={ORG} permissions={permissions} />)
  await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Assistant' }), 'Analyste')
  await userEvent.click(await screen.findByRole('checkbox', { name: /^Contrats/ }))
  await screen.findByText(GEMINI.display_name)
  return { spy, ...view }
}

async function send(text = REQUEST) {
  await userEvent.type(screen.getByLabelText('Message'), text)
  await userEvent.click(screen.getByRole('button', { name: 'Envoyer' }))
}

/** The plan, then its approval as it stands. */
async function analyze(approval: Handler | Handler[], routes = {}, plan = SMALL_PLAN) {
  const opened = await open({ [PREPARE]: planned(plan), [APPROVE]: approval, ...routes })
  await send()
  await userEvent.click(await approveButton())
  return opened
}

const approveButton = () => screen.findByRole('button', { name: 'Approuver et lire' })
const plan = () => screen.queryByRole('region', { name: 'Plan à approuver' })
const result = () => screen.findByRole('region', { name: /^Résultat/ })
const readings = (region: HTMLElement) =>
  within(within(region).getByRole('list', { name: "Documents de l'analyse" }))
    .getAllByRole('listitem')
    .map((item) => item.textContent)

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('Analyste : demande et plan', () => {
  it('les bases et le modèle, le plan, puis les seuls documents gardés', async () => {
    const { spy } = await open({ [PREPARE]: planned(), [APPROVE]: analyzed() })
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Que voulez-vous comparer ou résumer ?')
    expect(callsTo(spy, MODELS)[0].query.getAll('knowledge_base_ids')).toEqual([KB_CONTRATS.id])
    await send()

    expect(await screen.findByRole('heading', { name: 'Plan à approuver' })).toHaveFocus()
    expect(screen.getByText('Bases : Contrats')).toBeInTheDocument()
    expect(callsTo(spy, PREPARE)[0].body).toEqual({
      message: REQUEST,
      model_id: GEMINI.id,
      knowledge_base_ids: [KB_CONTRATS.id],
    })
    expect(callsTo(spy, APPROVE)).toHaveLength(0)

    await userEvent.click(screen.getByRole('checkbox', { name: new RegExp(OUEST.name) }))
    await userEvent.click(screen.getByRole('checkbox', { name: new RegExp(EST.name) }))
    await userEvent.click(await approveButton())
    const region = await result()
    expect(callsTo(spy, APPROVE)[0].body).toEqual({
      document_ids: [NORD.document_id, SUD.document_id],
    })
    // A document taken away is no longer spoken of.
    expect(region).not.toHaveTextContent(OUEST.name)
  })

  it('refuser le plan : rien ne suit, et le focus est sur la suite', async () => {
    const { spy } = await open({ [PREPARE]: planned(SMALL_PLAN), [REFUSE]: noContent() })
    await send()
    await userEvent.click(await screen.findByRole('button', { name: 'Refuser' }))
    expect(await screen.findByText(/^Plan refusé/)).toHaveFocus()
    expect(plan()).toBeNull()
    expect(callsTo(spy, APPROVE)).toHaveLength(0)
  })

  it('aucun document : un message fixe, sans plan ni résultat', async () => {
    await open({ [PREPARE]: withoutDocuments() })
    await send()
    expect(await screen.findByText(new RegExp(NO_MATCHING_DOCUMENT))).toHaveFocus()
    expect(plan()).toBeNull()
    expect(screen.queryByRole('region', { name: /^Résultat/ })).toBeNull()
  })

  it('avis fixes : bases perdues, documents Drive', async () => {
    const notices =
      ev('notice', { code: 'partial_access', readable: 1, total: 2 }) +
      ev('notice', { code: 'drive_may_be_missing' })
    await open({
      [PREPARE]: () =>
        new Response(METADATA + notices + ev('final', NO_DOCUMENTS), { status: 200 }),
    })
    await send()
    expect(await screen.findByText(DRIVE_MAY_BE_MISSING)).toBeInTheDocument()
    expect(
      screen.getByText(partialAccessMessage({ readable: 1, total: 2 })),
    ).toBeInTheDocument()
  })

  it('analyse déjà en cours : une explication, et le plan reste à approuver', async () => {
    const { spy } = await analyze([apiError(409, 'analysis_already_running'), analyzed()])
    expect(await screen.findByRole('alert')).toHaveTextContent(
      messageFor('analysis_already_running'),
    )
    await userEvent.click(await approveButton())
    await result()
    expect(callsTo(spy, APPROVE)).toHaveLength(2)
  })

  it('plan expiré : il disparaît, avec une explication', async () => {
    await analyze(apiError(409, 'plan_not_pending'))
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('plan_not_pending'))
    expect(plan()).toBeNull()
  })

  it('panne pendant la préparation : son message, jamais celui du serveur', async () => {
    await open({ [PREPARE]: endedBy('model_unavailable') })
    await send()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      messageFor('model_unavailable', { model: GEMINI.display_name }),
    )
    expect(screen.queryByText(/Raw server message/)).toBeNull()
  })
})

describe('Analyste : progression et résultat', () => {
  it("l'étape et le nombre de documents lus, puis le résultat complet", async () => {
    const stream = controlledStream()
    await analyze(stream.handler)
    act(() => stream.push(METADATA + read(1, 2)))

    const progress = await screen.findByRole('region', { name: 'Analyse en cours' })
    await waitFor(() => expect(progress).toHaveFocus())
    const status = within(progress).getByRole('status')
    await waitFor(() => expect(status).toHaveTextContent('1 document lu sur 2'))
    expect(status).toHaveTextContent('Lecture des documents')
    expect(screen.getByRole('button', { name: 'Envoyer' })).toBeDisabled()
    act(() => stream.push(ev('step', { step: 'write' })))
    await waitFor(() => expect(status).toHaveTextContent('Rédaction du résultat'))
    // Spec 026, FR-20.
    act(() => stream.push(ev('step', { step: 'verify' })))
    await waitFor(() => expect(status).toHaveTextContent('Vérification des sources'))
    act(() => {
      stream.push(ev('final', RESULT) + ev('done'))
      stream.end()
    })

    const region = await result()
    expect(within(region).getByRole('heading', { name: 'Résultat' })).toHaveFocus()
    expect(within(region).getByRole('heading', { name: 'Préavis' })).toBeInTheDocument()
    expect(within(region).getByRole('columnheader', { name: 'Contrat' })).toBeInTheDocument()
    expect(within(region).getByText('2 lus en entier')).toBeInTheDocument()
    expect(within(region).queryByText(/incomplet/)).toBeNull()
  })

  it('résultat incomplet : les limites, ce qui manque, et jamais pourquoi', async () => {
    const final = {
      ...RESULT,
      incomplete: true,
      truncated: true,
      limits: ['volume', 'cost'] as const,
      readings: [
        { document_id: NORD.document_id, reading: 'full' as const },
        // What the server never sends is not shown either.
        { document_id: SUD.document_id, reading: 'unread' as const, reason: 'Accès retiré' },
        { document_id: EST.document_id, reading: 'partial' as const },
      ],
    }
    await analyze(analyzed({ ...final, limits: [...final.limits] }), {}, PLAN)

    const region = await result()
    expect(within(region).getByRole('heading', { name: 'Résultat incomplet' })).toHaveFocus()
    expect(within(region).getByText('Limites atteintes : volume lu, coût.')).toBeInTheDocument()
    expect(within(region).getByText(/coupé avant la fin/)).toBeInTheDocument()
    expect(
      within(region).getByText('1 lu en entier, 1 lu en partie, 2 non lus'),
    ).toBeInTheDocument()
    expect(readings(region)).toEqual([
      'Contrat Nord.pdf lu en entier',
      'Contrat Sud.pdf non lu',
      'Contrat Est.pdf lu en partie',
      // Nothing was said of this one: never shown as read.
      'Ancien contrat Ouest.pdf non lu',
    ])
    const unread = within(region).getByText(SUD.name).closest('li')
    expect(unread?.outerHTML).not.toMatch(/title=|aria-describedby|accès|droit|erreur|échec/i)
  })

  it.each([
    ['no_source', OUTCOME_MESSAGES.no_source],
    ['not_found', OUTCOME_MESSAGES.not_found],
  ] as const)('%s sans texte : le message habituel, et ce qui a été lu', async (outcome, text) => {
    await analyze(analyzed({ ...RESULT, text: '', outcome, citations: [] }))
    const region = await result()
    expect(within(region).getByText(text)).toBeInTheDocument()
    expect(within(region).getByText('2 lus en entier')).toBeInTheDocument()
    expect(within(region).queryByRole('button', { name: 'Copier' })).toBeNull()
  })

  it('Voir en graphique (spec 027, AC-1)', async () => {
    await analyze(analyzed({ ...RESULT, text: CHARTED, blocks: CHARTED_BLOCKS }))
    await expectChart(await result())
  })

  it('Sources (5), liste fermée ; sans source, aucun bouton', async () => {
    await analyze(analyzed({ ...RESULT, citations: FIVE_SOURCES }))
    expectClosedSources(await result())
    cleanup()
    vi.restoreAllMocks()
    await analyze(analyzed({ ...RESULT, citations: [] }))
    expect(within(await result()).queryByRole('button', { name: /source/i })).toBeNull()
  })

  it("la source vérifiée s'ouvre, et rend le focus", async () => {
    await analyze(analyzed(), {
      [CITATION_ROUTE]: json({ status: 'available', citation: CITATION }),
    })
    const marker = await screen.findByRole('button', { name: 'Ouvrir la source 1' })
    await userEvent.click(marker)
    expect(await screen.findByText(CITATION.text)).toBeInTheDocument()
    expect(screen.getByText('Source 1')).toHaveFocus()
    await userEvent.click(screen.getByRole('button', { name: 'Fermer la source 1' }))
    expect(marker).toHaveFocus()
  })

  it('« Copier » : le texte affiché, avec les numéros de source', async () => {
    const user = userEvent.setup() // gives the page a clipboard
    await analyze(analyzed())
    const region = await result()
    const write = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    await user.click(within(region).getByRole('button', { name: 'Copier' }))
    expect(write).toHaveBeenCalledExactlyOnceWith(RESULT.text)
    expect(await within(region).findByText('Texte copié.')).toHaveAttribute('role', 'status')

    write.mockRejectedValue(new DOMException('denied', 'NotAllowedError'))
    await user.click(within(region).getByRole('button', { name: 'Copier' }))
    expect(await within(region).findByRole('alert')).toHaveTextContent('La copie a échoué')
    expect(within(region).queryByText('Texte copié.')).toBeNull()
  })

  it('même affichage ; question, passage et nom en texte brut (spec 025, AC-1)', async () => {
    await open({
      [PREPARE]: planned({ ...SMALL_PLAN, documents: [{ ...NORD, name: RAW }, SUD] }),
      [APPROVE]: analyzed({ ...RESULT, text: FORMED }),
      [CITATION_ROUTE]: json({ status: 'available', citation: { ...CITATION, text: RAW } }),
    })
    await send(RAW_TYPED)
    await userEvent.click(await approveButton())
    const region = await result()
    expectFormed(region)
    expect(screen.getByRole('heading', { name: RAW })).toBeInTheDocument()
    await userEvent.click(within(region).getByRole('button', { name: 'Ouvrir la source 1' }))
    // The name of the document read, then the passage.
    await waitFor(() => expect(within(region).getAllByText(RAW)).toHaveLength(2))
  })

  it('texte, nom et reformulation piégés : du texte, aucune adresse appelée', async () => {
    const hostile = { ...NORD, name: HOSTILE_NAME }
    const { spy } = await analyze(
      analyzed({ ...RESULT, text: `# Titre\n\n${HOSTILE_NAME}` }),
      {},
      { ...SMALL_PLAN, understanding: HOSTILE_NAME, documents: [hostile, SUD] },
    )
    const region = await result()
    expect(within(region).getAllByText(HOSTILE_NAME)).toHaveLength(2)
    expect(region.querySelector('a, img, script')).toBeNull()
    const addresses = spy.mock.calls.map(([input]) => String(input))
    expect(addresses.every((address) => address.startsWith('/api/'))).toBe(true)
  })

  it('arrêter : plus de progression, aucun résultat, puis une nouvelle demande est possible', async () => {
    const stream = controlledStream()
    const { spy } = await analyze(stream.handler, { [STOP]: noContent() })
    act(() => stream.push(METADATA + read(0, 2)))
    await userEvent.click(await screen.findByRole('button', { name: 'Arrêter' }))

    expect(await screen.findByText(messageFor('analysis_stopped'))).toHaveFocus()
    expect(callsTo(spy, STOP)).toHaveLength(1)
    expect(callsTo(spy, APPROVE)[0].signal?.aborted).toBe(true)
    expect(screen.queryByRole('region', { name: /^(Analyse en cours|Résultat)/ })).toBeNull()
    await userEvent.type(screen.getByLabelText('Message'), 'Autre')
    expect(screen.getByRole('button', { name: 'Envoyer' })).toBeEnabled()
  })

  it.each(['analysis_access_lost', 'analysis_model_not_allowed', 'agent_error'])(
    'erreur %s pendant la lecture : son message, aucun résultat',
    async (code) => {
      await analyze(endedBy(code))
      expect(await screen.findByRole('alert')).toHaveTextContent(messageFor(code))
      expect(screen.queryByRole('region', { name: /^(Analyse en cours|Résultat)/ })).toBeNull()
      expect(screen.queryByText(/Raw server message/)).toBeNull()
    },
  )

  it('un message de suite : un nouveau plan à approuver, le résultat précédent reste', async () => {
    const { spy } = await analyze(analyzed(), { [PREPARE]: [planned(SMALL_PLAN), planned()] })
    await result()
    await send('Et pour les pénalités ?')

    expect(await screen.findByRole('heading', { name: 'Plan à approuver' })).toHaveFocus()
    expect(callsTo(spy, PREPARE)[1].body).toEqual({
      message: 'Et pour les pénalités ?',
      thread_id: THREAD,
    })
    expect(callsTo(spy, APPROVE)).toHaveLength(1)
    expect(await result()).toBeInTheDocument()

    // A third request takes the place of the plan, which can no longer be approved.
    await send('Plutôt les durées')
    expect(await screen.findByText(/^Ce plan a été remplacé/)).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getAllByRole('button', { name: 'Approuver et lire' })).toHaveLength(1),
    )
  })

  it("quitter l'Analyste ferme le flux", async () => {
    const stream = controlledStream()
    const { spy } = await analyze(stream.handler)
    act(() => stream.push(METADATA + read(0, 2)))
    await screen.findByRole('button', { name: 'Arrêter' })
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Assistant' }), 'Assistant')
    expect(callsTo(spy, APPROVE)[0].signal?.aborted).toBe(true)
  })
})

describe('Analyste : limites de dépense (spec 013)', () => {
  const MY_LIMIT = messageFor('spending_limit_reached', { spending: MY_LIMIT_REACHED })
  const field = () => screen.getByLabelText('Message')

  it('accord refusé : les montants dans le plan, les documents choisis, puis un accord possible', async () => {
    const spending = { ...MY_LIMIT_REACHED, needed_usd: 1.7134, available_usd: 1.709 }
    const { spy } = await open({
      [PREPARE]: planned(SMALL_PLAN),
      [APPROVE]: [refusedByLimit(spending), analyzed()],
    })
    await send()
    await userEvent.click(await screen.findByRole('checkbox', { name: new RegExp(SUD.name) }))
    await userEvent.click(await approveButton())

    const alert = await within(plan() as HTMLElement).findByRole('alert')
    expect(alert.textContent).toBe(messageFor('spending_limit_reached', { spending }))
    await userEvent.click(await approveButton())
    await result()
    expect(callsTo(spy, APPROVE).map((c) => c.body)).toEqual([
      { document_ids: [NORD.document_id] },
      { document_ids: [NORD.document_id] },
    ])
  })

  it("avec spending:manage : quoi faire, à la demande, à la préparation et à l'accord", async () => {
    const failed = { code: 'spending_limit_reached', message: 'Raw.', spending: MY_LIMIT_REACHED }
    const platform = { ...MY_LIMIT_REACHED, limit: 'platform', needed_usd: 1.7134 } as const
    await open(
      {
        [PREPARE]: [
          refusedByLimit(),
          sse(METADATA + ev('error', failed) + ev('done')),
          planned(SMALL_PLAN),
        ],
        [APPROVE]: refusedByLimit(platform),
      },
      [...MEMBER_PERMISSIONS, 'spending:manage'],
    )
    const mine = /1er février\. Vous pouvez changer cette limite dans l'onglet « Dépenses »\.$/
    const sendAgain = () => userEvent.click(screen.getByRole('button', { name: 'Envoyer' }))
    await send()
    expect(await screen.findByRole('alert')).toHaveTextContent(mine)
    await sendAgain()
    // The request stays in the thread this time: its preparation started.
    expect(await screen.findByRole('heading', { name: REQUEST })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(mine))
    await sendAgain()
    await userEvent.click(await approveButton())
    expect(await within(plan() as HTMLElement).findByRole('alert')).toHaveTextContent(
      /1er février\. Contactez l'exploitant de la plateforme\.$/,
    )
  })

  it('première demande refusée : la demande revient dans le champ, sans plan', async () => {
    let refuse: () => void = () => {}
    const waiting = new Promise<void>((resolve) => void (refuse = resolve))
    await open({
      [PREPARE]: async (call) => {
        await waiting
        return refusedByLimit()(call)
      },
    })
    await send()
    act(() => screen.getByRole('button', { name: 'Arrêter' }).focus())
    refuse()
    expect(await screen.findByRole('alert')).toHaveTextContent(MY_LIMIT)
    expect(field()).toHaveValue(REQUEST)
    // « Arrêter », which had the focus, is gone with the request.
    expect(field()).toHaveFocus()
    expect(plan()).toBeNull()
    expect(screen.queryByRole('heading', { name: REQUEST })).toBeNull()
    expect(screen.queryByText(/Raw server message/)).toBeNull()
  })

  it('demande suivante refusée : le plan garde ses boutons et les documents retirés', async () => {
    const { spy } = await open({
      [PREPARE]: [planned(SMALL_PLAN), refusedByLimit()],
      [APPROVE]: analyzed(),
    })
    await send()
    await userEvent.click(await screen.findByRole('checkbox', { name: new RegExp(SUD.name) }))
    await send('Et les pénalités ?')

    expect(await screen.findByRole('alert')).toHaveTextContent(MY_LIMIT)
    expect(field()).toHaveValue('Et les pénalités ?')
    expect(screen.queryByText(/^Ce plan a été remplacé/)).toBeNull()
    expect(screen.getByRole('checkbox', { name: new RegExp(SUD.name) })).not.toBeChecked()
    await userEvent.click(await approveButton())
    await result()
    expect(callsTo(spy, APPROVE)[0].body).toEqual({ document_ids: [NORD.document_id] })
  })

  it('limite atteinte pendant la préparation : pourquoi, aucun plan, la demande gardée', async () => {
    const error = { code: 'spending_limit_reached', message: 'Raw.', spending: MY_LIMIT_REACHED }
    await open({
      [PREPARE]: sse(METADATA + ev('step', { step: 'search' }) + ev('error', error) + ev('done')),
    })
    await send()
    expect(await screen.findByRole('alert')).toHaveTextContent(MY_LIMIT)
    expect(plan()).toBeNull()
    expect(field()).toHaveValue(REQUEST)
  })
})
