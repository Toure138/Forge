import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { type RuleDraft, setCsrfToken } from '../../lib/api'
import { type Handler, apiError, callsTo, json, jsonResponse, mockFetch } from '../../test/fetch'
import { HOSTILE_NAME } from '../../test/fixtures'
import { MISSION } from '../../test/mission'
import { EmailRuleForm } from './EmailRuleForm'

/** « Automatiser ces envois » (spec 045, FR-1 to FR-3). */
const DRAFT = 'GET /api/email-rules/draft'
const TRIAL = 'POST /api/email-rules/trial'
const ACTIVATE = 'POST /api/email-rules'
const SESSION = 'GET /api/auth/session'

const draft: RuleDraft = {
  method: 'Relance des frais',
  subject: 'Frais de {Nom}',
  text: 'Bonjour {Nom},\nil reste {Reste}.',
  places: [{ name: 'Nom', kind: 'name' }, { name: 'Reste', kind: 'number' }],
  columns: ['Nom', 'Reste', 'Échéance'],
  recipients: [],
  sources: [{ name: `eleves ${HOSTILE_NAME}`, knowledge_base: 'Scolarité' }],
  steps: ['Garder les lignes où Reste > 0'],
  most: 30,
  replaces: false,
}
const trial = {
  emails: [{ to: 'awa@ecole.example', subject: 'Frais de Awa', text: `Bonjour ${HOSTILE_NAME}` }],
  waiting: [{ to: 'ali@ecole.example', subject: 'Frais de ?', text: 'Bonjour ?' }],
  soon: 2,
  set_aside: 1,
  digest: 'd-1',
}
const made = { id: 'r-1', ends_at: '2027-03-01T10:00:00Z' }

function show(routes: Record<string, Handler | Handler[]> = {}) {
  const spy = mockFetch({
    [DRAFT]: json(draft), [TRIAL]: json(trial), [ACTIVATE]: json(made, 201), ...routes,
  })
  const onClose = vi.fn()
  render(<EmailRuleForm orgId="org-acme" missionId={MISSION} version={4} onClose={onClose} />)
  return { spy, onClose }
}
const press = (name: string) => userEvent.click(screen.getByRole('button', { name }))

beforeEach(() => setCsrfToken('csrf-old'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

it("montre tout, essaie, puis active exactement l'essai affiché (AC-1, AC-2)", async () => {
  const { spy } = show()
  expect(await screen.findByLabelText('Texte')).toHaveValue(draft.text)
  expect(screen.getByText(`eleves ${HOSTILE_NAME} (Scolarité)`)).toBeVisible()
  expect(screen.getByText('Garder les lignes où Reste > 0')).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Activer' })).toBeNull()

  await press('Essayer')
  const leaving = await screen.findByRole('list', { name: '1 message sans clic' })
  expect(within(leaving).getByText(`Bonjour ${HOSTILE_NAME}`)).toBeVisible()
  expect(screen.getByRole('list', { name: '1 message à confirmer' })).toBeVisible()
  expect(screen.getByText('2 déjà écrit récemment')).toBeVisible()
  expect(document.querySelector('img, script')).toBeNull()

  await press('Activer')
  expect(await screen.findByRole('status')).toHaveTextContent(/^Activé jusqu'à/)
  const terms = {
    mission_id: MISSION, version: 4, subject: draft.subject, text: draft.text,
    places: draft.places, per_sending: 30, per_day: 30, every_days: 7, days: 60,
  }
  expect(callsTo(spy, TRIAL)[0].body).toEqual(terms)
  expect(callsTo(spy, ACTIVATE)[0].body).toEqual({ ...terms, digest: 'd-1' })
})

it('tout changement retire l’essai ; une nouvelle valeur demande son genre', async () => {
  const { spy } = show()
  await screen.findByLabelText('Texte')
  await press('Essayer')
  await screen.findByRole('button', { name: 'Activer' })
  await userEvent.type(screen.getByLabelText('Texte'), ' Avant le {{Échéance}.')
  expect(screen.queryByRole('button', { name: 'Activer' })).toBeNull()
  await userEvent.selectOptions(screen.getByLabelText('Échéance'), 'Une date')
  await press('Essayer')
  await screen.findByRole('button', { name: 'Activer' })
  expect(callsTo(spy, TRIAL)[1].body).toMatchObject({
    places: [...draft.places, { name: 'Échéance', kind: 'date' }],
  })
})

it('dit ce qui manque, et ne demande rien pour une limite impossible', async () => {
  const { spy } = show({
    [TRIAL]: () =>
      jsonResponse({ code: 'rule_incomplete', message: 'x', reason: 'nothing' }, 422),
  })
  const most = await screen.findByLabelText('Messages par envoi')
  await userEvent.clear(most)
  await userEvent.type(most, '31')
  await press('Essayer')
  expect(screen.getByRole('alert')).toHaveTextContent('Messages par envoi : de 1 à 30.')
  expect(callsTo(spy, TRIAL)).toHaveLength(0)
  await userEvent.clear(most)
  await userEvent.type(most, '5')
  await press('Essayer')
  expect(await screen.findByRole('alert')).toHaveTextContent('Aucun message ne partirait')
})

it('une connexion trop ancienne : on se reconnecte à côté, rien n’est perdu (AC-3)', async () => {
  const { spy } = show({
    [ACTIVATE]: [apiError(403, 'recent_login_required'), json(made, 201)],
    [SESSION]: json({ user: null, csrf_token: 'csrf-new', expires_at: '2027-01-01T00:00:00Z' }),
  })
  await screen.findByLabelText('Texte')
  await press('Essayer')
  await screen.findByRole('button', { name: 'Activer' })
  await press('Activer')
  const link = await screen.findByRole('link', { name: 'Se reconnecter' })
  expect(link).toHaveAttribute('target', '_blank')
  expect(screen.getByLabelText('Texte')).toHaveValue(draft.text)
  await press('Activer')
  expect(await screen.findByRole('status')).toHaveTextContent(/^Activé/)
  expect(callsTo(spy, ACTIVATE)[1].headers.get('X-CSRF-Token')).toBe('csrf-new')
})

it('des messages qui ont changé depuis l’essai : un autre essai', async () => {
  show({ [ACTIVATE]: apiError(409, 'rule_changed') })
  await screen.findByLabelText('Texte')
  await press('Essayer')
  await screen.findByRole('button', { name: 'Activer' })
  await press('Activer')
  expect(await screen.findByRole('alert')).toHaveTextContent('Refaites un essai')
  expect(screen.getByRole('button', { name: 'Essayer' })).toBeVisible()
})

it('trop tôt : le refus est dit, sans formulaire', async () => {
  const { onClose } = show({ [DRAFT]: apiError(409, 'rule_too_early') })
  expect(await screen.findByRole('alert')).toHaveTextContent('deux lots')
  expect(screen.queryByLabelText('Texte')).toBeNull()
  await press('Fermer')
  expect(onClose).toHaveBeenCalled()
})
