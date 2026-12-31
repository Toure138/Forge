import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { type EmailRule, setCsrfToken } from '../../lib/api'
import { callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { HOSTILE_NAME } from '../../test/fixtures'
import { MailRulesSettings } from '../organizations/MailRulesSettings'
import { MyEmailRules } from './MyEmailRules'

/** My rules, and those of an organization in numbers (spec 045, FR-9, FR-11, FR-12). */
const MINE = 'GET /api/email-rules'
const ALL = 'GET /api/organization/mail-rules'

const rule: EmailRule = {
  id: 'r-1',
  method_id: 'm-1',
  method: `Relance ${HOSTILE_NAME}`,
  status: 'active',
  reason: null,
  per_sending: 10,
  per_day: 20,
  every_days: 7,
  created_at: '2026-12-01T10:00:00Z',
  ends_at: '2027-02-01T10:00:00Z',
  ended_at: null,
  sent_total: 12,
  last_sent_at: '2026-12-20T10:00:00Z',
  left: 20,
  subject: 'Frais',
  text: 'Bonjour {Nom}',
  recipients: [],
  sources: [{ name: 'eleves.xlsx', knowledge_base: 'Scolarité' }],
  steps: ['Garder Reste > 0'],
}
const over: EmailRule = {
  ...rule, status: 'ended', reason: 'person', ended_at: '2026-12-21T10:00:00Z',
  subject: null, text: null, sources: [], steps: [],
}
const theirs = {
  id: 'r-1', author: 'Carole', status: 'active' as const, reason: null,
  created_at: rule.created_at, ends_at: rule.ends_at, ended_at: null, sent_total: 12,
  last_sent_at: rule.last_sent_at,
}

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

it('dit ce que fait chaque règle, en texte simple, et la coupe (AC-9)', async () => {
  const spy = mockFetch({
    [MINE]: [json({ allowed: true, rules: [rule] }), json({ allowed: true, rules: [over] })],
    'DELETE /api/email-rules/r-1': noContent(),
  })
  render(<MyEmailRules orgId="org-acme" />)
  expect(await screen.findByText(`Relance ${HOSTILE_NAME}`)).toBeVisible()
  expect(screen.getByText(/^12 messages envoyés, le dernier le/)).toBeVisible()
  expect(screen.getByText("Encore 20 aujourd'hui au plus")).toBeVisible()
  expect(screen.getByText('Bonjour {Nom}')).toBeInTheDocument()
  expect(document.querySelector('img, script')).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: /^Couper l'envoi automatique/ }))
  expect(await screen.findByText('Terminé : coupé par son auteur')).toBeVisible()
  expect(screen.queryByRole('button')).toBeNull()
  expect(callsTo(spy, 'DELETE /api/email-rules/r-1')).toHaveLength(1)
})

it('un seul bouton coupe toutes mes règles (AC-9)', async () => {
  const spy = mockFetch({
    [MINE]: [json({ allowed: true, rules: [rule] }), json({ allowed: true, rules: [over] })],
    'POST /api/email-rules/stop-all': json({ allowed: true, rules: [over] }),
  })
  render(<MyEmailRules orgId="org-acme" />)
  await userEvent.click(
    await screen.findByRole('button', { name: 'Couper tous mes envois automatiques' }),
  )
  expect(await screen.findByText(/^Terminé/)).toBeVisible()
  expect(callsTo(spy, 'POST /api/email-rules/stop-all')).toHaveLength(1)
})

it("sans règle, rien ne s'affiche", async () => {
  const spy = mockFetch({ [MINE]: json({ allowed: true, rules: [] }) })
  const { container } = render(<MyEmailRules orgId="org-acme" />)
  await vi.waitFor(() => expect(callsTo(spy, MINE)).toHaveLength(1))
  expect(container).toBeEmptyDOMElement()
})

it("l'organisation voit des nombres, permet et coupe tout (AC-11)", async () => {
  const ended = { ...theirs, status: 'ended', reason: 'administrator' }
  const spy = mockFetch({
    [ALL]: json({ allowed: true, rules: [theirs] }),
    'POST /api/organization/mail-rules/stop-all': json({ allowed: true, rules: [ended] }),
    'PUT /api/organization/mail-rules': json({ allowed: false, rules: [ended] }),
  })
  render(<MailRulesSettings orgId="org-acme" />)
  expect(await screen.findByText(/^Carole : actif, 12 envoyés, fin le/)).toBeVisible()
  await userEvent.click(screen.getByRole('button', { name: 'Couper tous les envois automatiques' }))
  expect(await screen.findByText(/terminé \(coupé par un administrateur\)/)).toBeVisible()
  await userEvent.click(screen.getByRole('checkbox'))
  expect(callsTo(spy, 'PUT /api/organization/mail-rules')[0].body).toEqual({ allowed: false })
  expect(screen.getByRole('checkbox')).not.toBeChecked()
})
