import { describe, expect, it } from 'vitest'
import type { AuditAction, AuditDetailValue, AuditEvent } from '../../lib/api'
import { type AuditEntry, actorLabel, detailLines, targetLabel } from './auditFormat'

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
      ["Type d'assistant : assistant sur documents", 'Bases : kb-1, kb-2'],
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
    [
      'agent.published',
      { version: 4, fields: 'instructions,suggested_questions' },
      ['Version : 4', 'Champs modifiés : instructions, questions suggérées'],
    ],
    ['agent.duplicated', { copy_id: ALICE }, [`Copie : ${ALICE}`]],
    ['agent.run', { agent_kind: 'rag', agent_version: 3 }, ["Type d'assistant : assistant sur documents", 'Version : 3']],
    ['agent.run', { agent_version: 'trial' }, ['Version : essai du brouillon']],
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
        "Motif : devenue propriétaire de l'assistant",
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
    'agent.published',
    'agent.duplicated',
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
    ['agent_default_model_unavailable', "modèle par défaut de l'assistant indisponible"],
    ['no_readable_agent_knowledge_base', "aucune base de l'assistant accessible à la personne"],
    ['too_many_agent_knowledge_bases', "trop de bases branchées sur l'assistant"],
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
      "Type d'assistant : assistant sur documents",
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
        copilot: true,
        page: false,
      }),
    )

    expect(lines).toEqual([
      'Appels au modèle : 2',
      'Tokens en entrée : 1200',
      'Tokens en sortie : —',
      'Seconde recherche : oui',
      'Copilote du navigateur : oui',
      'Page partagée : non',
    ])
  })

  // Spec 038 (FR-15, AC-10): what was chosen and why, never a word of the request.
  it('le mode choisi pour une demande, puis les modèles de l’exécution', () => {
    expect(
      detailLines(
        about('agent.mode_chosen', {
          mode: 'question',
          rule: 'one_answer',
          rules_version: 1,
          strength: 'balanced',
          mode_by: 'automatic',
          model_by: 'person',
          model_id: 'google_genai:g',
          provider: 'google_genai',
          facts_model_id: 'google_genai:lite',
          cost_micros: 200,
          message: 'CANARI',
        }),
      ),
    ).toEqual([
      'Modèle : google_genai:g (Google)',
      'Mode : Question sur documents',
      'Règle : une réponse précise',
      'Version des règles : 1',
      'Force : Équilibré',
      'Mode choisi par : automatique',
      'Modèle choisi par : la personne',
      'Demande lue par : google_genai:lite',
      'Coût : 0,0002 $',
    ])
    expect(
      detailLines(about('agent.run', { automatic: true, models: 'a,b', tasks_redone: 1 })),
    ).toEqual([
      'Modèle choisi par Forge : oui',
      'Modèles : a, b',
      'Tâches refaites avec un modèle plus fort : 1',
    ])
  })

  // Spec 040 (FR-21, AC-11): what was opened, never the request.
  it('l’action ouverte depuis Forge', () => {
    expect(
      detailLines(
        about('agent.action_opened', {
          asked_action: 'launch',
          opened: 'workflow',
          opened_id: 'w-1',
          message: 'CANARI',
        }),
      ),
    ).toEqual(['Action : Lancer un workflow', 'Ouvert : Workflow w-1'])
    expect(
      detailLines(about('agent.action_opened', { asked_action: 'open_screen', screen: 'members' })),
    ).toEqual(['Action : Ouvrir un écran', 'Écran : Membres'])
  })

  it('le rang d’un modèle, avant et après', () => {
    expect(
      detailLines(
        about('models.rules_updated', {
          from_fast_model_id: null,
          to_fast_model_id: 'a',
          from_balanced_model_id: null,
          to_balanced_model_id: null,
          from_strong_model_id: 'a',
          to_strong_model_id: 'b',
        }),
      ),
    ).toEqual(['Modèle « Rapide » : par défaut → a', 'Modèle « Fort » : a → b'])
  })

  // Spec 012 (FR-24, AC-20): the plan of the Analyst, its preparation and its analysis.
  it.each([
    [
      'agent.plan_decided',
      { decision: 'approved', model_id: 'google_genai:g', documents_kept: 3, documents_removed: 1 },
      ['Décision : approuvé', 'Modèle : google_genai:g', 'Documents gardés : 3', 'Documents retirés : 1'],
    ],
    ['agent.plan_decided', { decision: 'refused' }, ['Décision : refusé']],
    // Spec 063 (FR-13): closed words, never the request.
    [
      'agent.regular_created',
      { regular_task_id: 'r-1', cadence: 'weekly', request: 'CANARI' },
      ['Rythme : Chaque semaine'],
    ],
    ['agent.regular_paused', { reason: 'unread' }, ['Raison : résultats jamais ouverts']],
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
    ['agent:run', 'interroger cet assistant'],
    ['agent:manage', 'modifier et partager cet assistant'],
    ['agent:delete', 'supprimer cet assistant'],
    ['agent:assign_owner', 'désigner le propriétaire de cet assistant'],
  ])('permission refusée sur un assistant : %s', (permission, label) => {
    expect(detailLines(about('permission.denied', { permission }))).toEqual([
      `Permission : ${label}`,
    ])
  })

  it.each([
    ['workflow:launch', 'lancer ce workflow'],
    ['workflow:manage', 'modifier et partager ce workflow'],
    ['workflow:delete', 'supprimer ce workflow'],
    ['workflow:assign_owner', 'désigner le propriétaire de ce workflow'],
  ])('permission refusée sur un workflow : %s', (permission, label) => {
    expect(detailLines(about('permission.denied', { permission }))).toEqual([
      `Permission : ${label}`,
    ])
  })

  it("abrège l'identifiant d'un assistant configuré et garde le nom d'un assistant intégré", () => {
    const event = (target_id: string): AuditEvent => ({
      ...about('agent.run', {}, { target_id }),
      id: 1,
      occurred_at: '2026-12-22T10:00:00Z',
      actor: { user_id: ALICE, name: 'Alice' },
      outcome: 'success',
    })

    expect(targetLabel(event(AGENT_ID))).toBe('Assistant 0a1b2c3d')
    expect(targetLabel(event('assistant'))).toBe('Assistant')
    // Spec 018: a workflow by the start of its id, never by its name.
    expect(targetLabel({ ...event(AGENT_ID), target_type: 'workflow' })).toBe('Workflow 0a1b2c3d')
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

/** Spec 021 (FR-28, AC-16): one entry per request, with neither the need nor a text of the model. */
describe('une demande de proposition, chaque issue', () => {
  it.each([
    ['proposal', 'proposition'],
    ['precisions', 'précisions demandées'],
    ['impossible', 'impossible'],
    ['rejected', 'réponse du modèle rejetée'],
    ['stopped', 'arrêtée'],
    ['failed', 'en panne'],
    ['refused', 'refusée'],
  ])('issue %s', (result, label) => {
    expect(detailLines(entry('workflow.proposed', { result }))).toEqual([`Résultat : ${label}`])
  })

  it('chaque champ, et aucun texte', () => {
    const details = {
      user_id: 'u-1',
      model_id: 'google_genai:gemini-3.8-flash',
      provider: 'google_genai',
      result: 'failed',
      category: 'rate_limit',
      model_calls: 2,
      input_tokens: 1200,
      output_tokens: 300,
      cost_micros: 12_500,
      need: 'CANARI',
      why: 'CANARI',
    }
    expect(detailLines(entry('workflow.proposed', details))).toEqual([
      'Personne concernée : u-1',
      'Modèle : google_genai:gemini-3.8-flash (Google)',
      'Résultat : en panne',
      'Catégorie : limite de débit',
      'Appels au modèle : 2',
      'Tokens en entrée : 1200',
      'Tokens en sortie : 300',
      'Coût : 0,0125 $',
    ])
  })

  it.each([
    ['too_many_workflows', 'nombre maximal de workflows atteint'],
    ['proposal_cost_changed', "coût maximal changé depuis l'affichage"],
    ['spending_limit_reached', 'limite de dépense atteinte'],
  ])('refus avant tout appel : %s', (reason, label) => {
    expect(detailLines(entry('workflow.proposed', { result: 'refused', reason }))).toEqual([
      'Résultat : refusée',
      `Motif : ${label}`,
    ])
  })
})

/** Spec 018 (FR-35, AC-24): a step by its number, a closed list of details, no text of anyone. */
describe('actions workflow.*', () => {
  it('modification : les champs changés, jamais leur valeur', () => {
    const details = {
      fields: 'name,steps,note',
      step_count: 5,
      knowledge_base_count: 2,
      name: 'CANARI',
      step_name: 'CANARI',
    }
    expect(detailLines(entry('workflow.updated', details))).toEqual([
      'Champs modifiés : nom, étapes',
      "Nombre d'étapes : 5",
      'Nombre de bases : 2',
    ])
  })

  it('exécution : tous les champs de FR-35', () => {
    const details = {
      run_id: 'run-1',
      model_id: 'google_genai:gemini-3.8-flash',
      provider: 'google_genai',
      blocks: 'ask,search,write,approve,write,CANARI',
      result: 'failed',
      reason: 'model_unavailable',
      failed_step: 4,
      limits: 'cost,CANARI',
      approvals: 1,
      model_calls: 3,
      input_tokens: 1200,
      output_tokens: null,
      cost_micros: 1_250_000,
      question: 'CANARI',
      answer: 'CANARI',
      text: 'CANARI',
    }
    expect(detailLines(entry('workflow.run', details))).toEqual([
      'Exécution : run-1',
      'Modèle : google_genai:gemini-3.8-flash (Google)',
      'Résultat : en échec',
      'Blocs : Demander, Chercher, Rédiger, Faire valider, Rédiger',
      // Counted from 0 by the server, from 1 on every screen.
      'Étape en échec : 5',
      'Validations accordées : 1',
      'Limites atteintes : coût',
      'Appels au modèle : 3',
      'Tokens en entrée : 1200',
      'Tokens en sortie : —',
      'Coût : 1,25 $',
      'Motif : modèle indisponible',
    ])
  })

  it.each([
    ['completed', 'terminée'],
    ['empty', 'aucun document trouvé'],
    ['refused', 'refusée à une validation'],
    ['stopped', 'arrêtée'],
    ['expired', 'validation expirée'],
    ['interrupted', 'interrompue'],
    ['not_launched', 'lancement refusé'],
  ])('issue %s', (result, label) => {
    expect(detailLines(entry('workflow.run', { result }))).toEqual([`Résultat : ${label}`])
  })

  it("une exécution expirée n'a pas d'auteur : la plateforme l'a terminée", () => {
    const actor = { user_id: null, name: null }
    expect(actorLabel({ action: 'workflow.run', actor })).toBe('Plateforme (contrôle automatique)')
  })

  // Spec 020 (FR-20, AC-19).
  const EVE = 'e0000000-0000-4000-8000-00000000000e'
  const ALICE = 'a0000000-0000-4000-8000-00000000000a'

  it.each([
    ['workflow.shared', { scope: 'organization' }, ["Portée : toute l'organisation"]],
    [
      'workflow.shared',
      { scope: 'person', user_id: EVE },
      [`Personne concernée : ${EVE}`, 'Portée : une personne'],
    ],
    ['workflow.unshared', { scope: 'organization' }, ["Portée : toute l'organisation"]],
    [
      'workflow.unshared',
      { scope: 'person', user_id: EVE, reason: 'left_organization' },
      [`Personne concernée : ${EVE}`, 'Portée : une personne', "Motif : départ de l'organisation"],
    ],
    [
      'workflow.unshared',
      { scope: 'person', user_id: EVE, reason: 'role_changed' },
      [`Personne concernée : ${EVE}`, 'Portée : une personne', 'Motif : changement de rôle'],
    ],
    [
      'workflow.unshared',
      { scope: 'person', user_id: EVE, reason: 'became_owner' },
      [
        `Personne concernée : ${EVE}`,
        'Portée : une personne',
        'Motif : devenue propriétaire du workflow',
      ],
    ],
    [
      'workflow.owner_changed',
      { from_user_id: ALICE, user_id: EVE },
      [`Ancien propriétaire : ${ALICE}`, `Nouveau propriétaire : ${EVE}`],
    ],
    [
      'workflow.owner_changed',
      { from_user_id: null, user_id: EVE },
      ['Ancien propriétaire : aucun', `Nouveau propriétaire : ${EVE}`],
    ],
    ['workflow.admin_access', { user_id: EVE }, [`Personne concernée : ${EVE}`]],
    ['workflow.ownerless', { user_id: ALICE }, [`Personne concernée : ${ALICE}`]],
    [
      'workflow.deleted',
      { step_count: 5, knowledge_base_count: 2, by_administrator: true },
      ["Nombre d'étapes : 5", 'Nombre de bases : 2', 'Supprimé par un administrateur : oui'],
    ],
    // As written before spec 020: the run at work when its workflow was deleted.
    [
      'workflow.deleted',
      { step_count: 5, knowledge_base_count: 2, run_id: 'run-1' },
      ["Nombre d'étapes : 5", 'Nombre de bases : 2', 'Exécution : run-1'],
    ],
    // Ended because its workflow was taken back or deleted: no author, but whose run it was.
    [
      'workflow.run',
      { run_id: 'run-1', user_id: EVE, result: 'stopped', reason: 'access_lost' },
      [
        'Exécution : run-1',
        `Personne concernée : ${EVE}`,
        'Résultat : arrêtée',
        'Motif : accès perdu au workflow ou à une partie des informations',
      ],
    ],
  ] as const)('%s : %o', (action, details, expected) => {
    expect(detailLines(entry(action, details))).toEqual(expected)
  })

  it.each([
    'workflow.created',
    'workflow.updated',
    'workflow.shared',
    'workflow.unshared',
    'workflow.owner_changed',
    'workflow.admin_access',
    'workflow.ownerless',
    'workflow.deleted',
    'workflow.run',
    'workflow.proposed',
  ] as const)('clé inconnue ignorée [%s]', (action) => {
    // Neither a text of the workflow nor one of a run may reach the screen, even by mistake.
    const canary = {
      name: 'CANARI',
      description: 'CANARI',
      step_name: 'CANARI',
      instructions: 'CANARI',
      question: 'CANARI',
      answer: 'CANARI',
      result_text: 'CANARI',
      knowledge_base_name: 'CANARI',
      document_name: 'CANARI',
      secret: 'CANARI',
    }
    expect(detailLines(entry(action, canary))).toEqual([])
  })
})


it('serveurs MCP : seuls les détails autorisés sont affichés', () => {
  const lines = detailLines(entry('tool_server.updated', {
    name: 'Tools', host: 'tools.example.com', level: 'standard',
    url: 'https://tools.example.com/private', secret: 'SECRET_MARKER',
    arguments: 'ARGUMENT_MARKER', result: 'RESULT_MARKER',
  })).join('\n')
  expect(lines).toContain('tools.example.com')
  expect(lines).not.toContain('https://')
  expect(lines).not.toMatch(/SECRET_MARKER|ARGUMENT_MARKER|RESULT_MARKER/)
})

it('announces conversation deletion as the reason an agent stopped', () => {
  expect(detailLines(entry('agent.run', {result: 'stopped', reason: 'conversation_deleted'})).join(' ')).toContain('conversation supprimée')
})

it('a deletion of the organization shows its date and the invitations it cancelled (spec 030)', () => {
  const details = { due_at: '2027-01-12T10:00:00Z', invitations: 2, name: 'CANARI' }
  expect(detailLines(entry('organization.deletion_scheduled', details))).toEqual([
    'Effacement prévu le 12 janvier 2027',
    'Invitations annulées : 2',
  ])
  expect(detailLines(entry('organization.deletion_cancelled', { name: 'CANARI' }))).toEqual([])
  const stopped = entry('agent.run', { result: 'stopped', reason: 'organization_suspended' })
  expect(detailLines(stopped).join(' ')).toContain('organisation en cours de suppression')
})

it('the support access shows its length, the part that was read and why it ended (spec 031)', () => {
  const canary = { user_id: 'u-omar', code: 'CANARI', motive: 'CANARI' }
  expect(detailLines(entry('support.accepted', { ...canary, hours: 24 }))).toEqual(['Durée : 24 h'])
  expect(detailLines(entry('support.viewed', { ...canary, part: 'errors' }))).toEqual([
    'Partie : Erreurs',
  ])
  expect(detailLines(entry('support.ended', { ...canary, reason: 'operator_removed' }))).toEqual([
    "Raison : l'opérateur n'est plus désigné",
  ])
  expect(detailLines(entry('support.refused', canary))).toEqual([])
})

it('une méthode (spec 039) : son type, son identifiant et son aide, jamais un texte', () => {
  expect(
    detailLines(entry('workflow.created', { method: true, step_count: 3, knowledge_base_count: 1 })),
  ).toEqual(['Méthode', "Nombre d'étapes : 3", 'Nombre de bases : 1'])
  expect(detailLines(entry('agent.run', { stage: 'method', method_id: 'm-1' }))).toEqual([
    'Méthode : m-1',
    'Étape : variables proposées pour une méthode',
  ])
})

it('un agent interne porte le nom que la personne connaît', () => {
  const named = (target_id: string) =>
    targetLabel({ action: 'agent.run', target_type: 'agent', target_id } as AuditEvent)
  expect(named('guide')).toBe('Assistant Création guidée')
  expect(named('hands')).toBe('Assistant Copilote')
})
