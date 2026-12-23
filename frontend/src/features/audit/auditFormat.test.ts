import { describe, expect, it } from 'vitest'
import type { AuditAction, AuditDetailValue, AuditEvent } from '../../lib/api'
import { type AuditEntry, detailLines, targetLabel } from './auditFormat'

const entry = (action: AuditAction, details: Record<string, AuditDetailValue>): AuditEntry => ({
  action,
  target_type: action === 'agent.run' ? 'agent' : null,
  target_id: action === 'agent.run' ? 'rag' : null,
  details,
  subject: null,
})

describe('detailLines', () => {
  // Spec 007, AC-22 (QP3): the keys written by `search.origin_counts` (backend, T015).
  it.each(['knowledge_base.search', 'agent.run'] as const)('compteurs par canal [%s]', (action) => {
    const lines = detailLines(
      entry(action, {
        knowledge_base_ids: 'kb-1',
        passages: 6,
        passages_sense_only: 3,
        passages_words_only: 1,
        passages_both: 2,
        document_ids: 'doc-1',
        drive_passages: 4,
        drive_prefiltered: 1,
        drive_excluded_live: 2,
        drive_checks: 3,
        drive_checks_ms: 120,
        drive_connection: 'connected',
      }),
    )

    expect(lines).toContain('Passages trouvés par le sens seul : 3')
    expect(lines).toContain('Passages trouvés par les mots exacts seuls : 1')
    expect(lines).toContain('Passages trouvés par les deux : 2')
    // The counters follow the number of passages, never a raw key.
    expect(lines.indexOf('Passages trouvés par le sens seul : 3')).toBe(
      lines.indexOf('Passages : 6') + 1,
    )
    expect(lines.join('\n')).not.toMatch(/passages_|drive/i)
  })
})

/** Spec 009 (FR-22, AC-23): what the backend writes about an agent, and nothing else. */
describe('actions agent.*', () => {
  const AGENT_ID = '0a1b2c3d-0000-4000-8000-000000000001'
  const EVE = 'e0000000-0000-4000-8000-00000000000e'
  const ALICE = 'a0000000-0000-4000-8000-00000000000a'
  const about = (
    action: AuditAction,
    details: Record<string, AuditDetailValue>,
    fields: Partial<AuditEntry> = {},
  ): AuditEntry => ({
    action,
    target_type: 'agent',
    target_id: AGENT_ID,
    details,
    subject: null,
    ...fields,
  })

  it.each([
    [
      'agent.created',
      { agent_kind: 'rag', knowledge_base_ids: 'kb-1,kb-2' },
      ["Type d'agent : agent sur documents", 'Bases : kb-1, kb-2'],
    ],
    [
      'agent.created',
      { reason: 'model_not_allowed', model_id: 'openai:gpt-5.5' },
      ['Modèle : openai:gpt-5.5', 'Motif : modèle non autorisé'],
    ],
    [
      'agent.updated',
      { fields: 'default_model_id,description,instructions,knowledge_base_ids,name' },
      ['Champs modifiés : modèle par défaut, description, instructions, bases, nom'],
    ],
    ['agent.updated', { fields: 'name,secret text' }, ['Champs modifiés : nom']],
    ['agent.shared', { scope: 'organization' }, ["Portée : toute l'organisation"]],
    [
      'agent.unshared',
      { scope: 'person', user_id: ALICE, reason: 'left_organization' },
      [
        `Personne concernée : ${ALICE}`,
        'Portée : une personne',
        "Motif : départ de l'organisation",
      ],
    ],
    [
      'agent.unshared',
      { scope: 'person', user_id: ALICE, reason: 'role_changed' },
      [`Personne concernée : ${ALICE}`, 'Portée : une personne', 'Motif : changement de rôle'],
    ],
    [
      'agent.unshared',
      { scope: 'person', user_id: ALICE, reason: 'became_owner' },
      [
        `Personne concernée : ${ALICE}`,
        'Portée : une personne',
        "Motif : devenue propriétaire de l'agent",
      ],
    ],
    [
      'agent.owner_changed',
      { from_user_id: EVE, user_id: ALICE },
      [`Ancien propriétaire : ${EVE}`, `Nouveau propriétaire : ${ALICE}`],
    ],
    [
      'agent.owner_changed',
      { from_user_id: null, user_id: ALICE },
      ['Ancien propriétaire : aucun', `Nouveau propriétaire : ${ALICE}`],
    ],
    ['agent.admin_access', { user_id: ALICE }, [`Personne concernée : ${ALICE}`]],
    ['agent.ownerless', { user_id: EVE }, [`Personne concernée : ${EVE}`]],
    ['agent.deleted', { by_administrator: true }, ['Supprimé par un administrateur : oui']],
  ] as const)('%s : %o', (action, details, expected) => {
    expect(detailLines(about(action, details))).toEqual(expected)
  })

  it('nomme la personne désignée quand le serveur la donne', () => {
    const entry = about(
      'agent.owner_changed',
      { from_user_id: EVE, user_id: ALICE },
      { subject: { user_id: ALICE, name: 'Alice' } },
    )

    expect(detailLines(entry)).toContain('Nouveau propriétaire : Alice')
  })

  it.each([
    'agent.created',
    'agent.updated',
    'agent.shared',
    'agent.unshared',
    'agent.owner_changed',
    'agent.admin_access',
    'agent.ownerless',
    'agent.deleted',
    'agent.run',
    'agent.plan_decided',
  ] as const)('clé inconnue ignorée [%s]', (action) => {
    // A text of the agent must never reach the screen, even written by mistake.
    const canary = { name: 'CANARI', description: 'CANARI', instructions: 'CANARI', secret: 'CANARI' }

    expect(detailLines(about(action, canary))).toEqual([])
  })

  it.each([
    ['agent_default_model_unavailable', "modèle par défaut de l'agent indisponible"],
    ['no_readable_agent_knowledge_base', "aucune base de l'agent accessible à la personne"],
    ['too_many_agent_knowledge_bases', "trop de bases branchées sur l'agent"],
  ])("refus d'exécution : %s", (reason, label) => {
    const lines = detailLines(
      about('agent.run', {
        model_id: null,
        provider: null,
        mode: 'stream',
        result: 'refused',
        reason,
        agent_kind: 'rag',
      }),
    )

    expect(lines).toEqual([
      "Type d'agent : agent sur documents",
      'Mode : en flux',
      'Résultat : refusée',
      `Motif : ${label}`,
    ])
  })

  // Spec 008: these keys were shown as they are, in English.
  it("nomme en français ce qu'une exécution a consommé", () => {
    const lines = detailLines(
      about('agent.run', {
        model_calls: 2,
        input_tokens: 1200,
        output_tokens: null,
        second_search: true,
      }),
    )

    expect(lines).toEqual([
      'Appels au modèle : 2',
      'Tokens en entrée : 1200',
      'Tokens en sortie : —',
      'Seconde recherche : oui',
    ])
  })

  // Spec 012 (FR-24, AC-20): the plan of the Analyst, its preparation and its analysis.
  it.each([
    [
      'agent.plan_decided',
      { decision: 'approved', model_id: 'google_genai:g', documents_kept: 3, documents_removed: 1 },
      ['Décision : approuvé', 'Modèle : google_genai:g', 'Documents gardés : 3', 'Documents retirés : 1'],
    ],
    ['agent.plan_decided', { decision: 'refused' }, ['Décision : refusé']],
    ['agent.plan_decided', { decision: 'abandoned' }, ['Décision : abandonné']],
    [
      'agent.run',
      { stage: 'preparation', result: 'interrupted', cost_micros: 12_345 },
      ['Étape : préparation du plan', 'Résultat : interrompue', 'Coût : 0,0123 $'],
    ],
    [
      'agent.run',
      {
        stage: 'analysis',
        result: 'stopped',
        reason: 'analysis_access_lost',
        limits: 'cost,volume,CANARI',
        document_ids: 'doc-1,doc-2',
        cost_micros: 5_000_000,
      },
      [
        'Étape : analyse',
        'Résultat : arrêtée par la plateforme',
        'Limites atteintes : coût, volume lu',
        'Documents : doc-1, doc-2',
        'Coût : 5 $',
        'Motif : plus aucun document du plan accessible à la personne',
      ],
    ],
  ] as const)('Analyste, %s : %o', (action, details, expected) => {
    expect(detailLines(about(action, details, { target_id: 'analyst' }))).toEqual(expected)
  })

  it.each([
    ['agent:run', 'interroger cet agent'],
    ['agent:manage', 'modifier et partager cet agent'],
    ['agent:delete', 'supprimer cet agent'],
    ['agent:assign_owner', 'désigner le propriétaire de cet agent'],
  ])('permission refusée sur un agent : %s', (permission, label) => {
    expect(detailLines(about('permission.denied', { permission }))).toEqual([
      `Permission : ${label}`,
    ])
  })

  it("abrège l'identifiant d'un agent configuré et garde le nom d'un agent intégré", () => {
    const event = (target_id: string): AuditEvent => ({
      ...about('agent.run', {}, { target_id }),
      id: 1,
      occurred_at: '2026-12-22T10:00:00Z',
      actor: { user_id: ALICE, name: 'Alice' },
      outcome: 'success',
    })

    expect(targetLabel(event(AGENT_ID))).toBe('Agent 0a1b2c3d')
    expect(targetLabel(event('assistant'))).toBe('Agent assistant')
  })
})

/** Spec 013 (FR-22, AC-19): the limits, by amounts only; the keys are those of `services/spending`. */
describe('actions spending.*', () => {
  const EVE = 'e0000000-0000-4000-8000-00000000000e'

  it.each([
    [
      'spending.limits_updated',
      {
        from_organization_limit_micros: 50_000_000,
        to_organization_limit_micros: 80_000_000,
        from_guest_limit_micros: 2_000_000,
        to_guest_limit_micros: 0,
        note: 'CANARI',
      },
      ["Limite de l'organisation : 50 $ → 80 $", "Limite d'un Invité : 2 $ → 0 $"],
    ],
    [
      'spending.member_limit_updated',
      { user_id: EVE, from_limit_micros: null, to_limit_micros: 12_500_000, question: 'CANARI' },
      ['Personne concernée : Eve', 'Limite particulière : aucune → 12,5 $'],
    ],
    [
      'spending.member_limit_updated',
      { user_id: EVE, from_limit_micros: 0, to_limit_micros: null },
      ['Personne concernée : Eve', 'Limite particulière : 0 $ → aucune'],
    ],
  ] as const)('%s : %o', (action, details, expected) => {
    const event = { ...entry(action, details), subject: { user_id: EVE, name: 'Eve' } }
    expect(detailLines(event)).toEqual(expected)
  })

  it.each([
    ['person', 'celle de la personne'],
    ['organization', "celle de l'organisation"],
    ['platform', 'celle de la plateforme'],
  ])('refus : la limite atteinte est nommée [%s]', (spending_limit, label) => {
    const details = { result: 'refused', reason: 'spending_limit_reached', spending_limit }
    expect(detailLines(entry('agent.run', details))).toEqual([
      'Résultat : refusée',
      `Limite de dépense atteinte : ${label}`,
      'Motif : limite de dépense atteinte',
    ])
  })
})
