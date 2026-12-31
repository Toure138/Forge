import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ActiveOrganization, ConfiguredAgentAdminItem, WorkflowAdminItem } from '../../lib/api'
import { type Handler, apiError, calls, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import {
  AGENT_JURIDIQUE,
  ALICE,
  AS_ADMIN,
  BOB,
  CAROLE,
  HOSTILE_NAME,
  JURIDIQUE_DETAIL,
  MEMBERS,
  WORKFLOW,
} from '../../test/fixtures'
import { AgentsPanel } from './AgentsPanel'

const LIST = 'GET /api/configured-agents/administration'
const OWNER = `PUT /api/configured-agents/${AGENT_JURIDIQUE.id}/owner`
const DELETE = `DELETE /api/configured-agents/${AGENT_JURIDIQUE.id}`
const WORKFLOWS = 'GET /api/workflows/administration'
const WORKFLOW_OWNER = `PUT /api/workflows/${WORKFLOW.id}/owner`
const DELETE_WORKFLOW = `DELETE /api/workflows/${WORKFLOW.id}`

const JURIDIQUE: ConfiguredAgentAdminItem = {
  id: AGENT_JURIDIQUE.id,
  name: 'Juridique',
  kind: 'rag',
  owner: { user_id: ALICE.user_id, name: ALICE.name },
  scope: 'people',
  created_at: '2026-12-18T09:00:00Z',
}
const ORPHAN: ConfiguredAgentAdminItem = {
  ...JURIDIQUE,
  id: '8e4c0f51-2a6d-4b1e-9f90-4d5e6f708192',
  name: 'Suivi fournisseurs',
  owner: null,
  scope: 'organization',
}

const COMPARER: WorkflowAdminItem = {
  id: WORKFLOW.id,
  name: 'Comparer',
  owner: { user_id: ALICE.user_id, name: ALICE.name },
  scope: 'private',
  is_method: false,
  created_at: '2026-12-20T09:00:00Z',
}

/** Bob, Admin: « Juridique » is not shared with him (AC-17). */
async function open(
  routes: Record<string, Handler | Handler[]> = {},
  organization: ActiveOrganization = AS_ADMIN,
) {
  const fetch = mockFetch({
    'GET /api/configured-agents': json([]),
    'GET /api/workflows': json([]), // his own only (spec 018)
    [LIST]: json([JURIDIQUE, ORPHAN]),
    [WORKFLOWS]: json([]),
    'GET /api/organization/members': json(MEMBERS),
    ...routes,
  })
  render(
    <AgentsPanel
      organization={organization}
      currentUser={{ id: BOB.user_id, name: BOB.name }}
      onChat={vi.fn()}
      onConversation={vi.fn()}
    />,
  )
  await userEvent.click(screen.getByRole('button', { name: 'Gestion' }))
  await waitFor(() => expect(screen.queryByText('Chargement des assistants…')).toBeNull())
  return fetch
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const sheet = () => screen.getByRole('complementary', { name: "Fiche de l'assistant" })
const workflowSheet = () => screen.getByRole('complementary', { name: 'Fiche du workflow' })
const candidates = () => screen.findByRole('combobox', { name: 'Désigner un propriétaire' })

afterEach(() => vi.restoreAllMocks())

describe('AdminAgentsPanel', () => {
  it('montre les seuls champs de FR-16, même si le serveur en donnait d’autres', async () => {
    const leaking = {
      ...JURIDIQUE,
      description: 'CANARI description',
      instructions: JURIDIQUE_DETAIL.instructions,
      knowledge_bases: [{ id: 'kb', name: 'CANARI base' }],
    }
    const fetch = await open({ [LIST]: json([leaking]) })

    for (const text of ['Juridique', 'Assistant sur documents', 'Alice', 'Des personnes désignées']) {
      expect(sheet()).toHaveTextContent(text)
    }
    expect(sheet()).toHaveTextContent('18 décembre 2026')
    expect(document.body).not.toHaveTextContent(/CANARI|trois phrases/)
    expect(screen.queryByRole('button', { name: /Discuter|Modifier/ })).not.toBeInTheDocument()
    // Neither its configuration nor its models are ever asked for.
    expect(calls(fetch).map((c) => c.path).sort()).toEqual([
      '/api/configured-agents',
      '/api/configured-agents/administration',
      '/api/organization/members',
      '/api/workflows',
      '/api/workflows/administration',
    ])
  })

  it('signale un assistant sans propriétaire', async () => {
    await open()
    await userEvent.click(button(/^Suivi fournisseurs.*Sans propriétaire/))
    expect(sheet()).toHaveTextContent('Sans propriétaire')
    expect(sheet()).toHaveTextContent("Toute l'organisation, sans les Invités")
  })

  it('ne propose ni un Invité, ni le propriétaire actuel', async () => {
    await open()
    const options = within(await candidates()).getAllByRole('option')
    expect(options.map((o) => o.textContent)).toEqual([
      'Choisir une personne',
      'Bob (vous)',
      'Carole (carole@acme.test)',
    ])
  })

  it('désigne un propriétaire après confirmation, puis relit les listes', async () => {
    const after = { ...JURIDIQUE, owner: { user_id: CAROLE.user_id, name: 'Carole' } }
    const fetch = await open({
      [LIST]: [json([JURIDIQUE, ORPHAN]), json([after, ORPHAN])],
      [OWNER]: json(after),
    })
    await userEvent.selectOptions(await candidates(), 'Carole (carole@acme.test)')
    await userEvent.click(button('Désigner'))

    const dialog = screen.getByRole('alertdialog', {
      name: 'Désigner Carole (carole@acme.test) propriétaire de « Juridique » ?',
    })
    expect(dialog).toHaveTextContent(
      "L'ancien propriétaire perd l'accès, sauf si l'assistant est partagé avec lui.",
    )
    expect(dialog).not.toHaveTextContent('journal')
    expect(callsTo(fetch, OWNER)).toHaveLength(0)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Désigner' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Carole est maintenant propriétaire de « Juridique ».',
    )
    expect(callsTo(fetch, OWNER).map((c) => c.body)).toEqual([{ user_id: CAROLE.user_id }])
    expect(sheet()).toHaveTextContent('Carole')
    expect(callsTo(fetch, 'GET /api/configured-agents')).toHaveLength(2)
  })

  it('avertit avant de se désigner soi-même : instructions lisibles, trace au journal', async () => {
    const fetch = await open()
    await userEvent.selectOptions(await candidates(), 'Bob (vous)')
    await userEvent.click(button('Désigner'))

    const dialog = screen.getByRole('alertdialog', {
      name: 'Devenir propriétaire de « Juridique » ?',
    })
    expect(dialog).toHaveTextContent('Vous pourrez lire ses instructions.')
    expect(dialog).toHaveTextContent("Cette désignation sera inscrite au journal d'audit.")
    expect(within(dialog).getByRole('button', { name: 'Annuler' })).toHaveFocus()

    await userEvent.keyboard('{Escape}')
    expect(callsTo(fetch, OWNER)).toHaveLength(0)
    expect(button('Désigner')).toHaveFocus()
  })

  it('un refus de désignation est expliqué', async () => {
    await open({ [OWNER]: apiError(422, 'person_not_eligible') })
    await userEvent.selectOptions(await candidates(), 'Carole (carole@acme.test)')
    await userEvent.click(button('Désigner'))
    await userEvent.click(
      within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Désigner' }),
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Cette personne ne peut pas être choisie pour cet assistant.',
    )
  })

  it('supprime après confirmation', async () => {
    const fetch = await open({
      [LIST]: [json([JURIDIQUE, ORPHAN]), json([ORPHAN])],
      [DELETE]: noContent(),
    })
    await userEvent.click(button("Supprimer l'assistant"))
    await userEvent.keyboard('{Escape}')
    expect(callsTo(fetch, DELETE)).toHaveLength(0)
    expect(button("Supprimer l'assistant")).toHaveFocus()

    await userEvent.click(button("Supprimer l'assistant"))
    await userEvent.click(button('Supprimer'))

    expect(await screen.findByText('« Juridique » est supprimé.')).toHaveFocus()
    expect(screen.queryByRole('button', { name: /^Juridique/ })).not.toBeInTheDocument()
    expect(callsTo(fetch, DELETE)).toHaveLength(1)
  })

  it('un nom piégé reste du texte brut', async () => {
    await open({
      [LIST]: json([
        JURIDIQUE,
        { ...ORPHAN, name: HOSTILE_NAME, owner: { user_id: 'u-x', name: HOSTILE_NAME } },
      ]),
    })
    expect(screen.getAllByText(HOSTILE_NAME)).toHaveLength(2)
    expect(document.querySelector('script, img, a')).toBeNull()
  })
})

describe('workflows (spec 020)', () => {
  const both = { [WORKFLOWS]: json([COMPARER]) }
  const openComparer = () => userEvent.click(button(/^Comparer/))

  it('une seule liste, avec le type ; cinq informations, rien pour ouvrir ni lancer', async () => {
    const leaking = {
      ...COMPARER,
      description: 'CANARI description',
      steps: [{ name: 'CANARI étape', instructions: 'CANARI consigne' }],
      knowledge_bases: [{ id: 'kb', name: 'CANARI base' }],
      waiting_runs: [{ run_id: 'CANARI' }],
    }
    const fetch = await open({ [WORKFLOWS]: json([leaking]) })

    const rows = within(screen.getByRole('list')).getAllByRole('button')
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^Comparer\s+Workflow\s+Alice/),
      expect.stringMatching(/^Juridique\s+Alice/),
      expect.stringMatching(/^Suivi fournisseurs\s+Sans propriétaire/),
    ])
    await openComparer()
    const facts = within(workflowSheet()).getAllByRole('definition')
    expect(within(workflowSheet()).getByRole('heading', { name: 'Comparer' })).toBeVisible()
    expect(facts.map((fact) => fact.textContent)).toEqual([
      'Workflow',
      'Alice',
      'Personne',
      '20 décembre 2026',
    ])
    expect(document.body).not.toHaveTextContent('CANARI')
    expect(
      screen.queryByRole('button', { name: /Lancer|Modifier|Ouvrir|Répondre/ }),
    ).not.toBeInTheDocument()
    // The workflow itself is never asked for.
    expect(calls(fetch).some((c) => c.path.includes(COMPARER.id))).toBe(false)
  })

  it('désigne un propriétaire après confirmation, puis relit mes workflows', async () => {
    const after = { ...COMPARER, owner: { user_id: CAROLE.user_id, name: 'Carole' } }
    const fetch = await open({
      [WORKFLOWS]: [json([COMPARER]), json([after])],
      [WORKFLOW_OWNER]: json(after),
    })
    await openComparer()
    // Neither Dave, a Guest, nor Alice, its owner (AC-14).
    const options = within(await candidates()).getAllByRole('option')
    expect(options.map((o) => o.textContent)).toEqual([
      'Choisir une personne',
      'Bob (vous)',
      'Carole (carole@acme.test)',
    ])
    await userEvent.selectOptions(await candidates(), 'Carole (carole@acme.test)')
    await userEvent.click(button('Désigner'))
    const dialog = screen.getByRole('alertdialog')
    expect(dialog).toHaveTextContent(
      "Des exécutions de ce workflow peuvent s'arrêter. L'ancien propriétaire perd l'accès, sauf si le workflow est partagé avec lui.",
    )
    expect(dialog).not.toHaveTextContent('journal')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Désigner' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Carole est maintenant propriétaire de « Comparer ».',
    )
    expect(callsTo(fetch, WORKFLOW_OWNER).map((c) => c.body)).toEqual([{ user_id: CAROLE.user_id }])
    expect(workflowSheet()).toHaveTextContent('Carole')
    await waitFor(() => expect(callsTo(fetch, 'GET /api/workflows')).toHaveLength(2))
    expect(callsTo(fetch, 'GET /api/configured-agents')).toHaveLength(1)
  })

  it('avertit avant de se désigner soi-même : consignes lisibles, trace au journal', async () => {
    const fetch = await open(both)
    await openComparer()
    await userEvent.selectOptions(await candidates(), 'Bob (vous)')
    await userEvent.click(button('Désigner'))

    const dialog = screen.getByRole('alertdialog', {
      name: 'Devenir propriétaire de « Comparer » ?',
    })
    expect(dialog).toHaveTextContent('Vous pourrez lire ses consignes.')
    expect(dialog).toHaveTextContent("Cette désignation sera inscrite au journal d'audit.")
    expect(dialog).toHaveTextContent("Des exécutions de ce workflow peuvent s'arrêter.")
    expect(callsTo(fetch, WORKFLOW_OWNER)).toHaveLength(0)
  })

  it('supprime un workflow au clavier, jamais par la route des assistants', async () => {
    const fetch = await open({
      [WORKFLOWS]: [json([COMPARER]), json([])],
      [DELETE_WORKFLOW]: noContent(),
    })
    button(/^Comparer/).focus()
    await userEvent.keyboard('{Enter}')
    button('Supprimer le workflow').focus()
    await userEvent.keyboard('{Enter}')
    const dialog = screen.getByRole('alertdialog', { name: 'Supprimer « Comparer » ?' })
    expect(dialog).toHaveTextContent("Des exécutions de ce workflow peuvent s'arrêter.")
    await userEvent.keyboard('{Escape}')
    expect(button('Supprimer le workflow')).toHaveFocus()

    await userEvent.keyboard('{Enter}')
    within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Supprimer' }).focus()
    await userEvent.keyboard('{Enter}')

    expect(await screen.findByText('« Comparer » est supprimé.')).toHaveFocus()
    expect(screen.queryByRole('button', { name: /^Comparer/ })).not.toBeInTheDocument()
    const deletions = calls(fetch).filter((c) => c.method === 'DELETE')
    expect(deletions.map((c) => c.path)).toEqual([`/api/workflows/${COMPARER.id}`])
  })

  it('un refus de désignation parle du workflow', async () => {
    await open({ ...both, [WORKFLOW_OWNER]: apiError(422, 'person_not_eligible') })
    await openComparer()
    await userEvent.selectOptions(await candidates(), 'Carole (carole@acme.test)')
    await userEvent.click(button('Désigner'))
    await userEvent.click(
      within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Désigner' }),
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Cette personne ne peut pas être choisie pour ce workflow.',
    )
  })

  it("déjà supprimé par quelqu'un d'autre : le dit, et le retire de la liste", async () => {
    await open({
      [WORKFLOWS]: [json([COMPARER]), json([])],
      [DELETE_WORKFLOW]: apiError(404, 'not_found'),
    })
    await openComparer()
    await userEvent.click(button('Supprimer le workflow'))
    await userEvent.click(button('Supprimer'))

    expect(await screen.findByText("« Comparer » n'est plus disponible.")).toHaveFocus()
    expect(screen.queryByRole('button', { name: /^Comparer/ })).not.toBeInTheDocument()
    // Not on the sheet of the next one, which is still there.
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it.each([
    [WORKFLOWS, 'Les workflows', /^Juridique/, /^Comparer/, COMPARER],
    [LIST, 'Les assistants', /^Comparer/, /^Juridique/, JURIDIQUE],
  ])("une panne de %s ne cache pas l'autre liste", async (view, what, other, missing, item) => {
    const fetch = await open({ ...both, [view]: [apiError(500, 'internal_error'), json([item])] })

    expect(screen.getByRole('alert')).toHaveTextContent(`${what} n'ont pas pu être chargés.`)
    expect(button(other)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: missing })).not.toBeInTheDocument()

    await userEvent.click(button('Réessayer'))
    expect(await screen.findByRole('button', { name: missing })).toBeInTheDocument()
    expect(button(other)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(callsTo(fetch, view)).toHaveLength(2)
  })

  it('deux pannes : une seule explication, et « Réessayer » relit les deux listes', async () => {
    await open({
      [LIST]: [apiError(500, 'internal_error'), json([JURIDIQUE])],
      [WORKFLOWS]: [apiError(500, 'internal_error'), json([COMPARER])],
    })
    expect(screen.getByRole('alert')).toHaveTextContent("La liste n'a pas pu être chargée")
    await userEvent.click(button('Réessayer'))
    expect(await screen.findByRole('button', { name: /^Juridique/ })).toBeInTheDocument()
    expect(button(/^Comparer/)).toBeInTheDocument()
  })

  it('sans workflows:administer, la vue des workflows n’est pas demandée', async () => {
    const permissions = AS_ADMIN.permissions.filter((p) => p !== 'workflows:administer')
    const fetch = await open(both, { ...AS_ADMIN, permissions })
    expect(button(/^Juridique/)).toBeInTheDocument()
    expect(callsTo(fetch, WORKFLOWS)).toHaveLength(0)
  })
})
