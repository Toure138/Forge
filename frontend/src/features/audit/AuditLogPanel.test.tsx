import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AuditEvent } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { AuditLogPanel } from './AuditLogPanel'
import { ACTION_LABELS, detailLines, targetLabel } from './auditFormat'

const CAROLE_ID = '33333333-3333-4333-8333-333333333333'

const event = (id: number, fields: Partial<AuditEvent>): AuditEvent => ({
  id,
  occurred_at: '2026-11-24T10:15:00Z',
  actor: { user_id: 'u-bob', name: 'Bob' },
  action: 'organization.created',
  target_type: 'organization',
  target_id: 'org-acme',
  outcome: 'success',
  details: {},
  ...fields,
})

const ROLE_CHANGED = event(12, {
  action: 'member.role_changed',
  target_type: 'member',
  target_id: CAROLE_ID,
  details: { from_role: 'member', to_role: 'guest' },
})
const DENIED = event(11, {
  occurred_at: '2026-11-24T09:00:00Z',
  actor: { user_id: CAROLE_ID, name: 'Carole' },
  action: 'permission.denied',
  outcome: 'denied',
  details: { permission: 'members:manage' },
})
const LAST_OWNER = event(10, {
  actor: { user_id: null, name: null },
  action: 'member.left',
  target_type: 'member',
  target_id: 'u-alice',
  outcome: 'denied',
  details: { role: 'owner', reason: 'last_owner' },
})
const RENAMED = event(6, {
  action: 'organization.renamed',
  details: { from_name: 'Acme', to_name: 'Acme SA' },
})

const table = () => screen.getByRole('table', { name: "Journal d'audit" })
const row = (text: RegExp) => within(table()).getByRole('row', { name: text })

afterEach(() => vi.restoreAllMocks())

describe('AuditLogPanel', () => {
  it('renders events with actor, action, target, date and outcome', async () => {
    const spy = mockFetch({
      'GET /api/organization/audit': json({
        items: [ROLE_CHANGED, DENIED, LAST_OWNER],
        next_before_id: null,
      }),
    })
    render(<AuditLogPanel orgId="org-acme" />)

    expect(screen.getByText('Chargement du journal…')).toBeInTheDocument()
    const changed = await screen.findByRole('row', { name: /Rôle modifié/ })
    expect(changed).toHaveTextContent('Bob')
    expect(changed).toHaveTextContent('Membre → Invité')
    expect(changed).toHaveTextContent(`Membre ${CAROLE_ID.slice(0, 8)}`)
    expect(changed).toHaveTextContent('Réussi')
    const time = within(changed).getByText(formatDateTime(ROLE_CHANGED.occurred_at))
    expect(time).toHaveAttribute('datetime', ROLE_CHANGED.occurred_at)

    const denied = row(/Permission refusée/)
    expect(denied).toHaveTextContent('Carole')
    expect(denied).toHaveTextContent('Refusé')
    expect(denied).toHaveTextContent('Permission : gérer les membres')
    expect(denied).toHaveTextContent('Organisation')

    const left = row(/Départ/)
    expect(left).toHaveTextContent('Inconnu')
    expect(left).toHaveTextContent('Rôle : Propriétaire')
    expect(left).toHaveTextContent('Motif : dernier Propriétaire')

    expect(screen.queryByRole('button', { name: 'Plus ancien' })).not.toBeInTheDocument()
    const [first] = callsTo(spy, 'GET /api/organization/audit')
    expect(first.headers.get('X-Organization-Id')).toBe('org-acme')
    expect(first.query.has('before_id')).toBe(false)
  })

  it('affiche Règles de modèles modifiées avec avant / après', async () => {
    mockFetch({
      'GET /api/organization/audit': json({
        items: [
          event(20, {
            action: 'models.rules_updated',
            details: {
              from_allowed_model_ids: 'anthropic:claude-opus-5-5',
              from_default_model_id: 'anthropic:claude-opus-5-5',
              to_allowed_model_ids: 'anthropic:claude-opus-5-5,google_genai:gemini-3.5-flash',
              to_default_model_id: 'google_genai:gemini-3.5-flash',
            },
          }),
          // AC-13: Carole's refused attempt.
          event(19, {
            actor: { user_id: CAROLE_ID, name: 'Carole' },
            action: 'permission.denied',
            outcome: 'denied',
            details: { permission: 'models:manage' },
          }),
        ],
        next_before_id: null,
      }),
    })
    render(<AuditLogPanel orgId="org-acme" />)

    const rules = await screen.findByRole('row', { name: /Règles de modèles modifiées/ })
    expect(rules).toHaveTextContent('Bob')
    expect(rules).toHaveTextContent(
      'Modèles autorisés : anthropic:claude-opus-5-5 → anthropic:claude-opus-5-5, google_genai:gemini-3.5-flash',
    )
    expect(rules).toHaveTextContent(
      'Modèle par défaut : anthropic:claude-opus-5-5 → google_genai:gemini-3.5-flash',
    )
    expect(rules).not.toHaveTextContent(/from_|to_/)
    expect(row(/Permission refusée/)).toHaveTextContent('Permission : gérer les modèles')
  })

  it("affiche Exécution d'agent avec modèle et résultat", async () => {
    const run = (id: number, outcome: AuditEvent['outcome'], details: AuditEvent['details']) =>
      event(id, {
        actor: { user_id: CAROLE_ID, name: 'Carole' },
        action: 'agent.run',
        target_type: 'agent',
        target_id: 'assistant',
        outcome,
        details,
      })
    mockFetch({
      'GET /api/organization/audit': json({
        items: [
          run(34, 'success', {
            model_id: 'google_genai:gemini-3.5-flash',
            provider: 'google_genai',
            mode: 'stream',
            result: 'completed',
          }),
          run(33, 'error', {
            model_id: 'anthropic:claude-opus-5-5',
            provider: 'anthropic',
            mode: 'invoke',
            result: 'provider_error',
            category: 'rate_limit',
          }),
          run(32, 'denied', {
            model_id: 'openai:gpt-5.5',
            provider: 'openai',
            mode: 'stream',
            result: 'refused',
            reason: 'model_not_allowed',
          }),
          run(31, 'denied', {
            model_id: null,
            provider: null,
            mode: 'stream',
            result: 'refused',
            reason: 'no_usable_model',
          }),
        ],
        next_before_id: null,
      }),
    })
    render(<AuditLogPanel orgId="org-acme" />)

    await screen.findByRole('table', { name: "Journal d'audit" })
    const [completed, failed, refused, none] = within(table()).getAllByRole('row', {
      name: /Exécution d'agent/,
    })
    expect(completed).toHaveTextContent('Carole')
    expect(completed).toHaveTextContent('Agent assistant')
    expect(completed).toHaveTextContent('Réussi')
    expect(completed).toHaveTextContent('Modèle : google_genai:gemini-3.5-flash (Google)')
    expect(completed).toHaveTextContent('Mode : en flux')
    expect(completed).toHaveTextContent('Résultat : terminée')

    expect(failed).toHaveTextContent('Erreur')
    expect(failed).toHaveTextContent('Modèle : anthropic:claude-opus-5-5 (Anthropic)')
    expect(failed).toHaveTextContent('Mode : réponse complète')
    expect(failed).toHaveTextContent('Résultat : erreur du fournisseur')
    expect(failed).toHaveTextContent('Catégorie : limite de débit')

    expect(refused).toHaveTextContent('Refusé')
    expect(refused).toHaveTextContent('Modèle : openai:gpt-5.5 (OpenAI)')
    expect(refused).toHaveTextContent('Résultat : refusée')
    expect(refused).toHaveTextContent('Motif : modèle non autorisé')

    expect(none).toHaveTextContent('Motif : aucun modèle utilisable')
    expect(none).not.toHaveTextContent('Modèle :')
    for (const r of [completed, failed, refused, none]) {
      expect(r).not.toHaveTextContent(/model_id|provider|result|reason|category/)
    }
  })

  it('loads older events with before_id', async () => {
    const spy = mockFetch({
      'GET /api/organization/audit': [
        json({ items: [ROLE_CHANGED, DENIED], next_before_id: 11 }),
        json({ items: [RENAMED], next_before_id: null }),
      ],
    })
    render(<AuditLogPanel orgId="org-acme" />)

    await userEvent.click(await screen.findByRole('button', { name: 'Plus ancien' }))

    const renamed = await screen.findByRole('row', { name: /Organisation renommée/ })
    expect(renamed).toHaveTextContent('« Acme » → « Acme SA »')
    expect(row(/Rôle modifié/)).toBeInTheDocument()
    expect(callsTo(spy, 'GET /api/organization/audit')[1].query.get('before_id')).toBe('11')
    expect(screen.queryByRole('button', { name: 'Plus ancien' })).not.toBeInTheDocument()
  })

  it('shows empty state', async () => {
    mockFetch({ 'GET /api/organization/audit': json({ items: [], next_before_id: null }) })
    render(<AuditLogPanel orgId="org-acme" />)

    expect(await screen.findByText('Aucun événement dans le journal.')).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('shows translated error', async () => {
    mockFetch({ 'GET /api/organization/audit': apiError(403, 'permission_denied') })
    render(<AuditLogPanel orgId="org-acme" />)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Vous n'avez pas la permission d'effectuer cette action.",
    )
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
  })

  it('keeps the loaded events when an older page fails', async () => {
    mockFetch({
      'GET /api/organization/audit': [
        json({ items: [ROLE_CHANGED], next_before_id: 12 }),
        apiError(503, 'unavailable'),
      ],
    })
    render(<AuditLogPanel orgId="org-acme" />)

    await userEvent.click(await screen.findByRole('button', { name: 'Plus ancien' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Une erreur est survenue.')
    expect(row(/Rôle modifié/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Plus ancien' })).toBeEnabled()
  })
})

describe('targetLabel', () => {
  // Spec 004 (provisional labels, brought forward in T005; detailed display in T070).
  it.each([
    ['knowledge_base', 'Base de connaissances'],
    ['document', 'Document'],
  ] as const)('labels a %s target with its type and the start of its id', (type, label) => {
    const target = event(20, { target_type: type, target_id: '1a2b3c4d-0000-4000-8000-000000000000' })
    expect(targetLabel(target)).toBe(`${label} 1a2b3c4d`)
  })
})

describe('detailLines', () => {
  // Spec 004, T019: provisional labels of the new organization permissions (detailed display in
  // T070).
  it.each([
    ['knowledge_bases:use', 'utiliser les bases de connaissances'],
    ['knowledge_bases:administer', 'administrer les bases de connaissances'],
  ] as const)('labels the refused permission %s', (permission, label) => {
    expect(detailLines({ permission })).toEqual([`Permission : ${label}`])
  })
})

describe('ACTION_LABELS', () => {
  // Spec 004, T020: provisional labels of the new actions (each action and its display in T070).
  it.each([
    ['knowledge_base.created', 'Base de connaissances créée'],
    ['knowledge_base.access_denied', 'Accès à une base refusé (non membre)'],
    ['knowledge_base.admin_access', 'Accès administrateur à une base'],
    ['kb_member.lost', "Adhésion à une base perdue (départ de l'organisation)"],
    ['document.uploaded', 'Document déposé'],
  ] as const)('labels %s', (action, label) => {
    expect(ACTION_LABELS[action]).toBe(label)
  })
})
