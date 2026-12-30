import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ActiveOrganization, OrganizationUsage, Role } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { type Handler, apiError, calls, callsTo, json, mockFetch } from '../../test/fetch'
import { AS_MEMBER, AS_OWNER, MY_SPENDING, PERMISSIONS_OF, SPENDING } from '../../test/fixtures'
import { SpendingPanel } from './SpendingPanel'

const MINE = 'GET /api/organization/spending/me'
const ALL = 'GET /api/organization/spending'
const USAGE = 'GET /api/organization/usage'
const INVOICE = 'Montants calculés par Forge. La facture du fournisseur fait foi.'

const as = (role: Role): ActiveOrganization => ({
  ...AS_MEMBER,
  role,
  permissions: PERMISSIONS_OF[role],
})
function open(organization: ActiveOrganization, routes: Record<string, Handler | Handler[]> = {}) {
  const spy = mockFetch({ [MINE]: json(MY_SPENDING), ...routes })
  render(<SpendingPanel organization={organization} />)
  return spy
}
const mine = () => screen.getByRole('region', { name: 'Ma dépense' })
/** « Reste » → « 6,47 $ ». */
const amount = async (term: string) =>
  (await within(mine()).findByText(term)).nextElementSibling?.textContent?.replace(/\s/g, ' ')

afterEach(() => vi.restoreAllMocks())

describe('SpendingPanel', () => {
  it.each(['member', 'guest'] as const)(
    'sa propre dépense, et rien de celle des autres [%s]',
    async (role) => {
      const spy = open(as(role))
      expect(screen.getByRole('heading', { level: 1, name: 'Dépenses' })).toBeInTheDocument()
      expect(await amount('Dépensé')).toBe('3,11 $')
      expect(await amount('Mis de côté')).toBe('0,42 $')
      // Never more than what is left.
      expect(await amount('Reste')).toBe('6,47 $')
      expect(await amount('Limite du mois')).toBe('10,00 $')
      expect(mine()).toHaveTextContent('Votre limite se renouvelle le 1er janvier.')
      expect(screen.getByText(INVOICE)).toBeInTheDocument()

      // AC-16: the overview is not even asked for.
      expect(calls(spy).map((c) => `${c.method} ${c.path}`)).toEqual([MINE])
      expect(callsTo(spy, MINE)[0].headers.get('X-Organization-Id')).toBe(AS_MEMBER.id)
      expect(screen.getAllByRole('region')).toEqual([mine()])
    },
  )

  it.each<[string, ActiveOrganization, number]>([
    ['Membre', as('member'), 1],
    ['Invité', as('guest'), 0],
    // The permission decides, never the role.
    ['Membre sans workflows:use', { ...as('member'), permissions: PERMISSIONS_OF.guest }, 0],
  ])('ce qu’un workflow met de côté, selon workflows:use [%s]', async (_, organization, count) => {
    open(organization)
    expect(await amount('Mis de côté')).toBe('0,42 $')
    expect(screen.queryAllByText(/Un workflow qui attend votre accord/)).toHaveLength(count)
  })

  it.each(['owner', 'admin'] as const)(
    "sa dépense, les limites et celle de chaque personne [%s]",
    async (role) => {
      open(as(role), { [ALL]: json(SPENDING) })
      expect(await amount('Dépensé')).toBe('3,11 $')
      expect(await screen.findByRole('textbox', { name: "Toute l'organisation" })).toHaveValue('50')
      expect(screen.getByRole('table', { name: 'Dépense par personne' })).toBeInTheDocument()
      expect(screen.getByText(INVOICE)).toBeInTheDocument()
    },
  )

  it("une permission décide, pas le rôle ; la vue d'ensemble en échec se redemande", async () => {
    // No role is in this case today: the permission alone decides.
    const permissions = AS_OWNER.permissions.filter((p) => p !== 'spending:manage')
    const spy = open({ ...AS_OWNER, permissions })
    await amount('Dépensé')
    expect(callsTo(spy, ALL)).toHaveLength(0)
    cleanup()
    vi.restoreAllMocks()

    open(AS_OWNER, { [ALL]: [apiError(500, 'internal_error'), json(SPENDING)] })
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('internal_error'))
    expect(await amount('Dépensé')).toBe('3,11 $')
    await userEvent.click(screen.getByRole('button', { name: 'Réessayer' }))
    expect(await screen.findByRole('table', { name: 'Dépense par personne' })).toBeInTheDocument()
  })

  // Spec 038 (FR-15, AC-10).
  it("l'usage du mois par mode et par modèles, lu à la demande", async () => {
    const usage: OrganizationUsage = {
      month: '2026-12-01',
      by_mode: [
        { mode: 'question', runs: 12, automatic: 9, cost_usd: 1.2 },
        { mode: 'choice', runs: 9, automatic: 0, cost_usd: 0.02 },
      ],
      by_models: [{ models: ['Gemini 3.5 Flash', 'Claude Opus 5.5'], runs: 12, cost_usd: 1.2 }],
    }
    const spy = open(AS_OWNER, { [ALL]: json(SPENDING), [USAGE]: json(usage) })
    await amount('Dépensé')
    expect(callsTo(spy, USAGE)).toHaveLength(0)

    await userEvent.click(screen.getByRole('button', { name: 'Par mode et par modèle' }))
    const rows = (table: HTMLElement) =>
      within(table)
        .getAllByRole('row')
        .map((row) => [...row.children].map((cell) => cell.textContent?.replace(/\s/g, ' ')))
    expect(rows(await screen.findByRole('table', { name: 'Usage par mode' }))).toEqual([
      ['Mode', 'Exécutions', 'Automatiques', 'Dépense'],
      ['Question sur documents', '12', '9', '1,20 $'],
      ['Choix du mode', '9', '0', '0,02 $'],
    ])
    expect(rows(screen.getByRole('table', { name: 'Usage par modèles' }))[1]).toEqual([
      'Gemini 3.5 Flash, Claude Opus 5.5',
      '12',
      '1,20 $',
    ])
  })

  it('chargement, puis une erreur, puis un nouvel essai', async () => {
    open(as('member'), { [MINE]: [apiError(500, 'internal_error'), json(MY_SPENDING)] })
    expect(within(mine()).getByRole('status')).toHaveTextContent('Chargement…')
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('internal_error'))
    await userEvent.click(screen.getByRole('button', { name: 'Réessayer' }))
    expect(await amount('Dépensé')).toBe('3,11 $')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('aucune dépense, et une limite à 0 $', async () => {
    const nothing = { ...MY_SPENDING, spent_usd: 0, reserved_usd: 0, limit_usd: 0, remaining_usd: 0 }
    open(as('guest'), { [MINE]: json(nothing) })
    expect(await within(mine()).findByText("Vous n'avez rien dépensé ce mois-ci.")).toBeVisible()
    expect(mine()).toHaveTextContent('Seuls les modèles gratuits sont utilisables')
    expect(await amount('Dépensé')).toBe('0,00 $')
  })
})
