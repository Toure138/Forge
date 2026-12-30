import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { type FakeTab, fakeChrome } from '../test/chrome'
import { ACTING, CRM, FILLED, FORM_ELEMENTS, actionOf, actionRoutes, proposalOf, seenAs } from '../test/copilot'
import { type Handler, callsTo, json, mockFetch } from '../test/fetch'
import type { CopilotActionsProposal } from './copilotApi'
import { CopilotPanel } from './CopilotPanel'
import type { Order } from './hands'

const DONE = 'POST /api/copilot/actions/done'
const LATER = { timeout: 3_000 }

afterEach(() => {
  cleanup() // before `chrome` goes
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

async function opened(
  proposal: CopilotActionsProposal = FILLED,
  tab: Partial<FakeTab> = {},
  routes: Record<string, Handler | Handler[]> = {},
) {
  const user = userEvent.setup()
  const browser = fakeChrome({ 1: { url: CRM, elements: FORM_ELEMENTS, ...tab } })
  await browser.local.set({ link: 'the-token', levels: { 'crm.example.com': 'standard' } })
  await browser.session.set({ gesture: { tabId: 1, at: 1 } })
  const spy = mockFetch(actionRoutes(proposal, routes))
  render(<CopilotPanel />)
  await screen.findByText('crm.example.com')
  await screen.findByRole('combobox', { name: 'Modèle' })
  return { user, browser, spy }
}
async function proposed(...given: Parameters<typeof opened>) {
  const all = await opened(...given)
  await all.user.type(screen.getByLabelText('Votre question'), 'Remplis la fiche')
  await all.user.click(screen.getByRole('button', { name: 'Agir sur la page' }))
  await screen.findByRole('heading', { name: /geste/ })
  return { ...all, panel: within(screen.getByRole('region', { name: 'Action sur la page' })) }
}

it('au clavier : lire, corriger, retirer, accepter, confirmer (AC-12)', async () => {
  const fields = [{ ...seenAs(1, 'text', 'Nom', { value: 'Ocelot' }) }]
  const answers = (order: Order) =>
    order.do === 'form' ? { to: 'ailleurs.example', fields, more: 3, hidden: 2 } : order.do === 'said' ? ['Bien reçu'] : undefined
  const { user, browser, panel, spy } = await proposed(FILLED, { answers })
  expect(screen.getByRole('heading', { name: '3 gestes proposés' })).toHaveFocus()
  expect(screen.queryByRole('textbox', { name: 'Votre question' })).toBeNull()
  expect(panel.getByText('Avant : TEMOIN-ANCIEN')).toBeVisible()
  expect(panel.getByText('Votre demande')).toBeVisible()
  await user.click(panel.getByText('Fiche.pdf'))
  expect(panel.getByText('Madame Pangolin')).toBeVisible()
  expect(panel.getByText('Confirmation à part')).toBeVisible()

  const name = panel.getByRole('textbox', { name: 'Nom' })
  await user.clear(name)
  await user.type(name, 'Ocelot')
  panel.getByRole('button', { name: 'Retirer Civilité' }).focus()
  await user.keyboard('{Enter}')
  panel.getByRole('button', { name: 'Remplir 1 champ' }).focus()
  await user.keyboard('{Enter}')

  const title = await screen.findByRole('heading', { name: 'Cliquer sur « Envoyer » ?' })
  expect(title).toHaveFocus()
  expect(panel.getByText('Envoyé à un autre site : ailleurs.example')).toBeVisible()
  expect(panel.getByText('2 champs cachés')).toBeVisible()
  expect(panel.getByText('3 autres champs remplis')).toBeVisible()
  expect(within(panel.getByLabelText('Ce qui est dans la page')).getByText('Ocelot')).toBeVisible()
  // A key too many confirms nothing.
  await user.keyboard('{Enter}')
  expect(title).toBeVisible()
  panel.getByRole('button', { name: 'Confirmer' }).focus()
  await user.keyboard('{Enter}')

  expect(await screen.findByRole('heading', { name: 'Terminé' }, LATER)).toHaveFocus()
  expect(panel.getByText('« Bien reçu »')).toBeVisible()
  expect(panel.queryByRole('button', { name: 'Remettre comme avant' })).toBeNull()
  expect(browser.orders.filter((o) => o.do === 'act')).toMatchObject([{ n: 1, value: 'Ocelot' }, { n: 3 }])
  expect(callsTo(spy, DONE)[0].body).toMatchObject({ filled: 1, chosen: 0, clicked: 1, confirmed: 1 })
  await user.click(panel.getByRole('button', { name: 'Terminer' }))
  expect(screen.getByText('Aucune page partagée')).toBeVisible()
})

it('ce qui est à vérifier et à faire soi-même se dit ; un nom piégé reste du texte', async () => {
  const label = '<b>Payer</b>'
  await proposed(proposalOf([actionOf(1, 'fill', 'x', { origin: 'page', flagged: true })], [4]), {
    elements: [seenAs(1, 'text', 'Nom'), seenAs(4, 'button', label)],
  })
  expect(screen.getByText('La page')).toBeVisible()
  expect(screen.getByText('À vérifier')).toBeVisible()
  expect(screen.getByRole('heading', { name: 'À faire vous-même' })).toBeVisible()
  expect(within(screen.getByRole('region', { name: 'Action sur la page' })).getByText(label)).toBeVisible()
  expect(document.querySelector('b')).toBeNull()
})

it('une valeur que le copilote n’écrit pas bloque l’accord, et le dit', async () => {
  const { user, browser, panel } = await proposed(proposalOf([actionOf(1, 'fill', 'x')]))
  const name = panel.getByRole('textbox', { name: 'Nom' })
  await user.clear(name)
  await user.type(name, 'FR76 3000 6000 0112 3456 7890 189')
  expect(panel.getByRole('alert')).toHaveTextContent('ne peut pas être écrite')
  expect(name).toHaveAccessibleDescription(/ne peut pas être écrite/)
  await user.click(panel.getByRole('button', { name: 'Remplir 1 champ' }))
  expect(browser.orders.some((order) => order.do === 'act')).toBe(false)
})

it('annuler ne change rien, et la page reste partagée', async () => {
  const { user, browser, panel, spy } = await proposed()
  await user.click(panel.getByRole('button', { name: 'Annuler' }))
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Action sur la page' })).toBeNull())
  expect(callsTo(spy, DONE)[0].body).toMatchObject({ filled: 0, ending: 'declined' })
  expect(browser.orders.some((order) => order.do === 'act')).toBe(false)
  expect(screen.getByText('crm.example.com')).toBeVisible()
})

it('remet comme avant, et le dit', async () => {
  const { user, panel } = await proposed(proposalOf([actionOf(1, 'fill', 'Pangolin')]))
  await user.click(panel.getByRole('button', { name: 'Remplir 1 champ' }))
  await user.click(await panel.findByRole('button', { name: 'Remettre comme avant' }))
  expect(await panel.findByText('1 valeur remise')).toBeVisible()
})

it('« Voir ce qui part » montre aussi les champs ; un ancien lien se relie de nouveau', async () => {
  const { user } = await opened()
  await user.click(screen.getByText('Voir ce qui part'))
  const list = within(screen.getByRole('list', { name: 'Champs et boutons qui partent' }))
  expect(list.getByText('Civilité (—, Madame, Monsieur)')).toBeVisible()
  cleanup()
  await opened(FILLED, {}, {
    'GET /api/copilot/setup': json({ ...ACTING, may_act: false, needs_new_link: true }),
  })
  expect(screen.getByText(/Reliez de nouveau ce navigateur/)).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Agir sur la page' })).toBeNull()
})

it('un site permis à Chrome se retire dans les réglages (AC-10)', async () => {
  const { user, browser } = await opened()
  await browser.permissions.request({ origins: ['https://crm.example.com/*'] })
  await user.click(screen.getByText('Réglages'))
  await user.click(await screen.findByRole('button', { name: 'Retirer https://crm.example.com' }))
  expect(browser.permissions.remove).toHaveBeenCalledWith({ origins: ['https://crm.example.com/*'] })
  await waitFor(() => expect(screen.queryByText("Sites où j'ai permis d'agir")).toBeNull())
})
