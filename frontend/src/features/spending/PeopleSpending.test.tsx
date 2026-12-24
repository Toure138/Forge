import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type SpendingOverview, setCsrfToken } from '../../lib/api'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import {
  AS_OWNER,
  CAROLE,
  DAVE,
  HOSTILE_NAME,
  MY_SPENDING,
  SPENDING,
} from '../../test/fixtures'
import { SpendingPanel } from './SpendingPanel'

const MINE = 'GET /api/organization/spending/me'
const ALL = 'GET /api/organization/spending'
const limitOf = (userId: string) => `PUT /api/organization/members/${userId}/spending-limit`

/** Alice's screen (Owner), its table loaded. */
async function open(routes: Record<string, Handler | Handler[]> = {}) {
  const spy = mockFetch({ [MINE]: json(MY_SPENDING), [ALL]: json(SPENDING), ...routes })
  render(<SpendingPanel organization={AS_OWNER} />)
  await screen.findByRole('table', { name: 'Dépense par personne' })
  return spy
}
const section = () => screen.getByRole('region', { name: 'Dépense par personne' })
/** The table as it reads, row by row. */
const cells = () =>
  [...section().querySelectorAll('tr')].map((row) =>
    [...row.children].map((cell) => cell.textContent?.replace(/\s+/g, ' ').trim()),
  )
const edit = (name: string) => screen.getByRole('button', { name: `Modifier la limite de ${name}` })
const field = (name: string) => screen.getByRole('textbox', { name: `Limite particulière de ${name}` })
const save = () => userEvent.click(within(section()).getByRole('button', { name: 'Enregistrer' }))
const changed = (userId: string, limit_usd: number, particular: boolean): SpendingOverview => ({
  ...SPENDING,
  current: {
    ...SPENDING.current,
    people: SPENDING.current.people.map((p) =>
      p.user_id === userId ? { ...p, limit: { limit_usd, particular } } : p,
    ),
  },
})

beforeEach(() => setCsrfToken('csrf-alice'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('dépense par personne', () => {
  it('chaque personne, celles qui sont parties, et le total', async () => {
    await open()
    expect(cells()).toEqual([
      ['Personne', 'Dépense', 'Limite'],
      ['Alice Propriétaire', '0,00 $', '10,00 $ Modifier'],
      // Not nothing: never shown as such.
      ['Bob Admin', '0,01 $', '10,00 $ Modifier'],
      ['Carole Membre', '3,53 $', '10,00 $ Modifier'],
      ['Dave Invité', '4,50 $', '5,00 $ particulière Modifier'],
      ['Personnes parties', '1,20 $', ''],
      ['Total', '9,23 $', '50,00 $'],
    ])
    expect(section()).toHaveTextContent(/arrondi au centime supérieur.*différer/)
  })

  it('mois précédent : ni limite, ni bouton, ni ligne vide', async () => {
    await open()
    const months = within(section()).getByRole('group', { name: 'Mois affiché' })
    expect(within(months).getByRole('button', { name: 'Décembre 2026' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await userEvent.click(within(months).getByRole('button', { name: 'Novembre 2026' }))
    expect(cells()).toEqual([
      ['Personne', 'Dépense'],
      ['Alice Propriétaire', '6,00 $'],
      ['Bob Admin', '0,00 $'],
      ['Carole Membre', '1,25 $'],
      ['Dave Invité', '0,00 $'],
      ['Total', '7,25 $'],
    ])
    expect(within(section()).queryByRole('button', { name: /^Modifier/ })).toBeNull()
  })

  it("le total se compare au plafond, s'il est plus bas que la limite", async () => {
    await open({ [ALL]: json({ ...SPENDING, organization_cap_usd: 40 }) })
    expect(cells().at(-1)).toEqual(['Total', '9,23 $', '40,00 $'])
  })

  it('une limite plus haute pour une personne, au clavier seul', async () => {
    const route = limitOf(CAROLE.user_id)
    const spy = await open({
      [route]: noContent(),
      [ALL]: [json(SPENDING), json(changed(CAROLE.user_id, 25.5, true))],
    })
    const user = userEvent.setup()
    edit('Carole').focus()
    await user.keyboard('{Enter}')
    expect(field('Carole')).toHaveFocus()
    expect(field('Carole')).toHaveValue('10')
    // None yet: nothing to take away.
    expect(screen.queryByRole('button', { name: 'Retirer cette limite' })).toBeNull()
    await user.clear(field('Carole'))
    await user.keyboard('25,5{Enter}')

    expect(await within(section()).findByText('La limite de Carole est enregistrée.')).toHaveAttribute(
      'role',
      'status',
    )
    expect(callsTo(spy, route).map((c) => c.body)).toEqual([{ limit_usd: 25.5 }])
    expect(cells()[3]).toEqual(['Carole Membre', '3,53 $', '25,50 $ particulière Modifier'])
    expect(edit('Carole')).toHaveFocus()
    expect(screen.queryByRole('textbox', { name: /^Limite particulière/ })).toBeNull()
  })

  it('0 est une vraie limite, jamais un retrait', async () => {
    const route = limitOf(CAROLE.user_id)
    const spy = await open({ [route]: noContent() })
    await userEvent.click(edit('Carole'))
    await userEvent.clear(field('Carole'))
    await userEvent.type(field('Carole'), '0')
    await save()
    await within(section()).findByText('La limite de Carole est enregistrée.')
    expect(callsTo(spy, route).map((c) => c.body)).toEqual([{ limit_usd: 0 }])
  })

  it('retirer une limite particulière', async () => {
    const route = limitOf(DAVE.user_id)
    const spy = await open({
      [route]: noContent(),
      [ALL]: [json(SPENDING), json(changed(DAVE.user_id, 2, false))],
    })
    await userEvent.click(edit('Dave'))
    await userEvent.click(screen.getByRole('button', { name: 'Retirer cette limite' }))
    await within(section()).findByText(
      "La limite particulière de Dave est retirée : celle de son rôle s'applique.",
    )
    expect(callsTo(spy, route).map((c) => c.body)).toEqual([{ limit_usd: null }])
    expect(cells()[4]).toEqual(['Dave Invité', '4,50 $', '2,00 $ Modifier'])
    expect(edit('Dave')).toHaveFocus()
  })

  it('refus : le montant reste, avec son explication ; Échap ferme sans rien changer', async () => {
    const route = limitOf(CAROLE.user_id)
    const spy = await open({ [route]: apiError(422, 'limit_above_platform_cap') })
    await userEvent.click(edit('Carole'))
    await userEvent.clear(field('Carole'))
    await save()
    expect(field('Carole')).toHaveAccessibleDescription(/Saisissez un montant en dollars/)
    expect(callsTo(spy, route)).toHaveLength(0)

    await userEvent.type(field('Carole'), '500')
    await save()
    await vi.waitFor(() =>
      expect(within(section()).getByRole('alert')).toHaveTextContent(
        /Aucune limite ne peut dépasser 100,00\s\$/,
      ),
    )
    expect(field('Carole')).toHaveValue('500')
    expect(field('Carole')).toBeInvalid()
    expect(field('Carole')).toHaveAccessibleDescription(/Aucune limite ne peut dépasser/)

    await userEvent.type(field('Carole'), '{Escape}')
    expect(screen.queryByRole('textbox', { name: /^Limite particulière/ })).toBeNull()
    expect(edit('Carole')).toHaveFocus()
    expect(callsTo(spy, route)).toHaveLength(1)
  })

  it("une personne partie entre-temps : c'est dit, et le tableau est à jour", async () => {
    const people = SPENDING.current.people.filter((p) => p.user_id !== DAVE.user_id)
    const without = { ...SPENDING, current: { ...SPENDING.current, people, departed_usd: 5.7 } }
    await open({
      [limitOf(DAVE.user_id)]: apiError(404, 'not_found'),
      [ALL]: [json(SPENDING), json(without)],
    })
    await userEvent.click(edit('Dave'))
    await save()
    const alert = await within(section()).findByRole('alert')
    expect(alert).toHaveTextContent("Dave ne fait plus partie de l'organisation.")
    expect(alert).toHaveFocus()
    expect(cells().map(([name]) => name)).not.toContain('Dave Invité')
  })

  it('un nom piégé reste du texte', async () => {
    const people = [{ ...SPENDING.current.people[0], name: HOSTILE_NAME }]
    await open({ [ALL]: json({ ...SPENDING, current: { ...SPENDING.current, people } }) })
    expect(within(section()).getByText(HOSTILE_NAME)).toBeInTheDocument()
    expect(section().querySelector('a, img, script')).toBeNull()
  })
})
