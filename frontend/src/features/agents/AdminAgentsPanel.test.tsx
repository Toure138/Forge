import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ConfiguredAgentAdminItem } from '../../lib/api'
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
} from '../../test/fixtures'
import { AgentsPanel } from './AgentsPanel'

const LIST = 'GET /api/configured-agents/administration'
const OWNER = `PUT /api/configured-agents/${AGENT_JURIDIQUE.id}/owner`
const DELETE = `DELETE /api/configured-agents/${AGENT_JURIDIQUE.id}`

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

/** Bob, Admin: « Juridique » is not shared with him (AC-17). */
async function open(routes: Record<string, Handler | Handler[]> = {}) {
  const fetch = mockFetch({
    'GET /api/configured-agents': json([]),
    'GET /api/workflows': json([]), // his own only (spec 018)
    [LIST]: json([JURIDIQUE, ORPHAN]),
    'GET /api/organization/members': json(MEMBERS),
    ...routes,
  })
  render(
    <AgentsPanel
      organization={AS_ADMIN}
      currentUser={{ id: BOB.user_id, name: BOB.name }}
      onChat={vi.fn()}
    />,
  )
  await userEvent.click(screen.getByRole('button', { name: 'Gestion' }))
  await screen.findByRole('button', { name: /^Juridique/ })
  return fetch
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const sheet = () => screen.getByRole('complementary', { name: "Fiche de l'agent" })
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

    for (const text of ['Juridique', 'Agent sur documents', 'Alice', 'Des personnes désignées']) {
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
    ])
  })

  it('signale un agent sans propriétaire', async () => {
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
      "L'ancien propriétaire perd l'accès, sauf si l'agent est partagé avec lui.",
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
      'Cette personne ne peut pas être choisie pour cet agent.',
    )
  })

  it('supprime après confirmation', async () => {
    const fetch = await open({
      [LIST]: [json([JURIDIQUE, ORPHAN]), json([ORPHAN])],
      [DELETE]: noContent(),
    })
    await userEvent.click(button("Supprimer l'agent"))
    await userEvent.keyboard('{Escape}')
    expect(callsTo(fetch, DELETE)).toHaveLength(0)
    expect(button("Supprimer l'agent")).toHaveFocus()

    await userEvent.click(button("Supprimer l'agent"))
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
