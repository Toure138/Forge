import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { PLUGGABLE } from './test/toolServers'
import App from './App'
import type { KnowledgeBaseSummary, MyInvitation, OrganizationSummary } from './lib/api'
import { setCsrfToken } from './lib/api'
import { controlledStream, ev } from './test/analysis'
import {
  type FetchCall,
  type Handler,
  apiError,
  callsTo,
  json,
  jsonResponse,
  mockFetch,
  noContent,
  sse,
} from './test/fetch'
import {
  AGENT_JURIDIQUE,
  DRIVE_CONNECTED,
  DRIVE_GUEST,
  DRIVE_NOT_CONNECTED,
  JURIDIQUE_DETAIL,
  MEMBERS,
  MY_SPENDING,
  OPUS_MODEL,
  PERMISSIONS_OF,
  SPENDING,
  USABLE_DEFAULT_ONLY,
  WORKFLOW,
} from './test/fixtures'
import { APPROVE_RUN, READ_RUN, RUN, RUN_STARTED, waitingRun } from './test/workflowRun'

const ORGANIZATION_MODELS = {
  models: [{ ...OPUS_MODEL, allowed: true, is_default: true, confidential: false }],
  providers: [{ provider: 'anthropic', configured: true }],
  default_model_id: OPUS_MODEL.id,
  ranks: { fast: null, balanced: null, strong: null },
}

const SESSION = {
  user: { id: 'u-bob', email: 'bob@acme.test', name: 'Bob Martin', picture_url: null },
  csrf_token: 'csrf-bob',
  support_operator: false,
}
const ACME: OrganizationSummary = { id: 'org-acme', name: 'Acme', role: 'admin', deletion: null }
const GLOBEX: OrganizationSummary = { id: 'org-globex', name: 'Globex', role: 'member', deletion: null }
const CONTRATS: KnowledgeBaseSummary = {
  id: 'kb-contrats',
  name: 'Contrats',
  level: 'standard',
  my_role: 'owner',
  document_count: 3,
}
const INVITATION: MyInvitation = {
  id: 'inv-initech',
  organization_id: 'org-initech',
  organization_name: 'Initech',
  role: 'member',
  invited_by_name: 'Ivan',
  expires_at: '2026-12-01T10:00:00Z',
}

/** An organization that has said nothing yet of mail nor of the copilot. */
const SETTINGS = { result_export_enabled: true, result_files_enabled: true, public_data: true, mail_access: 'off', calendar_access: 'off', mail_sending: 'off', copilot_access: 'off', support_available: false, forge_home: false }

const NO_ACTIVITY = { running: null, unseen: [], waiting: [], runs: [], regular: [] }

/** A signed-in backend: `organizations` with their roles, `GET /organization` by header. */
function backend(
  organizations: OrganizationSummary[],
  extra: Record<string, Handler | Handler[]> = {},
  invitations: MyInvitation[] = [],
) {
  const active = (call: FetchCall) => {
    const org = organizations.find((o) => o.id === call.headers.get('X-Organization-Id'))
    if (org === undefined) return jsonResponse({ code: 'organization_not_found', message: '' }, 404)
    return jsonResponse({ ...SETTINGS, ...org, permissions: PERMISSIONS_OF[org.role] })
  }
  return mockFetch({
    'GET /api/auth/session': json(SESSION),
    'GET /api/organizations': json(organizations),
    'GET /api/organization': active,
    'GET /api/invitations/mine': json(invitations),
    'GET /api/organization/mail-sending': json({ mode: 'off', domain: null, batch_limit: 30, person_limit: 50, organization_limit: 200 }),
    'GET /api/organization/public-data': json({ enabled: true }),
    'GET /api/organization/web': json({ enabled: false, only_listed: false, sites: [], available: true }),
    'GET /api/organization/members': json(MEMBERS),
    'GET /api/organization/invitations': json([]),
    'GET /api/organization/audit': json({ items: [], next_before_id: null }),
    'POST /api/auth/logout': noContent(),
    'GET /api/configured-agents': json([]),
    'GET /api/workflows': json([]),
    'GET /api/activity': json(NO_ACTIVITY),
    'GET /api/applications': json({ applications: [{ key: 'files', state: 'ready', account: null, fix: null, server_id: null, server_name: null, server_host: null }], planned: null }),
    'GET /api/agents': json([{ name: 'assistant', description: 'General assistant' }]),
    'POST /api/conversations/list': json({ entries: [], next: null, retention_days: 365, deletable_count: 0 }),
    'GET /api/tool-servers/manage': json({ available: false, allowed_hosts: [], max_servers: 10, servers: [] }),
    'GET /api/tool-servers': json({ available: false, servers: [] }),
    'GET /api/data-sources': json({ sources: [] }),
    'GET /api/data-sources/manage': json({ available: false, hosts: [], max_sources: 10, sources: [] }),
    'GET /api/agents/assistant/models': json(USABLE_DEFAULT_ONLY),
    'GET /api/organization/models': json(ORGANIZATION_MODELS),
    'GET /api/organization/spending/me': json(MY_SPENDING),
    'GET /api/organization/spending': json(SPENDING),
    'GET /api/knowledge-bases': json([CONTRATS]),
    'GET /api/knowledge-bases/administration': json([]),
    // `drive:connect` from Member up, in at least one organization (spec 006, FR-1).
    'GET /api/drive/connection': json(
      organizations.some((o) => o.role !== 'guest') ? DRIVE_NOT_CONNECTED : DRIVE_GUEST,
    ),
    // Spec 022: my authorization to send results to Google, shown in « Mon Drive ».
    'GET /api/drive/export-connection': json({ status: 'none', google_email: null }),
    'GET /api/drive/mail-connection': json({ status: 'none', google_email: null, can_connect: false, available: false }),
    'GET /api/drive/calendar-connection': json({ status: 'none', google_email: null, can_connect: false, available: false }),
    'GET /api/drive/mail-sending-connection': json({ status: 'none', google_email: null, can_connect: false, available: false }),
    ...extra,
  })
}

/** « Réglages » is folded at first (spec 050). */
const openSettings = () => {
  const button = screen.getByRole('button', { name: 'Réglages' })
  if (button.getAttribute('aria-expanded') === 'false') fireEvent.click(button)
}
const settingsTab = (name: string) => {
  openSettings()
  return screen.getByRole('tab', { name })
}
const findSettingsTab = async (name: string) => {
  await screen.findByRole('button', { name: 'Réglages' })
  openSettings()
  return screen.findByRole('tab', { name })
}
const tabNames = () => {
  openSettings()
  return screen.queryAllByRole('tab').map((t) => t.textContent)
}

beforeEach(() => {
  localStorage.clear()
  window.history.replaceState(null, '', '/')
})
afterEach(() => {
  setCsrfToken(null)
  localStorage.removeItem('forge.activity')
  vi.restoreAllMocks()
})

describe('App', () => {
  it('shows only the login page to visitors', async () => {
    mockFetch({ 'GET /api/auth/session': apiError(401, 'not_authenticated') })
    render(<App />)

    expect(await screen.findByRole('link', { name: 'Se connecter avec Google' })).toBeInTheDocument()
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByText('Votre session a pris fin, reconnectez-vous.')).not.toBeInTheDocument()
  })

  it('user without organization sees the no-organization screen', async () => {
    backend([], {}, [INVITATION])
    render(<App />)

    expect(
      await screen.findByRole('heading', { name: "Vous n'êtes membre d'aucune organisation" }),
    ).toBeInTheDocument()
    expect(await screen.findByRole('listitem', { name: /Initech/ })).toBeInTheDocument()
    expect(screen.getByLabelText("Nom de l'organisation")).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Déconnexion' })).toBeInTheDocument()
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Organisation' })).not.toBeInTheDocument()
  })

  it('enters the organization just created', async () => {
    const created: OrganizationSummary = { id: 'org-new', name: 'Initech', role: 'owner', deletion: null }
    const spy = backend([], {
      'GET /api/organizations': [json([]), json([created])],
      'POST /api/organizations': json(created, 201),
      'GET /api/organization': json({ ...created, permissions: PERMISSIONS_OF.owner }),
    })
    render(<App />)

    await userEvent.type(await screen.findByLabelText("Nom de l'organisation"), 'Initech')
    await userEvent.click(screen.getByRole('button', { name: "Créer l'organisation" }))

    expect(await screen.findByRole('heading', { level: 1, name: 'Initech' })).toBeInTheDocument()
    expect(callsTo(spy, 'POST /api/organizations')[0].headers.get('X-CSRF-Token')).toBe('csrf-bob')
  })

  it('switching organization updates name and role-dependent screens', async () => {
    backend([ACME, GLOBEX])
    render(<App />)

    expect(await screen.findByRole('heading', { level: 1, name: 'Acme' })).toBeInTheDocument()
    expect(screen.getByText('Bob Martin')).toBeInTheDocument()
    expect(tabNames()).toEqual([
      'Nouvelle discussion',
      'Mes assistants',
      'Mes fichiers',
      'Applications',
      'Historique',
      'Mon Drive',
      'Dépenses',
      'Membres',
      'Connecteurs',
      'Bases de données',
      'Journal',
      'Modèles',
      'Organisation',
    ])
    await userEvent.click(settingsTab('Membres'))
    expect(await screen.findByRole('table', { name: 'Membres' })).toBeInTheDocument()

    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Organisation' }),
      'Globex (Membre)',
    )

    expect(await screen.findByRole('heading', { level: 1, name: 'Globex' })).toBeInTheDocument()
    expect(tabNames()).toEqual([
      'Nouvelle discussion',
      'Mes assistants',
      'Mes fichiers',
      'Applications',
      'Historique',
      'Mon Drive',
      'Dépenses',
      'Organisation',
    ])
    expect(screen.getByRole('tab', { name: 'Nouvelle discussion' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByRole('table', { name: 'Membres' })).not.toBeInTheDocument()
    expect(localStorage.getItem('forge.activeOrganizationId')).toBe('org-globex')
  })

  const ALL_TABS = [
    'Nouvelle discussion',
    'Mes assistants',
    'Mes fichiers',
    'Applications',
    'Historique',
    'Mon Drive',
    'Dépenses',
    'Membres',
    'Connecteurs',
    'Bases de données',
    'Journal',
    'Modèles',
    'Organisation',
  ]
  it.each([
    [
      'member',
      ['Nouvelle discussion', 'Mes assistants', 'Mes fichiers', 'Applications', 'Historique', 'Mon Drive', 'Dépenses', 'Organisation'],
    ],
    ['guest', ['Nouvelle discussion', 'Historique', 'Dépenses', 'Organisation']],
    ['admin', ALL_TABS],
    ['owner', ALL_TABS],
  ] as const)('management tabs follow permissions [%s]', async (role, tabs) => {
    backend([{ ...ACME, role }])
    render(<App />)

    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    expect(tabNames()).toEqual(tabs)
  })

  // Spec 013 (FR-17): everyone sees their own spending, Guests included.
  // Spec 042 (FR-18): once the organization allows the copilot, and never for a Guest.
  it.each([
    ['member', 'standard', true],
    ['member', 'off', false],
    ['guest', 'standard', false],
  ] as const)('« Mes navigateurs » : %s, copilote %s', async (role, copilot_access, isShown) => {
    const organization = { ...ACME, role, copilot_access }
    backend([organization], { 'GET /api/copilot/links': json([]) })
    render(<App />)
    await screen.findByRole('tab', { name: 'Nouvelle discussion' })
    openSettings()
    const tab = screen.queryByRole('tab', { name: 'Mes navigateurs' })
    expect(tab !== null).toBe(isShown)
    if (tab === null) return
    await userEvent.click(tab)
    expect(await screen.findByText('Aucun navigateur relié')).toBeVisible()
  })

  it('« Dépenses » ouvre ma dépense, et suit spending:read_own', async () => {
    const without = PERMISSIONS_OF.member.filter((p) => p !== 'spending:read_own')
    backend([{ ...ACME, role: 'guest' }, GLOBEX], {
      'GET /api/organization': [
        json({ ...ACME, role: 'guest', permissions: PERMISSIONS_OF.guest }),
        json({ ...GLOBEX, permissions: without }),
      ],
    })
    render(<App />)
    await userEvent.click(await findSettingsTab('Dépenses'))
    expect(screen.getByRole('tabpanel', { name: 'Dépenses' })).toBeInTheDocument()
    // The screen has its own header: one title only.
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Dépenses')
    expect(await screen.findByText('Votre limite se renouvelle le 1er janvier.')).toBeVisible()

    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Organisation' }),
      'Globex (Membre)',
    )
    expect(await screen.findByRole('heading', { level: 1, name: 'Globex' })).toBeInTheDocument()
    openSettings()
    expect(screen.queryByRole('tab', { name: 'Dépenses' })).not.toBeInTheDocument()
  })

  it('onglet Modèles avec models:manage, absent sans', async () => {
    // Bob, Admin of Acme, then Carole's view (Member of Globex): permissions, never roles.
    const spy = backend([ACME, GLOBEX])
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })

    await userEvent.click(settingsTab('Modèles'))

    expect(
      await screen.findByRole('table', { name: 'Catalogue des modèles' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('tabpanel', { name: 'Modèles' })).toBeInTheDocument()
    const [models] = callsTo(spy, 'GET /api/organization/models')
    expect(models.headers.get('X-Organization-Id')).toBe('org-acme')

    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Organisation' }),
      'Globex (Membre)',
    )

    expect(await screen.findByRole('heading', { level: 1, name: 'Globex' })).toBeInTheDocument()
    openSettings()
    expect(screen.queryByRole('tab', { name: 'Modèles' })).not.toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'Catalogue des modèles' })).not.toBeInTheDocument()
    expect(callsTo(spy, 'GET /api/organization/models')).toHaveLength(1)
  })

  // Spec 009, T023.
  const JURIDIQUE = { ...AGENT_JURIDIQUE, is_owner: true, readable_knowledge_bases: 2 }

  it('« Assistants » suit configured_agents:create, jamais le rôle', async () => {
    const withoutCreation = PERMISSIONS_OF.admin.filter((p) => p !== 'configured_agents:create')
    backend([ACME], {
      'GET /api/organization': json({ ...ACME, permissions: withoutCreation }),
    })
    render(<App />)

    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    expect(screen.queryByRole('tab', { name: 'Mes assistants' })).not.toBeInTheDocument()
    expect(settingsTab('Membres')).toBeInTheDocument()
  })

  it('après une suppression, la liste du chat est à jour quand on y revient', async () => {
    const path = `/api/configured-agents/${JURIDIQUE.id}`
    let agents = [JURIDIQUE]
    backend([ACME], {
      'GET /api/configured-agents': () => jsonResponse(agents),
      [`GET ${path}`]: json(JURIDIQUE_DETAIL),
      [`GET ${path}/models`]: json(USABLE_DEFAULT_ONLY),
      'GET /api/agents/rag/models': json(USABLE_DEFAULT_ONLY),
      [`DELETE ${path}`]: () => {
        agents = []
        return new Response(null, { status: 204 })
      },
    })
    render(<App />)
    expect(await screen.findByRole('option', { name: /^Juridique/ })).toBeInTheDocument()

    await userEvent.click(screen.getByRole('tab', { name: 'Mes assistants' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Modifier' }))
    await userEvent.click(await screen.findByRole('button', { name: "Supprimer l'assistant" }))
    await userEvent.click(screen.getByRole('button', { name: 'Supprimer' }))
    await screen.findByText('« Juridique » est supprimé.')

    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))
    expect(await screen.findByRole('option', { name: 'Assistant' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /^Juridique/ })).not.toBeInTheDocument()
  })

  it('« Discuter » ouvre le chat sur cet assistant', async () => {
    backend([ACME], {
      'GET /api/configured-agents': json([JURIDIQUE]),
      [`GET /api/configured-agents/${JURIDIQUE.id}/models`]: json(USABLE_DEFAULT_ONLY),
    })
    render(<App />)
    await userEvent.click(await screen.findByRole('tab', { name: 'Mes assistants' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Discuter' }))

    expect(await screen.findByRole('combobox', { name: 'Assistant' })).toHaveValue(JURIDIQUE.id)
    expect(screen.getByRole('tab', { name: 'Nouvelle discussion' })).toHaveFocus()
  })

  it('« Forge » s’ouvre en premier si la plateforme le dit, et sa carte mène à un écran (spec 040)', async () => {
    const screens = json({
      mode: 'direct', agent: 'assistant', rule: 'no_document', mode_by: 'automatic',
      model: OPUS_MODEL, model_by: 'automatic', max_cost_usd: 0.01, cost_of: 'call',
      suggested: null, needs_bases: false,
      action: { kind: 'open_screen', allowed: true, screen: 'spending', candidates: [] },
    })
    backend([ACME], {
      'GET /api/organization': json({
        ...SETTINGS, ...ACME, permissions: PERMISSIONS_OF.admin, forge_home: true,
      }),
      'POST /api/choices': screens,
      'POST /api/forge/actions': json({ thread_id: '6f1c1a52-8a52-4f55-9a3e-7f1f6b1d2c11' }, 201),
    })
    render(<App />)
    expect(await screen.findByRole('combobox', { name: 'Assistant' })).toHaveDisplayValue('Forge')
    await userEvent.type(screen.getByLabelText('Message'), 'Combien ai-je dépensé ?{Enter}')
    await userEvent.click(await screen.findByRole('button', { name: "Ouvrir l'écran" }))
    expect(await screen.findByRole('tab', { name: 'Dépenses', selected: true })).toHaveFocus()
  })

  // Spec 059 (AC-9).
  it('une mission au travail est repérée ; finie sans moi, elle est dite sur tout écran', async () => {
    const conversation = { id: 'c1', title: 'Contrats', agent: { kind: 'mission', name: null }, last_message_at: '2026-12-29T10:00:00Z' }
    const mission = { mission_id: 'm1', conversation_id: 'c1', request: 'Compare' }
    const spy = backend([ACME], {
      'POST /api/conversations/list': json({ entries: [conversation], next: null, retention_days: 365, deletable_count: 1 }),
      'GET /api/activity': [
        json({ ...NO_ACTIVITY, running: { ...mission, asks: false } }),
        json({ ...NO_ACTIVITY, unseen: [{ ...mission, completed: true }] }),
        json(NO_ACTIVITY),
      ],
      'POST /api/missions/m1/seen': noContent(),
      'GET /api/conversations/c1': apiError(404, 'conversation_not_found'),
    })
    render(<App />)
    expect(await screen.findByRole('button', { name: /^Contrats\s*, mission en cours$/ })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('tab', { name: 'Mes assistants' }))
    expect(await screen.findByText('Votre mission est terminée')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Contrats' })).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Voir' }))
    await waitFor(() => expect(callsTo(spy, 'POST /api/missions/m1/seen')).toHaveLength(1))
    expect(callsTo(spy, 'GET /api/conversations/c1')).toHaveLength(1)
  })

  it('le panneau remplace le bandeau, et mène à la discussion (spec 064, AC-3)', async () => {
    const over = { mission_id: 'm1', conversation_id: 'c1', request: 'Compare', completed: true }
    let unseen = [over]
    const spy = backend([ACME], {
      'GET /api/activity': () => jsonResponse({ ...NO_ACTIVITY, unseen }),
      'POST /api/missions/m1/seen': () => {
        unseen = []
        return new Response(null, { status: 204 })
      },
      'GET /api/conversations/c1': apiError(404, 'conversation_not_found'),
    })
    render(<App />)
    expect(await screen.findByText('Votre mission est terminée')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Activité' }))
    expect(screen.queryByText('Votre mission est terminée')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /Résultat prêt/ }))
    await waitFor(() => expect(callsTo(spy, 'GET /api/conversations/c1')).toHaveLength(1))
    await waitFor(() => expect(callsTo(spy, 'POST /api/missions/m1/seen')).toHaveLength(1))
  })

  it('changer d’onglet demande avant de perdre un assistant non enregistré', async () => {
    backend([ACME])
    render(<App />)
    await userEvent.click(await screen.findByRole('tab', { name: 'Mes assistants' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Créer' }))
    await userEvent.click(screen.getByRole('button', { name: /^Assistant simple/ }))
    await userEvent.type(screen.getByRole('textbox', { name: /^Nom/ }), 'Accueil')

    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))

    expect(screen.queryByText(/dépôts/)).not.toBeInTheDocument()
    const dialog = screen.getByRole('alertdialog', { name: 'Quitter sans enregistrer ?' })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Rester' }))
    expect(screen.getByRole('tab', { name: 'Mes assistants' })).toHaveFocus()
    expect(screen.getByRole('textbox', { name: /^Nom/ })).toHaveValue('Accueil')
  })

  it('changer d’onglet pendant une exécution : dit qu’elle sera arrêtée ; en attente, rien ne retient', async () => {
    const stream = controlledStream()
    const deadline = new Date(Date.now() + 3_600_000).toISOString()
    const spy = backend([ACME], {
      'GET /api/workflows': json([
        { ...WORKFLOW, waiting_runs: [{ run_id: RUN, step_index: 2, deadline }] },
      ]),
      [READ_RUN]: json(waitingRun()),
      [APPROVE_RUN]: stream.handler,
    })
    render(<App />)
    const openRun = async () => {
      await userEvent.click(await screen.findByRole('tab', { name: 'Mes assistants' }))
      await userEvent.click(await screen.findByRole('button', { name: /^Répondre à/ }))
      await screen.findByRole('heading', { name: 'Documents à approuver' })
    }
    await openRun()
    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Nouvelle discussion' })).toHaveAttribute('aria-selected', 'true')

    await openRun()
    await userEvent.click(screen.getByRole('button', { name: 'Approuver' }))
    stream.push(RUN_STARTED)
    await screen.findByRole('region', { name: 'Exécution en cours' })
    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))

    const dialog = screen.getByRole('alertdialog', { name: "Quitter et arrêter l'exécution ?" })
    expect(dialog).toHaveAccessibleDescription(/L'exécution sera arrêtée/)
    expect(callsTo(spy, APPROVE_RUN)[0].signal?.aborted).toBe(false)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Arrêter et quitter' }))
    expect(screen.getByRole('tab', { name: 'Nouvelle discussion' })).toHaveAttribute('aria-selected', 'true')
    expect(callsTo(spy, APPROVE_RUN)[0].signal?.aborted).toBe(true)
  })

  it('onglet Bases de connaissances avec knowledge_bases:use, absent pour un Invité', async () => {
    // Carole, Member of Acme (`knowledge_bases:use`), then Dave's view (Guest of Globex).
    const spy = backend([{ ...ACME, role: 'member' }, { ...GLOBEX, role: 'guest' }])
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })

    await userEvent.click(screen.getByRole('tab', { name: 'Mes fichiers' }))

    expect(
      await screen.findByRole('tabpanel', { name: 'Mes fichiers' }),
    ).toBeInTheDocument()
    expect(await screen.findByRole('row', { name: /Contrats/ })).toBeInTheDocument()
    const [list] = callsTo(spy, 'GET /api/knowledge-bases')
    expect(list.headers.get('X-Organization-Id')).toBe('org-acme')
    // A Member does not administer the bases of the organization.
    expect(callsTo(spy, 'GET /api/knowledge-bases/administration')).toHaveLength(0)

    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Organisation' }),
      'Globex (Invité)',
    )

    expect(await screen.findByRole('heading', { level: 1, name: 'Globex' })).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Mes fichiers' })).not.toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'Mes bases' })).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Nouvelle discussion' })).toHaveAttribute('aria-selected', 'true')
    expect(callsTo(spy, 'GET /api/knowledge-bases')).toHaveLength(1)
  })

  it("changement d'onglet pendant un dépôt : confirmation, Rester garde la base, Quitter change d'onglet", async () => {
    // T083: leaving the Knowledge bases tab unmounts the base and cancels its transfers.
    const upload = 'POST /api/knowledge-bases/kb-contrats/documents'
    const spy = backend([{ ...ACME, role: 'member' }], {
      'GET /api/knowledge-bases/kb-contrats': json({
        ...CONTRATS,
        created_at: '2026-12-01T09:00:00Z',
        permissions: ['kb:manage', 'kb:read', 'kb:write'],
      }),
      'GET /api/knowledge-bases/kb-contrats/documents': json({
        items: [],
        next_before: null,
        counts: { pending: 0, processing: 0, indexed: 0, error: 0 },
      }),
      'GET /api/knowledge-bases/kb-contrats/members': json([]),
      'GET /api/knowledge-bases/kb-contrats/drive-mounts': json({ mounts: [], max_mounts: 10 }),
      [upload]: (call) =>
        new Promise<Response>((_resolve, reject) => {
          call.signal?.addEventListener('abort', () =>
            reject(new DOMException('The operation was aborted.', 'AbortError')),
          )
        }),
    })
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    await userEvent.click(screen.getByRole('tab', { name: 'Mes fichiers' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Contrats' }))
    await userEvent.upload(await screen.findByLabelText('Choisir des fichiers'), [
      new File(['%PDF-1.7'], 'a.pdf', { type: 'application/pdf' }),
    ])
    await vi.waitFor(() => expect(callsTo(spy, upload)).toHaveLength(1))
    const bases = screen.getByRole('tab', { name: 'Mes fichiers' })

    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))

    const dialog = screen.getByRole('alertdialog', { name: 'Dépôts en cours' })
    expect(dialog).toHaveTextContent(
      'Des dépôts sont en cours. Quitter maintenant annule les fichiers qui ne sont pas encore envoyés.',
    )
    expect(within(dialog).getByRole('button', { name: 'Rester' })).toHaveFocus()
    expect(bases).toHaveAttribute('aria-selected', 'true')

    // Escape is « Rester »: the base stays, the focus goes back to the selected tab.
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Contrats' })).toBeInTheDocument()
    expect(bases).toHaveFocus()
    expect(callsTo(spy, upload)[0].signal?.aborted).toBe(false)

    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))
    await userEvent.click(screen.getByRole('button', { name: 'Rester' }))
    expect(screen.getByRole('heading', { name: 'Contrats' })).toBeInTheDocument()
    expect(bases).toHaveFocus()

    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))
    await userEvent.click(screen.getByRole('button', { name: 'Quitter quand même' }))

    expect(await screen.findByRole('tabpanel', { name: 'Nouvelle discussion' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Nouvelle discussion' })).toHaveFocus()
    expect(screen.queryByRole('heading', { name: 'Contrats' })).not.toBeInTheDocument()
    expect(callsTo(spy, upload)[0].signal?.aborted).toBe(true)

    // Nothing in progress any more: the tabs change without a question.
    await userEvent.click(screen.getByRole('tab', { name: 'Mes fichiers' }))
    await userEvent.click(settingsTab('Organisation'))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByRole('tabpanel', { name: 'Organisation' })).toBeInTheDocument()
  })

  it('returns to login with session-ended message on 401', async () => {
    backend([ACME], { 'GET /api/organization/members': apiError(401, 'not_authenticated') })
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })

    await userEvent.click(settingsTab('Membres'))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Votre session a pris fin, reconnectez-vous.',
    )
    expect(screen.getByRole('link', { name: 'Se connecter avec Google' })).toBeInTheDocument()
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
  })

  it('logs out back to the login page', async () => {
    const spy = backend([ACME])
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })

    await userEvent.click(screen.getByRole('button', { name: 'Déconnexion' }))

    expect(await screen.findByRole('link', { name: 'Se connecter avec Google' })).toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(callsTo(spy, 'POST /api/auth/logout')[0].headers.get('X-CSRF-Token')).toBe('csrf-bob')
  })

  it('shows pending invitations inside the app', async () => {
    const joined: OrganizationSummary = { id: 'org-initech', name: 'Initech', role: 'member', deletion: null }
    backend([ACME], {
      'GET /api/organizations': [json([ACME]), json([ACME, joined])],
      'POST /api/invitations/inv-initech/accept': json(joined),
    }, [INVITATION])
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })

    const item = await screen.findByRole('listitem', { name: /Initech/ })
    await userEvent.click(within(item).getByRole('button', { name: "Accepter l'invitation à Initech" }))

    expect(await screen.findByRole('option', { name: 'Initech (Membre)' })).toBeInTheDocument()
    // The button is gone with the invitation: the focus is not lost.
    expect(screen.getByRole('heading', { level: 1, name: 'Acme' })).toHaveFocus()
  })

  it('the focus goes to the title after leaving, then after joining', async () => {
    const joined: OrganizationSummary = { id: 'org-initech', name: 'Initech', role: 'member', deletion: null }
    const open = (org: OrganizationSummary) => json({ ...SETTINGS, ...org, permissions: PERMISSIONS_OF[org.role] })
    backend([], {
      'GET /api/organizations': [json([ACME]), json([]), json([joined])],
      'GET /api/organization': [open(ACME), open(joined)],
      'GET /api/invitations/mine': [json([]), json([INVITATION]), json([])],
      'POST /api/organization/leave': noContent(),
      'POST /api/invitations/inv-initech/accept': json(joined),
    })
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    expect(document.body).toHaveFocus() // nothing is taken when the page opens

    await userEvent.click(settingsTab('Organisation'))
    await userEvent.click(screen.getByRole('button', { name: "Quitter l'organisation" }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer le départ' }))
    expect(
      await screen.findByRole('heading', { name: "Vous n'êtes membre d'aucune organisation" }),
    ).toHaveFocus()

    await userEvent.click(await screen.findByRole('button', { name: /^Accepter l'invitation/ }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Initech' })).toHaveFocus()
  })

  it('an Owner deletes the organization then takes it back, with the keyboard alone (spec 030, AC-14)', async () => {
    const acme: OrganizationSummary = { ...ACME, role: 'owner' }
    const deletion = { due_at: '2027-01-12T10:00:00Z', can_cancel: true }
    const preview = { due_at: deletion.due_at, members: 4, knowledge_bases: 1, documents: 12 }
    const spy = backend([acme], {
      'GET /api/organizations': [json([acme]), json([{ ...acme, deletion }]), json([acme])],
      'GET /api/organization/deletion': json(preview),
      'POST /api/organization/deletion': json(deletion),
      'DELETE /api/organization/deletion': noContent(),
      'GET /api/drive/connection': json(DRIVE_GUEST),
    })
    render(<App />)
    await userEvent.click(await findSettingsTab('Organisation'))
    screen.getByRole('button', { name: "Supprimer l'organisation" }).focus()
    await userEvent.keyboard('{Enter}')
    expect(await screen.findByLabelText("Nom de l'organisation")).toHaveFocus()
    await userEvent.keyboard('Acme{Enter}')

    const cancel = await screen.findByRole('button', { name: 'Annuler la suppression' })
    const title = screen.getByRole('heading', { level: 1, name: 'Acme' })
    expect(title).toHaveFocus()
    expect(title).toHaveAccessibleDescription('Cette organisation sera supprimée le 12 janvier 2027.')
    expect(screen.queryByRole('tab')).not.toBeInTheDocument()
    expect(screen.getByRole('option', { name: /^Acme/ })).toHaveTextContent('suppression le 12 janvier 2027')

    await userEvent.tab()
    expect(cancel).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(await screen.findByRole('tab', { name: 'Nouvelle discussion' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'Acme' })).toHaveFocus()
    expect(screen.getByText('La suppression est annulée.')).toHaveAttribute('aria-live', 'polite')
    expect(callsTo(spy, 'POST /api/organization/deletion')[0].body).toEqual({ name: 'Acme' })
  })

  it('chat runs in the active organization; a Guest sees the no-agent message', async () => {
    const spy = backend([ACME, { ...GLOBEX, role: 'guest' }])
    render(<App />)

    expect(await screen.findByRole('combobox', { name: 'Assistant' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(callsTo(spy, 'GET /api/agents')[0].headers.get('X-Organization-Id')).toBe('org-acme')

    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Organisation' }),
      'Globex (Invité)',
    )

    expect(
      await screen.findByText("Aucun assistant ne vous est partagé pour l'instant."),
    ).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Assistant' })).not.toBeInTheDocument()
    expect(callsTo(spy, 'GET /api/agents')).toHaveLength(1)
  })

  it('le menu : les conversations récentes, à jour, et la confirmation avant de quitter (spec 016, AC-6)', async () => {
    const LIST = 'POST /api/conversations/list'
    const entry = (id: string, title: string) => ({
      id, title, agent: { kind: 'assistant' as const, name: null }, last_message_at: '2026-12-01T10:00:00Z',
    })
    let entries = [entry('un', 'Bail de Lyon'), entry('deux', 'Congés')]
    const page = () => ({ entries, next: null, retention_days: 365, deletable_count: entries.length })
    const past = (id: string, title: string) => json({
      ...entry(id, title), model: OPUS_MODEL, automatic: false, knowledge_bases: null, has_older: false,
      continuation: { possible: true, reason: null },
      exchanges: [{ position: 1, question: `Question de ${title}`, answer: { status: 'stopped' } }],
    })
    backend([ACME], {
      [LIST]: (call) => json(page())(call),
      'GET /api/conversations/un': past('un', 'Bail de Lyon'),
      'GET /api/conversations/deux': past('deux', 'Congés'),
      'PUT /api/conversations/un/title': (call) => {
        entries = [entry('trois', 'Bonjour'), entry('un', 'Bail 2027'), entry('deux', 'Congés')]
        return json(entries[1])(call)
      },
      'POST /api/agents/assistant/stream': (call) => {
        entries = [entry('trois', 'Bonjour'), ...entries]
        return sse(ev('metadata', { thread_id: 'trois', model: OPUS_MODEL }) + ev('done'))(call)
      },
    })
    render(<App />)
    const menu = await screen.findByRole('list', { name: 'Conversations récentes' })
    const titles = () => within(menu).getAllByRole('button').map((b) => b.textContent)

    await userEvent.click(within(menu).getByRole('button', { name: 'Bail de Lyon' }))
    expect(await screen.findByText('Question de Bail de Lyon')).toBeInTheDocument()
    expect(within(menu).getByRole('button', { current: true })).toHaveTextContent('Bail de Lyon')
    await userEvent.click(within(menu).getByRole('button', { name: 'Congés' }))
    expect(await screen.findByText('Question de Congés')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Nouveau' }))
    expect(within(menu).queryByRole('button', { current: true })).toBeNull()
    await userEvent.type(await screen.findByLabelText('Message'), 'Bonjour')
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Envoyer' })).toBeEnabled())
    await userEvent.keyboard('{Enter}')
    await vi.waitFor(() => expect(titles()).toEqual(['Bonjour', 'Bail de Lyon', 'Congés']))

    await userEvent.click(screen.getByRole('tab', { name: 'Historique' }))
    await userEvent.click((await screen.findAllByRole('button', { name: /^Actions sur/ }))[1])
    await userEvent.click(screen.getByRole('button', { name: 'Renommer' }))
    await userEvent.click(screen.getByRole('button', { name: 'Enregistrer' }))
    await vi.waitFor(() => expect(titles()).toEqual(['Bonjour', 'Bail 2027', 'Congés']))

    // Something would be lost: asked first, then the conversation asked for.
    await userEvent.click(screen.getByRole('tab', { name: 'Mes assistants' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Créer' }))
    await userEvent.click(screen.getByRole('button', { name: /^Assistant simple/ }))
    await userEvent.type(screen.getByRole('textbox', { name: /^Nom/ }), 'Accueil')
    await userEvent.click(within(menu).getByRole('button', { name: 'Congés' }))
    expect(screen.queryByText('Question de Congés')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /Quitter/ }))
    expect(await screen.findByText('Question de Congés')).toBeInTheDocument()
  })

  it('opens a past conversation from History in Chat', async () => {
    const spy = backend([ACME], {
      'POST /api/agents/assistant/stream': sse(
        ev('metadata', { thread_id: 'conv', model: OPUS_MODEL }) + ev('token', { text: 'R\u00e9ponse' }) + ev('done'),
      ),
      'POST /api/conversations/list': json({
        entries: [{ id: 'conv', title: 'Une discussion', agent: { kind: 'assistant', name: null },
          last_message_at: '2026-12-01T10:00:00Z' }],
        next: null, retention_days: 365, deletable_count: 1,
      }),
      'GET /api/conversations/conv': json({
        id: 'conv', title: 'Une discussion', agent: { kind: 'assistant', name: null },
        last_message_at: '2026-12-01T10:00:00Z', model: OPUS_MODEL, automatic: false,
        knowledge_bases: null, continuation: { possible: true, reason: null },
        exchanges: [{ position: 1, question: 'Une question pass\u00e9e', answer: { status: 'stopped' } }],
        has_older: false,
      }),
    })
    const user = userEvent.setup()
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    await user.click(screen.getByRole('tab', { name: 'Historique' }))
    const past = await screen.findByRole('group', { name: 'Conversations' })
    await user.click(within(past).getAllByRole('button')[0])
    expect(screen.getByRole('tab', { name: 'Nouvelle discussion' })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByText('Une question pass\u00e9e')).toBeInTheDocument()
    await user.type(screen.getByRole('textbox', { name: 'Message' }), 'Bonjour{Enter}')
    expect(callsTo(spy, 'POST /api/agents/assistant/stream').map((call) => call.body)).toEqual([
      { message: 'Bonjour', thread_id: 'conv' },
    ])
    await user.click(screen.getByRole('button', { name: 'Nouveau' }))
    expect(await screen.findByRole('combobox', { name: 'Assistant' })).toBeInTheDocument()
  })

  it('chaque écran porte son nom dans le menu, avec une icône à lui (spec 046, AC-1, AC-2)', async () => {
    backend([ACME])
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    openSettings()
    const tabs = screen.getAllByRole('tab')
    const icons = tabs.map((tab) => tab.querySelector('path')?.getAttribute('d'))
    expect(new Set(icons).size).toBe(tabs.length)
    const scrolled = screen.getAllByRole('tablist')[0].parentElement?.parentElement
    expect(scrolled).not.toContainElement(screen.getByRole('button', { name: 'Déconnexion' }))
    for (const tab of tabs.slice(1)) {
      await userEvent.click(tab)
      expect(
        await screen.findByRole('heading', { level: 1, name: tab.textContent ?? '' }),
      ).toBeInTheDocument()
    }
  })

  it('tabs are keyboard reachable', async () => {
    backend([ACME])
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    const chat = screen.getByRole('tab', { name: 'Nouvelle discussion' })

    for (let i = 0; i < 10 && document.activeElement !== chat; i++) await userEvent.tab()
    expect(chat).toHaveFocus()

    await userEvent.keyboard('{ArrowDown}')
    expect(screen.getByRole('tab', { name: 'Mes assistants' })).toHaveFocus()
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Mes assistants' }),
    ).toBeInTheDocument()

    await userEvent.keyboard('{ArrowDown}')
    const bases = screen.getByRole('tab', { name: 'Mes fichiers' })
    expect(bases).toHaveFocus()
    expect(bases).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByRole('tabpanel', { name: 'Mes fichiers' })).toBeInTheDocument()
    expect(await screen.findByRole('table', { name: 'Mes bases' })).toBeInTheDocument()

    await userEvent.keyboard('{ArrowDown}')
    expect(screen.getByRole('tab', { name: 'Applications' })).toHaveFocus()
    expect(await screen.findByRole('list', { name: 'Applications' })).toBeInTheDocument()

    await userEvent.keyboard('{ArrowDown}')
    expect(screen.getByRole('tab', { name: 'Historique' })).toHaveFocus()
    expect(await screen.findByRole('heading', { level: 1, name: 'Historique' })).toBeInTheDocument()

    // Then « Réglages », and its own entries.
    await userEvent.tab()
    expect(screen.getByRole('button', { name: 'Réglages' })).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    await userEvent.tab()
    expect(screen.getByRole('tab', { name: 'Mon Drive' })).toHaveFocus()
    await userEvent.keyboard('{ArrowDown}')
    expect(screen.getByRole('tab', { name: 'Dépenses' })).toHaveFocus()
    expect(await screen.findByRole('heading', { level: 1, name: 'Dépenses' })).toBeInTheDocument()

    await userEvent.keyboard('{ArrowDown}')
    expect(settingsTab('Membres')).toHaveFocus()
    expect(await screen.findByRole('tabpanel', { name: 'Membres' })).toBeInTheDocument()

    await userEvent.keyboard('{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}')
    expect(settingsTab('Modèles')).toHaveFocus()
    expect(await screen.findByRole('tabpanel', { name: 'Modèles' })).toBeInTheDocument()
    await userEvent.keyboard('{ArrowUp}')
    expect(settingsTab('Journal')).toHaveFocus()

    await userEvent.keyboard('{End}')
    expect(settingsTab('Organisation')).toHaveFocus()
    expect(screen.getByRole('tabpanel', { name: 'Organisation' })).toBeInTheDocument()
    await userEvent.keyboard('{ArrowDown}')
    expect(settingsTab('Mon Drive')).toHaveFocus()

    await userEvent.keyboard('{Shift>}{Tab}{Tab}{/Shift}')
    expect(chat).toHaveFocus()
    await userEvent.keyboard('{Enter}')

    // The selected tab is the only one in the Tab order (roving tabindex).
    await userEvent.tab()
    await userEvent.tab()
    await userEvent.tab()
    expect(screen.getByRole('tabpanel', { name: 'Nouvelle discussion' })).toHaveFocus()
  })

  it('menu vertical : haut et bas, Début et Fin ; gauche et droite ne font rien', async () => {
    backend([ACME])
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    expect(screen.getByRole('tablist')).toHaveAttribute('aria-orientation', 'vertical')
    const chat = screen.getByRole('tab', { name: 'Nouvelle discussion' })
    const organization = screen.getByRole('tab', { name: 'Historique' })
    chat.focus()

    await userEvent.keyboard('{ArrowRight}{ArrowLeft}{ArrowLeft}')
    expect(chat).toHaveFocus()
    expect(chat).toHaveAttribute('aria-selected', 'true')

    await userEvent.keyboard('{ArrowUp}')
    expect(organization).toHaveFocus()
    expect(organization).toHaveAttribute('aria-selected', 'true')
    await userEvent.keyboard('{Home}')
    expect(chat).toHaveFocus()
    await userEvent.keyboard('{End}')
    expect(organization).toHaveFocus()
  })

  it('« Réglages » se déplie avec un de ses écrans, et se replie (spec 050, AC-4)', async () => {
    backend([ACME])
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual([
      'Nouvelle discussion',
      'Mes assistants',
      'Mes fichiers',
      'Applications',
      'Historique',
    ])
    await userEvent.click(settingsTab('Membres'))
    expect(await screen.findByRole('table', { name: 'Membres' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Réglages' }))
    expect(screen.queryByRole('tab', { name: 'Membres' })).not.toBeInTheDocument()
    expect(screen.getByRole('tabpanel', { name: 'Membres' })).toBeInTheDocument()
  })

  it('le texte tapé attend le retour d’un autre écran ; une discussion de plus à la demande (AC-4, AC-6)', async () => {
    backend([ACME])
    render(<App />)
    await userEvent.type(await screen.findByRole('textbox', { name: 'Message' }), 'Mes ventes de mai')
    await userEvent.click(screen.getByRole('tab', { name: 'Historique' }))
    await screen.findByRole('heading', { level: 1, name: 'Historique' })
    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))
    const field = await screen.findByRole('textbox', { name: 'Message' })
    expect(field).toHaveValue('Mes ventes de mai')
    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))
    expect(field).not.toBeInTheDocument()
    expect(await screen.findByRole('textbox', { name: 'Message' })).toHaveValue('Mes ventes de mai')
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain('ventes')
  })

  it('la même entrée du menu encore une fois : retour à son premier écran', async () => {
    backend([ACME])
    render(<App />)
    await userEvent.click(await screen.findByRole('tab', { name: 'Mes fichiers' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Créer une base' }))
    expect(screen.getByLabelText('Nom de la base')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('tab', { name: 'Mes fichiers' }))
    await waitFor(() => expect(screen.queryByLabelText('Nom de la base')).not.toBeInTheDocument())
    expect(await screen.findByRole('table', { name: 'Mes bases' })).toBeInTheDocument()
  })

  it('le menu se replie sur ordinateur et revient avec son bouton (spec 050, FR-4)', async () => {
    backend([ACME])
    render(<App />)
    await screen.findByRole('heading', { level: 1, name: 'Acme' })
    const menu = screen.getByRole('navigation', { name: 'Menu principal' })
    await userEvent.click(screen.getByRole('button', { name: 'Replier le menu' }))
    expect(menu).toHaveClass('wide:hidden')
    expect(screen.getByRole('button', { name: 'Ouvrir le menu' })).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(menu).not.toHaveClass('wide:hidden')
    expect(screen.getByRole('button', { name: 'Replier le menu' })).toHaveFocus()
  })

  // jsdom has no layout: the button that opens the menu on a phone is always there in the tests.
  const menuButton = () => screen.getByRole('button', { name: 'Ouvrir le menu' })

  async function openMenu() {
    await userEvent.click(menuButton())
    expect(menuButton()).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('button', { name: 'Fermer le menu' })).toHaveFocus()
  }

  function expectMenuClosed() {
    expect(screen.queryByRole('button', { name: 'Fermer le menu' })).not.toBeInTheDocument()
    expect(menuButton()).toHaveAttribute('aria-expanded', 'false')
  }

  it('téléphone : le menu se ferme par Échap ou son bouton, le focus revient', async () => {
    backend([ACME])
    render(<App />)
    await screen.findByRole('combobox', { name: 'Assistant' })
    expectMenuClosed()

    await openMenu()
    await userEvent.keyboard('{Escape}')
    expectMenuClosed()
    expect(menuButton()).toHaveFocus()

    await openMenu()
    await userEvent.click(screen.getByRole('button', { name: 'Fermer le menu' }))
    expectMenuClosed()
    expect(menuButton()).toHaveFocus()
  })

  it('téléphone : le menu se ferme après un choix, pas pendant le parcours aux flèches', async () => {
    backend([ACME])
    render(<App />)
    await screen.findByRole('combobox', { name: 'Assistant' })

    await openMenu()
    await userEvent.click(settingsTab('Membres'))
    expect(await screen.findByRole('tabpanel', { name: 'Membres' })).toBeInTheDocument()
    expectMenuClosed()
    expect(menuButton()).toHaveFocus()

    await openMenu()
    settingsTab('Membres').focus()
    await userEvent.keyboard('{ArrowDown}{ArrowDown}{ArrowDown}')
    expect(settingsTab('Journal')).toHaveFocus()
    expect(screen.getByRole('button', { name: 'Fermer le menu' })).toBeInTheDocument()
    await userEvent.keyboard('{Enter}')
    expectMenuClosed()
    expect(screen.getByRole('tabpanel', { name: 'Journal' })).toBeInTheDocument()
    expect(menuButton()).toHaveFocus()
  })

  it('téléphone : pendant un dépôt, un choix ferme le menu et demande confirmation', async () => {
    backend([{ ...ACME, role: 'member' }], {
      'GET /api/knowledge-bases/kb-contrats': json({
        ...CONTRATS,
        created_at: '2026-12-01T09:00:00Z',
        permissions: ['kb:read', 'kb:write'],
      }),
      'GET /api/knowledge-bases/kb-contrats/documents': json({
        items: [],
        next_before: null,
        counts: { pending: 0, processing: 0, indexed: 0, error: 0 },
      }),
      'GET /api/knowledge-bases/kb-contrats/members': json([]),
      'GET /api/knowledge-bases/kb-contrats/drive-mounts': json({ mounts: [], max_mounts: 10 }),
      'POST /api/knowledge-bases/kb-contrats/documents': () => new Promise<Response>(() => {}),
    })
    render(<App />)
    await userEvent.click(await screen.findByRole('tab', { name: 'Mes fichiers' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Contrats' }))
    await userEvent.upload(await screen.findByLabelText('Choisir des fichiers'), [
      new File(['%PDF-1.7'], 'a.pdf', { type: 'application/pdf' }),
    ])

    await openMenu()
    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))

    expectMenuClosed()
    expect(screen.getByRole('alertdialog', { name: 'Dépôts en cours' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Rester' })).toHaveFocus()
    expect(screen.getByRole('heading', { name: 'Contrats' })).toBeInTheDocument()
  })

  it('Mon Drive : la connexion est relue à chaque ouverture, sans organisation', async () => {
    const spy = backend([ACME], {
      'GET /api/drive/connection': [json(DRIVE_CONNECTED), json(DRIVE_NOT_CONNECTED)],
    })
    render(<App />)
    await userEvent.click(await findSettingsTab('Mon Drive'))

    expect(await screen.findByText('Statut : Non connecté')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Connecter mon Drive' })).toBeInTheDocument()
    for (const call of callsTo(spy, 'GET /api/drive/connection')) {
      expect(call.headers.has('X-Organization-Id')).toBe(false)
    }
  })

  it('Invité : Mon Drive seulement pour déconnecter une connexion restante', async () => {
    backend([{ ...ACME, role: 'guest' }], {
      'GET /api/drive/connection': json({ ...DRIVE_CONNECTED, can_connect: false }),
    })
    render(<App />)

    await userEvent.click(await findSettingsTab('Mon Drive'))
    expect(await screen.findByText('Statut : Connecté')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Déconnecter mon Drive' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Connecter mon Drive' })).not.toBeInTheDocument()
  })

  it('retour de Google : Mon Drive est ouvert avec le résultat, une seule fois', async () => {
    window.history.replaceState(null, '', '/?drive=connected')
    backend([ACME], { 'GET /api/drive/connection': json(DRIVE_CONNECTED) })
    render(<App />)

    const panel = await screen.findByRole('tabpanel', { name: 'Mon Drive' })
    expect(within(panel).getByRole('status')).toHaveTextContent('Votre Drive est connecté.')
    expect(window.location.search).toBe('')

    await userEvent.click(screen.getByRole('tab', { name: 'Nouvelle discussion' }))
    await userEvent.click(settingsTab('Mon Drive'))
    expect(await screen.findByText('Statut : Connecté')).toBeInTheDocument()
    expect(screen.queryByText('Votre Drive est connecté.')).not.toBeInTheDocument()
  })

  it("sans organisation, une connexion Drive restante peut être déconnectée", async () => {
    backend([], { 'GET /api/drive/connection': json({ ...DRIVE_CONNECTED, can_connect: false }) })
    render(<App />)

    expect(await screen.findByRole('button', { name: 'Déconnecter mon Drive' })).toBeInTheDocument()
  })
})

describe('retour drive_export dans la fenêtre ouverte par Forge (spec 022, FR-17)', () => {
  afterEach(() => {
    Object.defineProperty(window, 'opener', { configurable: true, value: null })
    vi.unstubAllGlobals()
  })

  it.each(['drive_export', 'mail', 'calendar', 'mail_sending', 'tool_server'])('retour %s : ferme la fenêtre sans rien demander au serveur', async (parameter) => {
    window.history.replaceState(null, '', `/?${parameter}=connected`)
    Object.defineProperty(window, 'opener', { configurable: true, value: {} })
    const close = vi.fn()
    vi.stubGlobal('close', close)
    const spy = mockFetch({})
    render(<App />)

    expect(await screen.findByRole('status')).toHaveTextContent('Vous pouvez fermer cette fenêtre.')
    expect(close).toHaveBeenCalledOnce()
    expect(spy).not.toHaveBeenCalled()
  })

  it('autorisation refusée : le dit, sans fermer la fenêtre', async () => {
    window.history.replaceState(null, '', '/?drive_export=denied')
    Object.defineProperty(window, 'opener', { configurable: true, value: {} })
    const close = vi.fn()
    vi.stubGlobal('close', close)
    mockFetch({})
    render(<App />)

    const status = await screen.findByRole('status')
    expect(status).toHaveTextContent("L'autorisation n'a pas été donnée.")
    expect(status).toHaveTextContent('Vous pouvez fermer cette fenêtre')
    expect(close).not.toHaveBeenCalled()
  })

  it('un éditeur qui a coupé la fenêtre de Forge : le résultat est dit quand même (spec 056)', async () => {
    window.history.replaceState(null, '', '/?tool_server=connected')
    const spy = mockFetch({})
    render(<App />)
    expect(await screen.findByRole('status')).toHaveTextContent('Votre compte est connecté.')
    expect(spy).not.toHaveBeenCalled()
  })

  it('hors d’une fenêtre ouverte par Forge : l’application, sans le paramètre', async () => {
    window.history.replaceState(null, '', '/?drive_export=connected')
    backend([ACME])
    render(<App />)

    expect(await screen.findByRole('tab', { name: 'Nouvelle discussion' })).toBeInTheDocument()
    expect(window.location.search).toBe('')
    expect(screen.queryByText(/Vous pouvez fermer cette fenêtre/)).not.toBeInTheDocument()
  })

  // Spec 031.
  it.each([
    ['with an organization', [ACME]],
    ['without any', []],
  ])('the support window is only for an operator, %s', async (_case, organizations) => {
    const operator = json({ ...SESSION, support_operator: true })
    backend(organizations, {
      'GET /api/auth/session': [json(SESSION), operator],
      'GET /api/support/requests': json([]),
    })
    const { unmount } = render(<App />)
    await screen.findByRole('button', { name: 'Déconnexion' })
    expect(screen.queryByRole('button', { name: 'Support' })).not.toBeInTheDocument()
    unmount()

    render(<App />)
    // The screen of an organization has its own frame: not while it loads.
    if (organizations.length > 0) await screen.findByRole('tab', { name: 'Nouvelle discussion' })
    await userEvent.click(await screen.findByRole('button', { name: 'Support' }))
    expect(screen.getByRole('dialog', { name: 'Support' })).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Support' })).toHaveFocus()
  })

  it.each([
    ['admin', true],
    ['member', false],
    ['guest', false],
  ] as const)('an open support access is told above the screens: %s, %s', async (role, isShown) => {
    // The route is not even asked without the permission: an unknown request fails the test.
    const organization = { ...ACME, role, support_available: true }
    const spy = backend(
      [organization],
      isShown
        ? {
            'GET /api/organization/support': json({
              open: [{ id: 'req-1', expires_at: '2026-12-30T09:05:00Z' }],
            }),
          }
        : {},
    )
    render(<App />)
    await userEvent.click(await findSettingsTab('Organisation'))

    if (isShown) expect(await screen.findByText(/Accès de support ouvert jusqu'au/)).toBeVisible()
    else expect(callsTo(spy, 'GET /api/organization/support')).toHaveLength(0)
  })

  it('from « Applications » to the form of a server, filled (spec 055)', async () => {
    backend([{ ...ACME, role: 'admin' }], {
      'GET /api/applications': json({ applications: [], pluggable: [PLUGGABLE], planned: null }),
      'GET /api/tool-servers/manage': json({
        available: true, allowed_hosts: [PLUGGABLE.host], max_servers: 10, servers: [],
      }),
    })
    render(<App />)
    await userEvent.click(await screen.findByRole('tab', { name: 'Applications' }))
    await userEvent.click(await screen.findByRole('button', { name: /^Brancher.*Notion$/ }))
    expect(await screen.findByLabelText('Adresse HTTPS')).toHaveValue(PLUGGABLE.url)
    expect(screen.getByRole('tab', { name: 'Connecteurs' })).toHaveAttribute('aria-selected', 'true')
  })
})
