import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type {
  ActiveOrganization,
  ConfiguredAgentSummary,
  WaitingRun,
  WorkflowSummary,
} from '../../lib/api'
import { controlledStream } from '../../test/analysis'
import {
  type Handler,
  apiError,
  calls,
  callsTo,
  json,
  jsonResponse,
  mockFetch,
  noContent,
  sse,
} from '../../test/fetch'
import {
  AGENT_JURIDIQUE,
  ALICE,
  AS_ADMIN,
  AS_MEMBER,
  AS_OWNER,
  GEMINI_MODEL,
  HOSTILE_NAME,
  JURIDIQUE_DETAIL,
  KB_CONTRATS,
  KB_RH,
  LAUNCH_PREVIEW,
  LOST_BASE_ID,
  OPUS_MODEL,
  PERMISSIONS_OF,
  PRICED_GEMINI,
  RECEIVED_WORKFLOW,
  USABLE_DEFAULT_ONLY,
  WORKFLOW,
  withDraft,
} from '../../test/fixtures'
import {
  APPROVE_RUN,
  READ_RUN,
  REFUSE_RUN,
  RUN,
  RUN_STARTED,
  STOP_RUN,
  approvalEvent,
  finalEvent,
  reading,
  waitingRun,
} from '../../test/workflowRun'
import { messageFor } from '../../lib/errors'
import { EXAMPLES } from '../workflows/examples'
import { AgentsPanel } from './AgentsPanel'

const LIST = 'GET /api/configured-agents'
const CREATE = 'POST /api/configured-agents'
const DETAIL = `GET /api/configured-agents/${AGENT_JURIDIQUE.id}`
const SAVE = `PUT /api/configured-agents/${AGENT_JURIDIQUE.id}/draft`
const DELETE = `DELETE /api/configured-agents/${AGENT_JURIDIQUE.id}`
const MODELS = 'GET /api/agents/rag/models'
const WORKFLOWS = 'GET /api/workflows'
const DELETE_WORKFLOW = `DELETE /api/workflows/${WORKFLOW.id}`

const MINE: ConfiguredAgentSummary = { ...AGENT_JURIDIQUE, is_owner: true }
const SUPPORT: ConfiguredAgentSummary = {
  ...AGENT_JURIDIQUE,
  id: '6c2a8d3f-0e4b-4f9c-9d7e-2b3c4d5e6f70',
  name: 'Support produit',
  description: 'Réponses tirées des guides.',
  owner_name: 'Eve',
  readable_knowledge_bases: 3,
  total_knowledge_bases: 3,
}
const PAIE: ConfiguredAgentSummary = {
  ...SUPPORT,
  id: '7d3b9e40-1f5c-4a0d-8e8f-3c4d5e6f7081',
  name: 'Paie',
  description: 'Bulletins et congés.',
  readable_knowledge_bases: 0,
}

type Routes = Record<string, Handler | Handler[]>

function show(routes: Routes = {}, organization: ActiveOrganization = AS_MEMBER) {
  const fetch = mockFetch({
    [LIST]: json([MINE, SUPPORT, PAIE]),
    [WORKFLOWS]: json([]),
    [DETAIL]: json(JURIDIQUE_DETAIL),
    [MODELS]: json(USABLE_DEFAULT_ONLY),
    'GET /api/knowledge-bases': json([KB_CONTRATS, KB_RH]),
    ...routes,
  })
  const onChat = vi.fn()
  render(
    <AgentsPanel
      organization={organization}
      currentUser={{ id: ALICE.user_id, name: ALICE.name }}
      onChat={onChat}
      onConversation={vi.fn()}
    />,
  )
  return { fetch, onChat }
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const sheet = () => screen.getByRole('complementary', { name: "Fiche de l'assistant" })
const preview = () => screen.getByRole('complementary', { name: 'Aperçu' })
const createAgent = async () => {
  await userEvent.click(await screen.findByRole('button', { name: 'Créer' }))
  await userEvent.click(button(/^Assistant simple/))
}
const openForm = async () => {
  await userEvent.click(await screen.findByRole('button', { name: 'Modifier' }))
  return screen.findByRole('textbox', { name: /^Nom/ })
}

afterEach(() => vi.restoreAllMocks())

describe('catalogue', () => {
  it('un favori se choisit et se retire dans sa fiche ; un refus se dit (spec 050, AC-2)', async () => {
    const path = `/api/configured-agents/${MINE.id}/favorite`
    const { fetch } = show({
      [`PUT ${path}`]: [apiError(404, 'agent_not_found'), () => new Response(null, { status: 204 })],
      [`DELETE ${path}`]: () => new Response(null, { status: 204 }),
    })
    const star = await screen.findByRole('button', { name: 'Favori' })
    await userEvent.click(star)
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('agent_not_found'))
    expect(star).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(star)
    await waitFor(() => expect(star).toHaveAttribute('aria-pressed', 'true'))
    await userEvent.click(star)
    await waitFor(() => expect(star).toHaveAttribute('aria-pressed', 'false'))
    expect(callsTo(fetch, `DELETE ${path}`)).toHaveLength(1)
  })

  it('« Mes assistants » ne montre que les miens ; un assistant partagé n’offre aucune modification', async () => {
    const { onChat } = show()

    expect(await screen.findByRole('button', { name: /^Juridique/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Support produit/ })).not.toBeInTheDocument()
    expect(within(sheet()).getByRole('button', { name: 'Modifier' })).toBeInTheDocument()

    await userEvent.click(button('Partagés avec moi'))

    expect(button('Partagés avec moi')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('button', { name: /^Juridique/ })).not.toBeInTheDocument()
    await userEvent.click(button(/^Support produit/))
    expect(sheet()).toHaveTextContent('Support produit')
    expect(sheet()).toHaveTextContent('Eve')
    expect(
      screen.queryByRole('button', { name: /Modifier|Supprimer|Partager|Partage$/ }),
    ).not.toBeInTheDocument()

    await userEvent.click(within(sheet()).getByRole('button', { name: 'Discuter' }))
    expect(onChat).toHaveBeenCalledWith(SUPPORT.id)
  })

  it('dit mes accès : partiels, puis aucun, avec la personne à contacter', async () => {
    show()

    expect(await screen.findByRole('button', { name: /1 base sur 2/ })).toBeInTheDocument()
    expect(sheet()).toHaveTextContent("Vous n'avez pas accès à 1 des 2 bases de cet assistant.")

    await userEvent.click(button('Partagés avec moi'))
    await userEvent.click(button(/^Paie/))
    expect(sheet()).toHaveTextContent('Aucune base accessible')
    expect(sheet()).toHaveTextContent("Contactez Eve, propriétaire de l'assistant")
    expect(within(sheet()).queryByRole('button', { name: 'Discuter' })).not.toBeInTheDocument()
  })

  it('signale mon brouillon non publié (spec 015, FR-5)', async () => {
    show({ [LIST]: json([{ ...MINE, has_draft: true }, SUPPORT]) })
    expect(await screen.findByRole('button', { name: /^Juridique Brouillon/ })).toBeInTheDocument()
    await userEvent.click(button('Partagés avec moi'))
    expect(button(/^Support produit/)).not.toHaveTextContent('Brouillon')
  })

  it('cherche dans le nom et la description, sans tenir compte des accents ni de la casse', async () => {
    show({ [LIST]: json([MINE, { ...SUPPORT, is_owner: true }, { ...PAIE, is_owner: true }]) })
    await screen.findByRole('button', { name: /^Juridique/ })
    const search = screen.getByRole('searchbox', { name: 'Rechercher un assistant' })

    await userEvent.type(search, 'REPONSES')
    expect(button(/^Support produit/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Juridique/ })).not.toBeInTheDocument()
    expect(sheet()).toHaveTextContent('Support produit')

    await userEvent.clear(search)
    await userEvent.type(search, 'introuvable')
    expect(screen.getByRole('heading', { name: 'Aucun assistant trouvé' })).toBeInTheDocument()
  })

  it('vide, puis en erreur avec un nouvel essai', async () => {
    show({ [LIST]: [apiError(500, 'internal_error'), json([])] })

    await userEvent.click(await screen.findByRole('button', { name: 'Réessayer' }))
    expect(
      await screen.findByRole('heading', { name: "Vous n'avez pas encore d'assistant" }),
    ).toBeInTheDocument()
  })

  it('« Gestion » exige configured_agents:administer, jamais un rôle', async () => {
    const { fetch } = show({}, { ...AS_ADMIN, permissions: AS_MEMBER.permissions })
    await screen.findByRole('button', { name: /^Juridique/ })

    expect(screen.queryByRole('button', { name: 'Gestion' })).not.toBeInTheDocument()
    expect(calls(fetch).some((c) => c.path.endsWith('/administration'))).toBe(false)
  })
})

describe('création', () => {
  it('garde la saisie d’une étape à l’autre et n’envoie qu’une fois, à la fin (AC-1)', async () => {
    const created = {
      ...JURIDIQUE_DETAIL,
      name: 'Accueil',
      description: '',
      knowledge_bases: [{ id: KB_CONTRATS.id, name: 'Contrats' }],
      shares: [],
    }
    const { fetch } = show({ [LIST]: [json([]), json([MINE])], [CREATE]: json(created, 201) })
    await createAgent()

    await userEvent.type(screen.getByRole('textbox', { name: /^Nom/ }), 'Accueil')
    await userEvent.click(button('Suivant'))
    await userEvent.click(await screen.findByRole('checkbox', { name: /Contrats/ }))
    await userEvent.click(button('Suivant'))
    await userEvent.type(screen.getByRole('textbox', { name: /^Instructions/ }), 'Sois bref.')
    expect(screen.getByText('10 sur 4 000')).toBeInTheDocument()
    expect(screen.getByText(/N'écrivez rien de secret ici/)).toBeInTheDocument()

    await userEvent.click(button('1. Présentation'))
    expect(screen.getByRole('textbox', { name: /^Nom/ })).toHaveValue('Accueil')
    await userEvent.click(button('2. Bases et modèle'))
    expect(await screen.findByRole('checkbox', { name: /Contrats/ })).toBeChecked()
    expect(callsTo(fetch, CREATE)).toHaveLength(0)

    await userEvent.click(button('Créer'))

    expect(await screen.findByText(/^Assistant créé/)).toBeInTheDocument()
    expect(callsTo(fetch, CREATE).map((c) => c.body)).toEqual([
      {
        kind: 'rag',
        name: 'Accueil',
        description: '',
        instructions: 'Sois bref.',
        default_model_id: null,
        knowledge_base_ids: [KB_CONTRATS.id],
        suggested_questions: [],
      },
    ])
    // Then the sharing of the agent, still private.
    expect(button('Partage')).toHaveAttribute('aria-pressed', 'true')
    expect(callsTo(fetch, LIST)).toHaveLength(2)
  })

  it('sans nom : ramène à l’étape du champ, rien n’est envoyé (AC-2)', async () => {
    const { fetch } = show()
    await createAgent()
    await userEvent.click(button('3. Instructions'))

    await userEvent.click(button('Créer'))
    expect(screen.getByRole('alert')).toHaveTextContent('Donnez un nom à cet assistant.')
    expect(screen.getByRole('textbox', { name: /^Nom/ })).toHaveFocus()
    expect(callsTo(fetch, CREATE)).toHaveLength(0)
  })

  it.each([
    [403, 'model_not_allowed', "Ce modèle n'est pas autorisé dans votre organisation."],
    [404, 'knowledge_base_not_found', /introuvable/],
    [422, 'knowledge_bases_required', /sans dépasser le nombre permis/],
  ])('un refus %i %s ramène à « Bases et modèle », sans perdre la saisie', async (status, code, text) => {
    show({ [CREATE]: apiError(status, code) })
    await createAgent()
    await userEvent.type(screen.getByRole('textbox', { name: /^Nom/ }), 'Accueil')
    await userEvent.click(button('Suivant'))
    await userEvent.click(await screen.findByRole('checkbox', { name: /Contrats/ }))
    await userEvent.click(button('Suivant'))

    await userEvent.click(button('Créer'))

    expect(await screen.findByRole('alert')).toHaveTextContent(text)
    expect(button('2. Bases et modèle')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(button('Précédent'))
    expect(screen.getByRole('textbox', { name: /^Nom/ })).toHaveValue('Accueil')
  })

  it('se parcourt au clavier, du nom à la dernière étape', async () => {
    show()
    ;(await screen.findByRole('button', { name: 'Créer' })).focus()
    await userEvent.keyboard('{Enter}')
    expect(button(/^Assistant simple/)).toHaveFocus()
    await userEvent.keyboard('{Enter}')

    expect(screen.getByRole('textbox', { name: /^Nom/ })).toHaveFocus()
    await userEvent.keyboard('Accueil{Enter}')
    expect(button('2. Bases et modèle')).toHaveFocus()
    await screen.findByRole('checkbox', { name: /Contrats/ })
    await userEvent.tab() // « 3. Instructions »
    await userEvent.tab()
    expect(screen.getByRole('checkbox', { name: /Contrats/ })).toHaveFocus()
    await userEvent.keyboard(' ')
    expect(screen.getByRole('checkbox', { name: /Contrats/ })).toBeChecked()
    button('Suivant').focus()
    await userEvent.keyboard('{Enter}')
    // « Suivant » is gone at the last step: the focus is not lost with it.
    expect(button('3. Instructions')).toHaveFocus()
  })

  it('demande avant de quitter une saisie non enregistrée', async () => {
    show()
    await createAgent()
    await userEvent.type(screen.getByRole('textbox', { name: /^Nom/ }), 'Accueil')

    await userEvent.click(button('Retour aux assistants'))
    expect(screen.getByRole('alertdialog', { name: 'Quitter sans enregistrer ?' })).toBeVisible()
    await userEvent.keyboard('{Escape}')
    expect(button('Retour aux assistants')).toHaveFocus()
    expect(screen.getByRole('textbox', { name: /^Nom/ })).toHaveValue('Accueil')

    await userEvent.click(button('Retour aux assistants'))
    await userEvent.click(button('Quitter'))
    expect(screen.getByRole('heading', { name: 'Mes assistants' })).toHaveFocus()
    expect(await screen.findByRole('button', { name: /^Juridique/ })).toBeInTheDocument()
  })
})

describe('modification', () => {
  it('pendant l’enregistrement, les champs sont bloqués : rien de saisi n’est perdu', async () => {
    let answer: (response: Response) => void = () => {}
    const saved = withDraft({ name: 'Juridique A' })
    show({ [SAVE]: () => new Promise<Response>((resolve) => (answer = resolve)) })
    const name = await openForm()
    await userEvent.type(name, ' A')

    await userEvent.click(button('Enregistrer'))
    await userEvent.type(name, 'BC')
    expect(name).toHaveValue('Juridique A')
    expect(name).toBeDisabled()
    await userEvent.click(button('Instructions'))
    expect(screen.getByRole('textbox', { name: /^Instructions/ })).toBeDisabled()

    answer(jsonResponse(saved))
    expect(await screen.findByText('Brouillon enregistré.')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: /^Instructions/ })).toBeEnabled()
  })

  it('une base non accessible reste débranchable, sans nom (AC-20)', async () => {
    const { fetch } = show({
      [SAVE]: json(withDraft({ knowledge_bases: [{ id: KB_CONTRATS.id, name: 'Contrats' }] })),
    })
    await openForm()
    await userEvent.click(button('Bases et modèle'))

    const lost = await screen.findByRole('checkbox', { name: /Base non accessible/ })
    expect(lost).toBeChecked()
    expect(document.body).not.toHaveTextContent(LOST_BASE_ID)
    // Never sent to the list of models: the server would refuse the whole request.
    expect(callsTo(fetch, MODELS).map((c) => c.query.getAll('knowledge_base_ids'))).toEqual([
      [KB_CONTRATS.id],
    ])

    await userEvent.click(lost)
    await userEvent.click(button('Enregistrer'))

    expect(await screen.findByText('Brouillon enregistré.')).toBeInTheDocument()
    expect(callsTo(fetch, SAVE).map((c) => c.body)).toMatchObject([
      { knowledge_base_ids: [KB_CONTRATS.id] },
    ])
    expect(screen.queryByRole('checkbox', { name: /Base non accessible/ })).not.toBeInTheDocument()
  })

  it('le modèle par défaut est facultatif ; un modèle non permis est expliqué, pas proposé', async () => {
    const { fetch } = show({
      [MODELS]: json({
        ...USABLE_DEFAULT_ONLY,
        confidential_scope: true,
        not_permitted_for_confidential: [GEMINI_MODEL],
      }),
      [SAVE]: json(withDraft({ default_model_id: OPUS_MODEL.id })),
    })
    await openForm()
    await userEvent.click(button('Bases et modèle'))

    expect(await screen.findByRole('radio', { name: /Celui de l'organisation/ })).toBeChecked()
    expect(screen.getByRole('radio', { name: /Gemini 3.5 Flash.*Non permis/ })).toBeDisabled()
    await userEvent.click(screen.getByRole('radio', { name: /^Claude Opus 5.5/ }))
    await userEvent.click(button('Enregistrer'))

    await screen.findByText('Brouillon enregistré.')
    expect(callsTo(fetch, SAVE)[0].body).toMatchObject({ default_model_id: OPUS_MODEL.id })
  })

  it('un modèle par défaut devenu inutilisable reste affiché jusqu’à un autre choix', async () => {
    show({ [DETAIL]: json({ ...JURIDIQUE_DETAIL, default_model_id: 'openai:ancien' }) })
    await openForm()
    await userEvent.click(button('Bases et modèle'))

    const current = await screen.findByRole('radio', { name: /openai:ancien/ })
    expect(current).toBeChecked()
    expect(current).toHaveAccessibleName(/plus utilisable/)
  })

  it('l’aperçu montre la fiche et n’interroge aucun modèle', async () => {
    const { fetch } = show()
    await openForm()

    expect(preview()).toHaveTextContent('Posez une question à « Juridique »')
    expect(preview()).toHaveTextContent("Assistant d'Alice")
    expect(preview()).not.toHaveTextContent('Réponds en trois phrases')
    const situation = within(preview()).getByRole('combobox', { name: 'Situation de la personne' })
    await userEvent.selectOptions(situation, 'Accès partiel')
    expect(preview()).toHaveTextContent("Vous n'avez pas accès à 1 des 2 bases de cet assistant.")
    await userEvent.selectOptions(situation, 'Aucun accès')
    expect(preview()).toHaveTextContent("Vous n'avez accès à aucune base de cet assistant")
    expect(preview()).toHaveTextContent('Contactez Alice')

    expect(calls(fetch).filter((c) => c.method !== 'GET')).toEqual([])
    expect(calls(fetch).some((c) => /stream|invoke/.test(c.path))).toBe(false)
  })

  it('la suppression est confirmée, puis la liste est à jour', async () => {
    const { fetch } = show({ [LIST]: [json([MINE]), json([])], [DELETE]: noContent() })
    await openForm()

    await userEvent.click(button("Supprimer l'assistant"))
    const dialog = screen.getByRole('alertdialog', { name: 'Supprimer « Juridique » ?' })
    expect(within(dialog).getByRole('button', { name: 'Garder' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(button("Supprimer l'assistant")).toHaveFocus()
    expect(callsTo(fetch, DELETE)).toHaveLength(0)

    await userEvent.click(button("Supprimer l'assistant"))
    await userEvent.click(button('Supprimer'))

    expect(await screen.findByText('« Juridique » est supprimé.')).toHaveFocus()
    expect(
      await screen.findByRole('heading', { name: "Vous n'avez pas encore d'assistant" }),
    ).toBeInTheDocument()
  })

  it('assistant supprimé entre-temps : le dit, sans perdre le retour', async () => {
    show({ [DETAIL]: apiError(404, 'agent_not_found') })
    await userEvent.click(await screen.findByRole('button', { name: 'Modifier' }))

    expect(await screen.findByRole('alert')).toHaveTextContent("Cet assistant n'est plus disponible.")
    await userEvent.click(button('Retour aux assistants'))
    expect(await screen.findByRole('button', { name: /^Juridique/ })).toBeInTheDocument()
  })

  it('les textes piégés restent du texte brut', async () => {
    const hostile = { name: HOSTILE_NAME, description: HOSTILE_NAME }
    show({
      [LIST]: json([{ ...MINE, ...hostile, owner_name: HOSTILE_NAME }]),
      [DETAIL]: json({ ...JURIDIQUE_DETAIL, ...hostile, instructions: HOSTILE_NAME }),
    })

    expect(await screen.findAllByText(HOSTILE_NAME)).not.toHaveLength(0)
    await openForm()
    expect(preview()).toHaveTextContent('<script>alert(1)</script>')
    expect(document.querySelector('script, img, a[href]')).toBeNull()
  })
})

describe('workflows (spec 018)', () => {
  /** Local times: the notice is written in the time of the computer. */
  const at = (day: number, hours: number, minutes: number) =>
    new Date(2026, 11, day, hours, minutes).toISOString()
  const waiting = (deadline: string, run_id = 'run-1') => ({ run_id, step_index: 2, deadline })
  const workflowSheet = () => screen.getByRole('complementary', { name: 'Fiche du workflow' })

  afterEach(() => vi.useRealTimers())

  it.each([
    ['private', /^Ce workflow est privé\. /],
    ['people', /^Ce workflow est partagé avec des personnes désignées\. /],
    ['organization', /^Ce workflow est partagé avec toute l'organisation, sauf les Invités\. /],
  ] as const)('la fiche dit la portée (%s) et ce que voient les administrateurs', async (scope, said) => {
    show({ [WORKFLOWS]: json([{ ...WORKFLOW, scope }]) })
    await screen.findByRole('complementary', { name: 'Fiche du workflow' })
    const line = within(workflowSheet()).getByText(said)
    expect(line).toHaveTextContent(/ Les administrateurs voient son nom, .*, jamais son contenu\.$/)
    expect(workflowSheet()).not.toHaveTextContent(/vous seul/i)
  })

  it('« Créer » propose un assistant simple ou un workflow, au clavier (FR-1)', async () => {
    show()
    const create = await screen.findByRole('button', { name: 'Créer' })
    create.focus()
    await userEvent.keyboard('{Enter}')
    expect(create).toHaveAttribute('aria-expanded', 'true')
    expect(button(/^Assistant simple/)).toHaveFocus()

    await userEvent.keyboard('{Escape}')
    expect(create).toHaveFocus()
    expect(screen.queryByRole('button', { name: /^Workflow/ })).not.toBeInTheDocument()

    await userEvent.keyboard('{Enter}')
    await userEvent.tab()
    expect(button(/^Workflow/)).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(screen.getByRole('heading', { level: 1, name: 'Créer un workflow' })).toBeInTheDocument()
  })

  describe('exemples (spec 019)', () => {
    const NAMES = [
      'Comparer des contrats',
      'Résumer les nouveautés',
      'Préparer une réponse à un client',
      'Rédiger une fiche pratique',
      'Préparer une réunion',
    ]
    const createWorkflow = async () => {
      await userEvent.click(await screen.findByRole('button', { name: 'Créer' }))
      await userEvent.click(button(/^Workflow/))
    }
    const use = (name: string) => button(`Utiliser cet exemple : ${name}`)
    const heading = (name: string) => screen.getByRole('heading', { level: 1, name })
    const titles = () =>
      screen.getAllByRole('heading', { level: 3 }).map((title) => title.textContent)
    const nameField = () => screen.getByRole('textbox', { name: 'Nom' })

    it.each([
      ['Propriétaire', AS_OWNER],
      ['Admin', AS_ADMIN],
      ['Membre', AS_MEMBER],
    ])('un Propriétaire, un Admin et un Membre voient les mêmes exemples (AC-1) : %s', async (_, organization) => {
      show({}, organization)
      await createWorkflow()
      expect(button('Partir de zéro')).toBeInTheDocument()
      expect(titles()).toEqual(NAMES)
      for (const name of NAMES) expect(use(name)).toBeInTheDocument()
    })

    it('partir de zéro ouvre l’éditeur vide (AC-2)', async () => {
      show()
      await createWorkflow()
      await userEvent.click(button('Partir de zéro'))

      expect(heading('Nouveau workflow')).toHaveFocus()
      expect(heading('Nouveau workflow').nextElementSibling).toHaveTextContent(/^Privé$/)
      expect(nameField()).toHaveValue('')
      expect(titles()).toEqual(['Étape 1 : Chercher', 'Étape 2 : Rédiger'])
      expect(screen.queryByText(/adaptez les étapes/)).not.toBeInTheDocument()
      expect(await screen.findByRole('checkbox', { name: /Contrats/ })).not.toBeChecked()

      await userEvent.click(button('Retour aux exemples'))
      expect(heading('Créer un workflow')).toHaveFocus()
    })

    it('regarder, choisir et quitter n’envoie rien et ne demande rien ; modifié, il demande (AC-4)', async () => {
      const { fetch } = show()
      await screen.findByRole('button', { name: /^Juridique/ })
      const before = calls(fetch).length
      await createWorkflow()
      expect(calls(fetch)).toHaveLength(before)

      await userEvent.click(use('Comparer des contrats'))
      expect(await screen.findByRole('checkbox', { name: /Contrats/ })).toBeInTheDocument()
      await userEvent.click(button('Retour aux exemples'))
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
      await userEvent.click(button('Retour aux assistants'))
      expect(heading('Mes assistants')).toHaveFocus()

      await createWorkflow()
      await userEvent.click(use('Comparer des contrats'))
      await userEvent.type(nameField(), ' bis')
      await userEvent.click(button('Retour aux exemples'))
      expect(screen.getByRole('alertdialog', { name: 'Quitter sans enregistrer ?' })).toBeVisible()
      await userEvent.click(button('Quitter'))
      expect(heading('Créer un workflow')).toHaveFocus()

      // What was changed in the copy is gone, and never reached the example.
      await userEvent.click(use('Comparer des contrats'))
      expect(nameField()).toHaveValue('Comparer des contrats')
      expect(screen.getByRole('textbox', { name: /^Description/ })).toHaveValue(
        EXAMPLES[0].description,
      )

      // Nothing is asked but my lists and my bases: no model, no launch, nothing created.
      const asked = new Set(calls(fetch).map(({ method, path }) => `${method} ${path}`))
      expect([...asked].sort()).toEqual([LIST, 'GET /api/knowledge-bases', WORKFLOWS].sort())
    })

    it('choisir, revenir et rechoisir au clavier ; le titre prend le focus (AC-13)', async () => {
      show()
      const create = await screen.findByRole('button', { name: 'Créer' })
      create.focus()
      await userEvent.keyboard('{Enter}')
      await userEvent.tab()
      await userEvent.keyboard('{Enter}')
      expect(heading('Créer un workflow')).toHaveFocus()

      await userEvent.tab()
      expect(button('Décrire votre besoin')).toHaveFocus()
      await userEvent.tab()
      expect(button('Partir de zéro')).toHaveFocus()
      await userEvent.tab()
      expect(use(NAMES[0])).toHaveFocus()
      await userEvent.keyboard('{Enter}')
      expect(heading(NAMES[0])).toHaveFocus()

      await userEvent.tab({ shift: true }) // « Créer » comes after the title, the way back before it
      expect(button('Retour aux exemples')).toHaveFocus()
      await userEvent.keyboard('{Enter}')
      expect(heading('Créer un workflow')).toHaveFocus()

      await userEvent.tab()
      await userEvent.tab()
      await userEvent.tab()
      await userEvent.tab()
      expect(use(NAMES[1])).toHaveFocus()
      await userEvent.keyboard('{Enter}')
      expect(heading(NAMES[1])).toHaveFocus()
    })
  })

  it('un Invité n’a pas l’écran « Décrire votre besoin » (spec 021, AC-9)', async () => {
    const guest = { ...AS_MEMBER, role: 'guest' as const, permissions: PERMISSIONS_OF.guest }
    const { fetch } = show({}, guest)
    await screen.findByRole('heading', { name: 'Mes assistants' })
    const create = screen.queryByRole('button', { name: 'Créer' })
    if (create !== null) await userEvent.click(create)
    expect(screen.queryByRole('button', { name: /^Workflow/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Décrire votre besoin' })).not.toBeInTheDocument()
    expect(callsTo(fetch, 'GET /api/workflow-proposals/options')).toHaveLength(0)
  })

  it('sans workflows:use, « Créer » ouvre un assistant et rien n’est demandé au serveur', async () => {
    const permissions = AS_MEMBER.permissions.filter((p) => p !== 'workflows:use')
    const { fetch } = show({}, { ...AS_MEMBER, permissions })
    await userEvent.click(await screen.findByRole('button', { name: 'Créer' }))

    expect(screen.getByRole('textbox', { name: /^Nom/ })).toBeInTheDocument()
    expect(callsTo(fetch, WORKFLOWS)).toHaveLength(0)
  })

  it('« Mes assistants » les montre avec leur étiquette et ce qui attend mon accord (AC-1, AC-11)', async () => {
    vi.useFakeTimers({ now: new Date(2026, 11, 24, 14, 0), toFake: ['Date'] })
    const other = {
      ...WORKFLOW,
      id: '9f5db0c2-3b7e-4c2f-8fa1-5e6f708192a3',
      name: 'Zones de livraison',
      waiting_runs: [waiting(at(24, 13, 59), 'run-expired')], // out of time since the list was read
    }
    show({
      [WORKFLOWS]: json([{ ...WORKFLOW, waiting_runs: [waiting(at(25, 9, 12))] }, other]),
    })

    // By name, among the agents: the workflow comes first, and its sheet is shown.
    const row = await screen.findByRole('button', { name: /^Comparer des contrats Workflow/ })
    expect(row).toHaveAttribute('aria-current', 'true')
    expect(row).toHaveTextContent("Attend votre accord, jusqu'à demain 9 h 12")
    expect(workflowSheet()).toHaveTextContent("jusqu'à demain 9 h 12 (étape 3)")
    expect(within(workflowSheet()).getByRole('button', { name: 'Lancer' })).toBeInTheDocument()
    expect(button(/^Zones de livraison Workflow/)).not.toHaveTextContent('Attend votre accord')

    await userEvent.click(button('Partagés avec moi'))
    expect(screen.queryByRole('button', { name: /^Comparer/ })).not.toBeInTheDocument()
  })

  it('un workflow reçu n’est pas dans « Mes assistants » (spec 020, FR-4)', async () => {
    const id = '9f5db0c2-3b7e-4c2f-8fa1-5e6f708192a3'
    const received = { ...RECEIVED_WORKFLOW, id, name: 'Zones de livraison' }
    show({ [WORKFLOWS]: json([WORKFLOW, received]) })

    expect(await screen.findByRole('button', { name: /^Comparer des contrats Workflow/ })).toBeVisible()
    expect(screen.queryByText('Zones de livraison')).not.toBeInTheDocument()
  })

  it.each([
    ['la liste', () => button('Répondre à « Comparer des contrats »')],
    ['la fiche', () => within(workflowSheet()).getByRole('button', { name: 'Répondre' })],
  ])('une attente se rouvre depuis %s (FR-18, AC-11)', async (_, answer) => {
    const run = { ...waitingRun(), steps: [] }
    const soon = new Date(Date.now() + 3_600_000).toISOString()
    const { fetch } = show({
      [WORKFLOWS]: [json([{ ...WORKFLOW, waiting_runs: [waiting(soon, RUN)] }]), json([WORKFLOW])],
      [READ_RUN]: json(run),
    })
    await screen.findByRole('button', { name: /^Comparer des contrats Workflow/ })
    await userEvent.click(answer())
    expect(await screen.findByRole('heading', { name: 'Documents à approuver' })).toHaveFocus()

    // Back: the list is read again, and nothing was asked.
    await userEvent.click(button('Retour aux assistants'))
    expect(screen.getByRole('heading', { name: 'Mes assistants' })).toHaveFocus()
    expect(await screen.findByRole('button', { name: /^Comparer/ })).toBeInTheDocument()
    expect(callsTo(fetch, WORKFLOWS)).toHaveLength(2)
  })

  /** What each way out of a run leaves in the list, once back: an old wait, or none. */
  const back = async (before: WaitingRun[], after: WaitingRun[], routes: Routes) => {
    const { fetch } = show({
      [WORKFLOWS]: [
        json([{ ...WORKFLOW, waiting_runs: before }]),
        json([{ ...WORKFLOW, waiting_runs: after }]),
      ],
      [READ_RUN]: json(waitingRun()),
      [`GET /api/workflows/${WORKFLOW.id}/launch`]: json({ ...LAUNCH_PREVIEW, questions: [] }),
      [`GET /api/workflows/${WORKFLOW.id}/models`]: json({ ...USABLE_DEFAULT_ONLY, models: [PRICED_GEMINI] }),
      ...routes,
    })
    await screen.findByRole('button', { name: /^Comparer des contrats Workflow/ })
    return async () => {
      await userEvent.click(button('Retour aux assistants'))
      await screen.findByRole('button', { name: /^Comparer des contrats Workflow/ })
      await waitFor(() => expect(callsTo(fetch, WORKFLOWS)).toHaveLength(2))
    }
  }
  const answerIt = 'Répondre à « Comparer des contrats »'
  const inOneHour = () => waiting(new Date(Date.now() + 3_600_000).toISOString(), RUN)

  it('quittée en plein travail : le focus va au titre de la liste, pas à l’arrivée (AC-25)', async () => {
    const stream = controlledStream()
    await back([inOneHour()], [], { [APPROVE_RUN]: stream.handler })
    // The section was only chosen in the menu, which keeps the focus.
    expect(screen.getByRole('heading', { name: 'Mes assistants' })).not.toHaveFocus()

    await userEvent.click(button(answerIt))
    await userEvent.click(await screen.findByRole('button', { name: 'Approuver' }))
    stream.push(RUN_STARTED + reading(1, 2))
    await screen.findByText('1 document lu sur 2')
    await userEvent.click(button('Retour aux assistants'))
    await userEvent.click(button('Arrêter et quitter'))
    expect(screen.getByRole('heading', { name: 'Mes assistants' })).toHaveFocus()
  })

  it('refusée : au retour, l’attente n’est plus dans la liste', async () => {
    const goBack = await back([inOneHour()], [], { [REFUSE_RUN]: noContent() })
    await userEvent.click(button(answerIt))
    await userEvent.click(await screen.findByRole('button', { name: 'Refuser' }))
    await screen.findByText(/Vous avez refusé/)

    await goBack()
    await waitFor(() => expect(screen.queryByText(/Attend votre accord/)).not.toBeInTheDocument())
  })

  it('approuvée, puis arrêtée : au retour, l’attente n’est plus dans la liste', async () => {
    const stream = controlledStream()
    const goBack = await back([inOneHour()], [], {
      [APPROVE_RUN]: stream.handler,
      [STOP_RUN]: noContent(),
    })
    await userEvent.click(button(answerIt))
    await userEvent.click(await screen.findByRole('button', { name: 'Approuver' }))
    stream.push(RUN_STARTED + reading(1, 2))
    await userEvent.click(await screen.findByRole('button', { name: 'Arrêter' }))
    await screen.findByText(/Aucun résultat n'a été rédigé/)

    await goBack()
    await waitFor(() => expect(screen.queryByText(/Attend votre accord/)).not.toBeInTheDocument())
  })

  it('approuvée, puis terminée : au retour, l’attente n’est plus dans la liste', async () => {
    const goBack = await back([inOneHour()], [], { [APPROVE_RUN]: sse(RUN_STARTED + finalEvent()) })
    await userEvent.click(button(answerIt))
    await userEvent.click(await screen.findByRole('button', { name: 'Approuver' }))
    await screen.findByRole('heading', { name: 'Résultat' })

    await goBack()
    await waitFor(() => expect(screen.queryByText(/Attend votre accord/)).not.toBeInTheDocument())
  })

  it('lancée, puis mise en attente : au retour, la nouvelle attente est dans la liste', async () => {
    const goBack = await back([], [inOneHour()], {
      [`POST /api/workflows/${WORKFLOW.id}/runs`]: sse(RUN_STARTED + approvalEvent()),
    })
    expect(screen.queryByText(/Attend votre accord/)).not.toBeInTheDocument()
    await userEvent.click(within(workflowSheet()).getByRole('button', { name: 'Lancer' }))
    await userEvent.click(await screen.findByRole('button', { name: /^Lancer \(/ }))
    await screen.findByRole('heading', { name: 'Documents à approuver' })

    await goBack()
    expect(await screen.findByRole('button', { name: answerIt })).toBeInTheDocument()
  })

  it('aucun assistant ni workflow : dit à quoi sert un workflow', async () => {
    show({ [LIST]: json([]) })
    expect(
      await screen.findByRole('heading', { name: "Vous n'avez pas encore d'assistant" }),
    ).toBeInTheDocument()
    await userEvent.click(button('Créer'))
    expect(button(/^Workflow Il refait la même tâche/)).toBeInTheDocument()
  })

  it('une erreur des workflows ne cache pas les assistants, et se réessaie', async () => {
    show({ [WORKFLOWS]: [apiError(500, 'internal_error'), json([WORKFLOW])] })

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Vos workflows n'ont pas pu être chargés.",
    )
    expect(button(/^Juridique/)).toBeInTheDocument()
    await userEvent.click(button('Réessayer'))
    expect(await screen.findByRole('button', { name: /^Comparer/ })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('la suppression est confirmée, et annonce la fin des attentes (FR-32)', async () => {
    const soon = new Date(Date.now() + 3_600_000).toISOString()
    const { fetch } = show({
      [LIST]: json([]),
      [WORKFLOWS]: [
        json([{ ...WORKFLOW, waiting_runs: [waiting(soon), waiting(soon, 'run-2')] }]),
        json([]),
      ],
      [DELETE_WORKFLOW]: [apiError(500, 'internal_error'), noContent()],
    })

    await userEvent.click(await screen.findByRole('button', { name: 'Supprimer le workflow' }))
    const dialog = screen.getByRole('alertdialog', { name: 'Supprimer « Comparer des contrats » ?' })
    expect(dialog).toHaveTextContent(
      "Des exécutions de ce workflow peuvent s'arrêter. Les 2 exécutions qui attendent votre accord s'arrêteront",
    )
    expect(callsTo(fetch, DELETE_WORKFLOW)).toHaveLength(0)

    await userEvent.click(within(dialog).getByRole('button', { name: 'Supprimer' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Une erreur est survenue.')
    expect(button(/^Comparer/)).toBeInTheDocument()

    await userEvent.click(within(dialog).getByRole('button', { name: 'Supprimer' }))
    expect(await screen.findByText('« Comparer des contrats » est supprimé.')).toHaveFocus()
    expect(screen.queryByRole('button', { name: /^Comparer/ })).not.toBeInTheDocument()
  })

  it('un nom piégé reste du texte brut', async () => {
    show({ [WORKFLOWS]: json([{ ...WORKFLOW, name: HOSTILE_NAME, description: HOSTILE_NAME }]) })
    expect(await screen.findAllByText(HOSTILE_NAME)).not.toHaveLength(0)
    expect(document.querySelector('script, img, a[href]')).toBeNull()
  })

  it('supprimer le mien : la même phrase, sans dire si des exécutions existent (FR-9)', async () => {
    show({ [WORKFLOWS]: json([WORKFLOW]) })
    await userEvent.click(await screen.findByRole('button', { name: 'Supprimer le workflow' }))
    expect(screen.getByRole('alertdialog')).toHaveTextContent(
      "Des exécutions de ce workflow peuvent s'arrêter. C'est définitif.",
    )
  })

  describe('reçus : « Partagés avec moi » (spec 020, FR-5)', () => {
    const openReceived = async (workflow: WorkflowSummary, routes: Routes = {}) => {
      const lists = { [LIST]: json([MINE, SUPPORT]), [WORKFLOWS]: json([workflow]) }
      const shown = show({ ...lists, ...routes })
      await screen.findByRole('button', { name: /^Juridique/ })
      await userEvent.click(button('Partagés avec moi'))
      await userEvent.click(button(/^Comparer des contrats Workflow/))
      return shown
    }

    it('montre propriétaire, étapes, questions et accès ; ni « Modifier » ni « Supprimer »', async () => {
      // Even if the server gave more than it should (AC-3).
      const leaking = {
        ...RECEIVED_WORKFLOW,
        steps: RECEIVED_WORKFLOW.steps.map((step) => ({ ...step, instructions: 'CANARI' })),
        knowledge_bases: [{ id: LOST_BASE_ID, name: 'CANARI RH' }],
        shares: [{ user_id: 'u-frank', name: 'CANARI Frank', email: 'frank@acme.test' }],
      }
      await openReceived(leaking)

      expect(button(/^Support produit/)).toBeInTheDocument()
      const shown = within(workflowSheet())
      expect(shown.getAllByRole('definition').map((fact) => fact.textContent)).toEqual([
        'Carole',
        '1 base sur 2',
      ])
      const steps = within(shown.getByRole('list', { name: 'Étapes' })).getAllByRole('listitem')
      expect(steps).toHaveLength(5)
      expect(steps[1]).toHaveTextContent('Chercher : Trouver les contrats')
      const questions = shown.getByRole('list', { name: 'Questions au lancement' })
      expect(questions).toHaveTextContent('Type de contrat')
      expect(questions).toHaveTextContent('Points à comparer')
      expect(workflowSheet()).toHaveTextContent("Vous n'avez pas accès à 1 des 2 bases de ce workflow.")

      for (const action of [/Modifier/, /Supprimer/, /Partage/]) {
        expect(shown.queryByRole('button', { name: action })).not.toBeInTheDocument()
      }
      expect(shown.getByRole('button', { name: 'Lancer' })).toBeInTheDocument()
      expect(workflowSheet()).not.toHaveTextContent(/administrateurs|partagé avec/i)
      expect(document.body).not.toHaveTextContent('CANARI')
    })

    it('sans propriétaire : le dit, et reste à lancer (FR-17)', async () => {
      await openReceived({ ...RECEIVED_WORKFLOW, owner_name: null })
      expect(workflowSheet()).toHaveTextContent('Sans propriétaire')
      expect(within(workflowSheet()).getByRole('button', { name: 'Lancer' })).toBeInTheDocument()
    })

    it.each([
      ['Carole', 'Contactez Carole, propriétaire du workflow, pour demander un accès.'],
      [null, "Ce workflow n'a plus de propriétaire. Contactez un administrateur"],
    ])('aucune base accessible, propriétaire %s : qui contacter, sans « Lancer » (FR-8)', async (owner_name, advice) => {
      await openReceived({ ...RECEIVED_WORKFLOW, owner_name, readable_knowledge_bases: 0 })
      expect(workflowSheet()).toHaveTextContent(
        `Vous n'avez accès à aucune des bases de ce workflow. ${advice}`,
      )
      expect(workflowSheet()).toHaveTextContent('Aucune base accessible')
      expect(workflowSheet()).not.toHaveTextContent(/choisissez d'autres bases/)
      expect(
        within(workflowSheet()).queryByRole('button', { name: 'Lancer' }),
      ).not.toBeInTheDocument()
    })

    it("cherche dans l'agenda : aucune base à demander, et se lance (spec 029)", async () => {
      await openReceived({
        ...RECEIVED_WORKFLOW,
        source: 'calendar',
        readable_knowledge_bases: 0,
        total_knowledge_bases: 0,
      })
      expect(workflowSheet()).toHaveTextContent('votre agenda')
      expect(workflowSheet()).not.toHaveTextContent(/aucune (des )?base/i)
      expect(within(workflowSheet()).getByRole('button', { name: 'Lancer' })).toBeInTheDocument()
    })

    it('se lance depuis la fiche, sans jamais mener à l’éditeur', async () => {
      await openReceived(RECEIVED_WORKFLOW, {
        [`GET /api/workflows/${WORKFLOW.id}/launch`]: json({ ...LAUNCH_PREVIEW, questions: [] }),
        [`GET /api/workflows/${WORKFLOW.id}/models`]: json({ ...USABLE_DEFAULT_ONLY, models: [PRICED_GEMINI] }),
      })
      await userEvent.click(within(workflowSheet()).getByRole('button', { name: 'Lancer' }))
      expect(await screen.findByRole('button', { name: /^Lancer \(/ })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /Modifier/ })).not.toBeInTheDocument()
    })
  })
})
