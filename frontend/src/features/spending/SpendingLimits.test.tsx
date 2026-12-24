import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type SpendingOverview, setCsrfToken } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { type Handler, apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { AS_ADMIN, MY_SPENDING, SPENDING } from '../../test/fixtures'
import { SpendingPanel } from './SpendingPanel'

const MINE = 'GET /api/organization/spending/me'
const ALL = 'GET /api/organization/spending'
const SAVE = 'PUT /api/organization/spending/limits'
const TOO_HIGH = apiError(422, 'limit_above_platform_cap')
const ORGANIZATION = "Toute l'organisation"
const FORMAT = 'Saisissez un montant en dollars, par exemple 12,50.'

const withCap = (organization_cap_usd: number): SpendingOverview => ({
  ...SPENDING,
  organization_cap_usd,
})

/** Bob's screen (Admin), its limits loaded. */
async function open(routes: Record<string, Handler | Handler[]>) {
  const spy = mockFetch({ [MINE]: json(MY_SPENDING), [ALL]: json(SPENDING), ...routes })
  render(<SpendingPanel organization={AS_ADMIN} />)
  await screen.findByRole('textbox', { name: ORGANIZATION })
  return spy
}
const field = (name: string) => screen.getByRole('textbox', { name })
async function type(name: string, amount: string) {
  await userEvent.clear(field(name))
  if (amount !== '') await userEvent.type(field(name), amount)
}
const section = () => screen.getByRole('region', { name: "Limites de l'organisation" })
const save = () => userEvent.click(within(section()).getByRole('button', { name: 'Enregistrer' }))
const plain = (element: HTMLElement) => element.textContent?.replace(/\s/g, ' ')

beforeEach(() => setCsrfToken('csrf-bob'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe("limites de l'organisation", () => {
  it('le plafond est rappelé, et les trois montants partent ensemble', async () => {
    const limits = { organization_limit_usd: 50, member_limit_usd: 12.5, guest_limit_usd: 0 }
    const spy = await open({ [SAVE]: json({ ...SPENDING, limits }) })
    expect(plain(section())).toContain('100,00 $, le plafond fixé par la plateforme')
    expect(field('Chaque Membre')).toHaveAccessibleDescription(/Propriétaires et aux Admins/)

    await type('Chaque Membre', '12,50')
    await type('Chaque Invité', '0')
    await save()

    expect(await within(section()).findByText(/^Limites enregistrées/)).toHaveAttribute(
      'role',
      'status',
    )
    expect(callsTo(spy, SAVE).map((c) => c.body)).toEqual([limits])
    expect(field('Chaque Membre')).toHaveValue('12,50')
    expect(field('Chaque Invité')).toHaveValue('0')
    // My own limit may have changed too.
    await vi.waitFor(() => expect(callsTo(spy, MINE)).toHaveLength(2))
  })

  it("refus au-dessus du plafond : les champs trop hauts sont désignés, rien n'est perdu", async () => {
    const spy = await open({ [SAVE]: [TOO_HIGH, json(SPENDING)] })
    await type(ORGANIZATION, '250')
    await type('Chaque Membre', '150')
    await type('Chaque Invité', '3')
    await save()

    expect(plain(await within(section()).findByRole('alert'))).toBe(
      "Rien n'a été enregistré. Aucune limite ne peut dépasser 100,00 $, le plafond fixé par la plateforme. À corriger : « Toute l'organisation », « Chaque Membre ».",
    )
    expect(field(ORGANIZATION)).toHaveFocus()
    expect([ORGANIZATION, 'Chaque Membre', 'Chaque Invité'].map((n) => field(n))).toEqual([
      expect.objectContaining({ value: '250', ariaInvalid: 'true' }),
      expect.objectContaining({ value: '150', ariaInvalid: 'true' }),
      expect.objectContaining({ value: '3', ariaInvalid: 'false' }),
    ])
    expect(field('Chaque Membre')).toHaveAccessibleDescription(/Trop haut : 100,00\s\$ au plus\./)

    await type(ORGANIZATION, '100')
    await type('Chaque Membre', '20')
    await save()
    expect(await within(section()).findByText(/^Limites enregistrées/)).toBeInTheDocument()
    expect(within(section()).queryByRole('alert')).not.toBeInTheDocument()
    expect(callsTo(spy, SAVE)).toHaveLength(2)
  })

  it('plafond baissé sous une limite enregistrée : expliqué avant même le refus', async () => {
    await open({ [ALL]: json(withCap(40)), [SAVE]: TOO_HIGH })
    expect(field(ORGANIZATION)).toHaveAccessibleDescription(
      /Cette limite dépasse le plafond, qui est maintenant de 40,00\s\$ et s'applique à sa place\. Baissez-la pour pouvoir enregistrer\./,
    )
    expect(field('Chaque Membre')).toBeValid()

    // Another limit, itself fine, cannot be changed alone.
    await type('Chaque Invité', '1')
    await save()
    expect(plain(await within(section()).findByRole('alert'))).toContain(
      "À corriger : « Toute l'organisation ».",
    )
    expect(field('Chaque Invité')).toHaveValue('1')
  })

  it("plafond baissé depuis l'ouverture de l'écran : le refus donne le nouveau", async () => {
    await open({ [ALL]: [json(SPENDING), json(withCap(40))], [SAVE]: TOO_HIGH })
    await type(ORGANIZATION, '60')
    await save()
    expect(plain(await within(section()).findByRole('alert'))).toContain('40,00 $, le plafond')
    expect(field(ORGANIZATION)).toHaveValue('60')
    expect(field(ORGANIZATION)).toBeInvalid()
  })

  it.each(['', '-1', '1,234', 'dix'])('montant « %s » : rien ne part', async (amount) => {
    const spy = await open({})
    await type('Chaque Invité', amount)
    await save()
    expect(within(section()).getByRole('alert')).toHaveTextContent(
      "Rien n'a été enregistré. À corriger : « Chaque Invité ».",
    )
    expect(field('Chaque Invité')).toHaveFocus()
    expect(field('Chaque Invité')).toHaveAccessibleDescription(new RegExp(FORMAT))
    expect(callsTo(spy, SAVE)).toHaveLength(0)
  })

  it('une panne : son message, et les montants restent', async () => {
    await open({ [SAVE]: apiError(500, 'internal_error') })
    await type(ORGANIZATION, '80')
    await save()
    expect(await within(section()).findByRole('alert')).toHaveTextContent(
      messageFor('internal_error'),
    )
    expect(field(ORGANIZATION)).toHaveValue('80')
  })
})
