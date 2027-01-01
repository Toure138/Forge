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
  it('ferme les détails, complets une fois ouverts (spec 046, AC-7)', async () => {
    const mission = event(61, {
      action: 'agent.run',
      target_type: 'agent',
      target_id: 'mission',
      details: { stage: 'mission', tasks: 5, dependencies: 6, revisions: 2 },
    })
    mockFetch({ 'GET /api/organization/audit': json({ items: [mission], next_before_id: null }) })
    render(<AuditLogPanel orgId="org-acme" />)
    const summary = await screen.findByText(/^\d+ détails$/)
    const details = summary.closest('details')
    expect(details).not.toHaveAttribute('open')
    await userEvent.click(summary)
    expect(details).toHaveAttribute('open')
    expect(details?.querySelectorAll('div > div')).toHaveLength(parseInt(summary.textContent, 10))
  })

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

  it("affiche Exécution d'assistant avec modèle et résultat", async () => {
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
      name: /Exécution d'assistant/,
    })
    expect(completed).toHaveTextContent('Carole')
    expect(completed).not.toHaveTextContent('Assistant assistant')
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

// --- Spec 004, T070: the new actions (FR-66), their details, and the usage log (FR-67) ---

const KB_ID = '1a2b3c4d-0000-4000-8000-0000000000aa'
const KB2_ID = '9f8e7d6c-0000-4000-8000-0000000000bb'
const DOC_ID = '5e6f7a8b-0000-4000-8000-0000000000cc'
const DOC2_ID = '0c0d0e0f-0000-4000-8000-0000000000dd'
const BOB_ID = '22222222-2222-4222-8222-222222222222'
// Recognizable canaries: never shown, even if a detail ever carried them.
const CANARY_NAME = 'Contrat-Canari-Confidentiel.pdf'
const CANARY_TEXT = 'TEXTE-CANARI-DU-DOCUMENT'

/** Each action of specs 004 and 006, recopied from backend/app/schemas/audit.py, with its label. */
const NEW_ACTION_LABELS = [
  ['knowledge_base.created', 'Base de connaissances créée'],
  ['knowledge_base.renamed', 'Base de connaissances renommée'],
  ['knowledge_base.level_changed', "Niveau d'une base modifié"],
  ['knowledge_base.deleted', 'Base de connaissances supprimée'],
  ['knowledge_base.admin_access', 'Accès administrateur à une base'],
  ['knowledge_base.owner_designated', 'Propriétaire de base désigné par un administrateur'],
  ['knowledge_base.ownerless', 'Base devenue sans propriétaire'],
  ['knowledge_base.access_denied', 'Accès refusé à une base (administrateur non membre)'],
  ['knowledge_base.search', 'Recherche directe dans des bases'],
  ['kb_member.added', 'Membre ajouté à une base'],
  ['kb_member.removed', "Membre retiré d'une base"],
  ['kb_member.role_changed', 'Rôle modifié dans une base'],
  ['kb_member.lost', "Adhésion à une base perdue (départ de l'organisation)"],
  ['document.uploaded', 'Document déposé'],
  ['document.upload_rejected', 'Dépôt refusé par les contrôles de sécurité'],
  ['document.rejected_dangerous', 'Document refusé pour contenu dangereux'],
  ['document.deleted', 'Document supprimé'],
  ['drive_mount.created', 'Dossier Drive branché'],
  ['drive_mount.deleted', 'Dossier Drive débranché'],
  ['drive_mount.suspended', 'Branchement Drive suspendu'],
  ['drive_mount.resumed', 'Branchement Drive réactivé'],
  ['drive_mount.sync_completed', 'Synchronisation Drive terminée'],
  ['drive_mount.sync_delayed', 'Synchronisation Drive retardée'],
  ['drive_mount.purged', 'Branchement Drive retiré après suspension'],
  ['drive_mount.taken_over', 'Branchement Drive repris'],
  ['drive_mount.sync_requested', 'Synchronisation Drive demandée'],
  ['drive_document.deleted', 'Document Drive supprimé'],
  // Spec 009 (FR-22).
  ['agent.created', 'Assistant créé'],
  ['agent.updated', 'Assistant modifié'],
  ['agent.published', 'Assistant publié'],
  ['agent.duplicated', 'Assistant dupliqué'],
  ['agent.shared', 'Assistant partagé'],
  ['agent.unshared', "Partage d'un assistant retiré"],
  ['agent.owner_changed', "Propriétaire d'un assistant modifié"],
  ['agent.admin_access', "Administrateur devenu propriétaire d'un assistant"],
  ['agent.ownerless', 'Assistant devenu sans propriétaire'],
  ['agent.deleted', 'Assistant supprimé'],
  // Spec 012.
  ['agent.plan_decided', 'Plan approuvé, refusé ou abandonné'],
  // Spec 063.
  ['agent.regular_created', 'Tâche régulière créée'],
  ['agent.regular_paused', 'Tâche régulière mise en pause'],
  ['agent.regular_ended', 'Tâche régulière arrêtée'],
  // Spec 038.
  ['agent.mode_chosen', 'Mode choisi pour une demande'],
  // Spec 040.
  ['agent.action_opened', 'Action ouverte depuis Forge'],
  // Spec 013.
  ['spending.limits_updated', 'Limites de dépense modifiées'],
  ['spending.member_limit_updated', "Limite de dépense d'une personne modifiée"],
  // Spec 018.
  ['workflow.created', 'Workflow créé'],
  ['workflow.updated', 'Workflow modifié'],
  ['workflow.deleted', 'Workflow supprimé'],
  ['workflow.run', 'Exécution de workflow'],
  // Spec 020 (FR-20).
  ['workflow.shared', 'Workflow partagé'],
  ['workflow.unshared', "Partage d'un workflow retiré"],
  ['workflow.owner_changed', "Propriétaire d'un workflow modifié"],
  ['workflow.admin_access', "Administrateur devenu propriétaire d'un workflow"],
  ['workflow.ownerless', 'Workflow devenu sans propriétaire'],
  // Spec 021 (FR-28).
  ['workflow.proposed', 'Proposition de workflow demandée'],
  // Spec 022 (FR-14, FR-25).
  ['workflow_run.result_exported', 'Résultat envoyé vers Google'],
  ['organization.result_export_changed', "Envoi vers Google modifié pour l'organisation"],
  ['result.file_made', "Fichier fait d'un résultat"],
  ['organization.result_files_changed', "Fichiers faits d'un résultat modifiés pour l'organisation"],
  ['organization.mail_access_changed', "Lecture des courriels modifiée pour l'organisation"],
  ['organization.calendar_access_changed', "Lecture de l'agenda modifiée pour l'organisation"],
  // Spec 041 (FR-22).
  ['organization.mail_sending_changed', "Envoi de courriels modifié pour l'organisation"],
  ['mail.batch_ended', 'Envoi de courriels terminé'],
  // Spec 045 (FR-13).
  ['mail.rule_activated', 'Envoi automatique activé'],
  ['mail.rule_suspended', 'Envoi automatique suspendu'],
  ['mail.rule_ended', 'Envoi automatique terminé'],
  ['organization.mail_rules_changed', "Envois automatiques modifiés pour l'organisation"],
  // Spec 042 (FR-20, FR-21).
  ['organization.copilot_access_changed', "Copilote modifié pour l'organisation"],
  ['organization.copilot_sites_changed', 'Sites interdits au copilote modifiés'],
  ['organization.copilot_actions_changed', 'Actions du copilote sur les pages modifiées'],
  ['copilot.acted', 'Copilote : action sur une page'],
  // Spec 037 (FR-14).
  ['organization.web_changed', "Accès au web modifié pour l'organisation"],
  ['organization.public_data_changed', "Accès aux données publiques modifié pour l'organisation"],
  // Spec 030.
  ['organization.deletion_scheduled', "Suppression de l'organisation programmée"],
  ['organization.deletion_cancelled', "Suppression de l'organisation annulée"],
  // Spec 031 (FR-11).
  ['support.requested', 'Accès de support demandé'],
  ['support.accepted', 'Accès de support accepté'],
  ['support.refused', 'Accès de support refusé'],
  ['support.stopped', 'Accès de support arrêté'],
  ['support.ended', 'Accès de support terminé'],
  ['support.viewed', 'Fiche consultée par le support'],
  ['support.code_replaced', 'Code de support remplacé'],
  ['data_source.created', 'Base de données ajoutée'],
  ['data_source.updated', 'Base de données modifiée'],
  ['data_source.reconnected', 'Connexion à une base remplacée'],
  ['data_source.deleted', 'Base de données retirée'],
  ['data_source.tables_changed', "Tables ouvertes d'une base modifiées"],
  ['data_source.taken', "Données d'une base jointes à une discussion"],
  ['tool_server.created', 'Connecteur ajouté'],
  ['tool_server.updated', 'Connecteur modifié'],
  ['tool_server.deleted', 'Connecteur supprimé'],
  ['tool_server.secret_replaced', 'Secret du serveur remplacé'],
  ['tool_server.secret_cleared', 'Secret du serveur retiré'],
  ['tool_server.tool_opened', 'Outil externe ouvert'],
  ['tool_server.tool_closed', 'Outil externe fermé'],
  ['tool_server.tool_kind_changed', 'Classement de l’outil modifié'],
  ['tool_server.tool_changed', 'Outil externe modifié, à revoir'],
] as const satisfies readonly (readonly [AuditEvent['action'], string])[]

const PREVIOUS_ACTIONS = [
  'organization.created',
  'organization.renamed',
  'invitation.created',
  'invitation.accepted',
  'invitation.declined',
  'invitation.revoked',
  'invitation.expired_on_use',
  'member.role_changed',
  'member.removed',
  'member.left',
  'permission.denied',
  'models.rules_updated',
  'agent.run',
] as const

const onBase = (id: number, fields: Partial<AuditEvent>): AuditEvent =>
  event(id, { target_type: 'knowledge_base', target_id: KB_ID, ...fields })

/** The entries of each document action, as the backend writes them (plus the canaries). */
const DOCUMENT_ENTRIES: AuditEvent[] = [
  event(44, {
    action: 'document.uploaded',
    target_type: 'document',
    target_id: DOC_ID,
    details: {
      document_id: DOC_ID,
      knowledge_base_id: KB_ID,
      media_type: 'pdf',
      size_bytes: 2_411_724,
      name: CANARY_NAME,
      file_name: CANARY_NAME,
      text: CANARY_TEXT,
    },
  }),
  onBase(43, {
    action: 'document.upload_rejected',
    outcome: 'denied',
    details: {
      knowledge_base_id: KB_ID,
      reason: 'file_type_mismatch',
      media_type: 'pdf',
      size_bytes: 1234,
      name: CANARY_NAME,
    },
  }),
  onBase(42, {
    action: 'document.upload_rejected',
    outcome: 'denied',
    details: {
      knowledge_base_id: KB_ID,
      reason: 'file_name_bidi_control',
      media_type: null,
      size_bytes: 512,
      path: `dossier/${CANARY_NAME}`,
    },
  }),
  event(41, {
    actor: { user_id: null, name: null },
    action: 'document.rejected_dangerous',
    target_type: 'document',
    target_id: DOC2_ID,
    outcome: 'denied',
    details: {
      document_id: DOC2_ID,
      knowledge_base_id: KB_ID,
      media_type: 'docx',
      size_bytes: 10 * 1024 * 1024,
      reason: 'dangerous_content',
      title: CANARY_TEXT,
    },
  }),
  event(40, {
    action: 'document.deleted',
    target_type: 'document',
    target_id: DOC_ID,
    details: {
      document_id: DOC_ID,
      knowledge_base_id: KB_ID,
      media_type: 'pdf',
      size_bytes: 2_411_724,
      original_name: CANARY_NAME,
    },
  }),
]

describe('AuditLogPanel (spec 004)', () => {
  it('libellé de chaque action nouvelle', async () => {
    // Exhaustive over the actions the backend writes: the 13 previous ones, the 17 of spec 004,
    // then those of specs 006, 009, 012 and 013.
    expect(Object.keys(ACTION_LABELS).sort()).toEqual(
      [...PREVIOUS_ACTIONS, ...NEW_ACTION_LABELS.map(([action]) => action)].sort(),
    )
    const labels = Object.values(ACTION_LABELS)
    expect(new Set(labels).size).toBe(labels.length)

    mockFetch({
      'GET /api/organization/audit': json({
        items: NEW_ACTION_LABELS.map(([action], i) => onBase(100 - i, { action })),
        next_before_id: null,
      }),
    })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })

    const rows = within(table()).getAllByRole('row').slice(1)
    expect(rows).toHaveLength(NEW_ACTION_LABELS.length)
    NEW_ACTION_LABELS.forEach(([action, label], i) => {
      const actionCell = within(rows[i]).getAllByRole('cell')[2]
      expect(actionCell.textContent?.startsWith(label), action).toBe(true)
      expect(rows[i]).not.toHaveTextContent(action)
      // Only the admin access is highlighted.
      expect(within(rows[i]).queryAllByRole('mark'), action).toHaveLength(
        action === 'knowledge_base.admin_access' ? 1 : 0,
      )
    })
  })

  it('nom de base piégé : texte brut, sans élément ni requête', async () => {
    const trap = '<img src="https://evil.example/x.png" onerror="alert(1)"><b>RH</b>'
    const spy = mockFetch({
      'GET /api/organization/audit': json({
        items: [
          onBase(70, {
            action: 'knowledge_base.created',
            details: { name: trap, level: 'standard' },
          }),
          onBase(69, {
            action: 'knowledge_base.renamed',
            details: { from_name: trap, to_name: 'RH' },
          }),
        ],
        next_before_id: null,
      }),
    })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })

    expect(table()).toHaveTextContent(`Nom : ${trap}`)
    expect(table()).toHaveTextContent(`« ${trap} » → « RH »`)
    expect(table().querySelector('img, b, a')).toBeNull()
    expect(callsTo(spy, 'GET /api/organization/audit')).toHaveLength(1)
  })

  it("une entrée Drive n'affiche que des identifiants, un compteur et un motif", () => {
    const onMount = (action: AuditEvent['action'], details: AuditEvent['details']) =>
      detailLines(
        event(60, {
          action,
          target_type: 'drive_mount',
          target_id: 'mount-1',
          details: { ...details, folder_name: CANARY_NAME, path: CANARY_TEXT },
        }),
      )
    expect(
      onMount('drive_mount.created', {
        knowledge_base_id: KB_ID,
        folder_id: '1folder',
        holder_id: 'user-1',
      }),
    ).toEqual([`Base : ${KB_ID}`, 'Titulaire : user-1', 'Dossier : 1folder'])
    expect(
      onMount('drive_mount.deleted', { knowledge_base_id: KB_ID, document_count: 2 }),
    ).toEqual([`Base : ${KB_ID}`, 'Documents supprimés avec le branchement : 2'])
    expect(
      onMount('drive_mount.purged', { knowledge_base_id: KB_ID, document_count: 2 }),
    ).toEqual([`Base : ${KB_ID}`, 'Documents supprimés avec le branchement : 2'])
    expect(
      onMount('drive_mount.sync_delayed', { knowledge_base_id: KB_ID, added: 3, deleted: 0 }),
    ).toEqual([`Base : ${KB_ID}`, 'Fichiers : 3 ajoutés'])
    expect(
      onMount('drive_mount.taken_over', {
        knowledge_base_id: KB_ID,
        previous_holder_id: 'user-1',
        holder_id: 'user-2',
      }),
    ).toEqual([`Base : ${KB_ID}`, 'Titulaire : user-1 → user-2'])
    expect(onMount('drive_mount.sync_requested', { knowledge_base_id: KB_ID })).toEqual([
      `Base : ${KB_ID}`,
    ])
    expect(
      onMount('drive_document.deleted', {
        document_id: DOC_ID,
        mount_id: 'mount-1',
        reason: 'unmounted',
      }),
    ).toEqual([`Document : ${DOC_ID}`, 'Motif : dossier débranché'])
    expect(
      onMount('drive_mount.sync_completed', {
        knowledge_base_id: KB_ID,
        added: 3,
        modified: 1,
        moved: 0,
        shares_updated: 2,
        deleted: 1,
        in_error: 1,
        ignored_unsupported_format: 4,
        ignored_file_type_mismatch: 0,
        ignored_file_too_large: 1,
        ignored_export_failed: 0,
      }),
    ).toEqual([
      `Base : ${KB_ID}`,
      'Fichiers : 3 ajoutés, 1 modifiés, 2 partages mis à jour, 1 supprimés, 1 en erreur',
      'Fichiers ignorés : 4 (format non pris en charge), 1 (fichier trop volumineux)',
    ])
    expect(onMount('drive_mount.sync_completed', { added: 0, ignored_export_failed: 0 })).toEqual([
      'Fichiers : aucun changement',
    ])
  })

  it('libellés des actions Drive ; clé hors liste fermée ignorée', async () => {
    const extra = { folder_name: CANARY_NAME, path: CANARY_TEXT, acl_emails: 'eve@acme.test' }
    const actions = Object.keys(ACTION_LABELS).filter((a) => a.startsWith('drive_'))
    expect(actions).toHaveLength(10)
    const items = actions.map((action, i) =>
      event(200 + i, {
        action: action as AuditEvent['action'],
        target_type: 'drive_mount',
        target_id: 'mount-1',
        details: { knowledge_base_id: KB_ID, ...extra },
      }),
    )
    mockFetch({ 'GET /api/organization/audit': json({ items, next_before_id: null }) })
    render(<AuditLogPanel orgId="org-acme" />)

    await screen.findByRole('table')
    for (const action of actions) {
      expect(
        screen.getByRole('cell', { name: ACTION_LABELS[action as AuditEvent['action']] }),
      ).toBeInTheDocument()
    }
    expect(table()).not.toHaveTextContent(/folder_name|path|acl_emails|eve@acme\.test/)
    expect(table()).not.toHaveTextContent(CANARY_NAME)
    expect(table()).not.toHaveTextContent(CANARY_TEXT)
  })

  it("journal d'usage : aucune information Drive affichée, même reçue", () => {
    const drive = {
      drive_passages: 2,
      drive_prefiltered: 3,
      drive_excluded_live: 1,
      drive_checks: 4,
      drive_checks_ms: 420,
      drive_connection: 'usable',
    }
    for (const action of ['agent.run', 'knowledge_base.search'] as const) {
      const lines = detailLines(
        event(63, { action, target_type: null, target_id: null, details: { passages: 6, ...drive } }),
      )
      expect(lines).toEqual(['Passages : 6'])
    }
  })

  it.each([
    ['removed_in_drive', 'fichier mis à la corbeille dans Drive'],
    ['out_of_scope', 'fichier sorti du dossier ou devenu introuvable pour le titulaire'],
    ['content_refused', 'nouvelle version refusée'],
    ['purged', 'branchement suspendu depuis trop longtemps'],
  ])('motif de suppression %s', (reason, label) => {
    const deleted = event(62, {
      action: 'drive_document.deleted',
      target_type: 'drive_mount',
      target_id: 'mount-1',
      details: { document_id: DOC_ID, mount_id: 'mount-1', reason },
    })
    expect(detailLines(deleted)).toEqual([`Document : ${DOC_ID}`, `Motif : ${label}`])
  })

  it.each([
    ['holder_connection_unusable', 'connexion Drive du titulaire inutilisable'],
    ['holder_not_editor', 'titulaire sans droit de dépôt sur la base'],
    ['holder_left_organization', "titulaire parti de l'organisation"],
    ['holder_lost_folder_access', 'titulaire sans accès au dossier'],
  ])('motif de suspension %s', (reason, label) => {
    const suspended = event(61, {
      action: 'drive_mount.suspended',
      target_type: 'drive_mount',
      target_id: 'mount-1',
      details: { knowledge_base_id: KB_ID, holder_id: 'user-1', reason },
    })
    expect(detailLines(suspended)).toEqual([
      `Base : ${KB_ID}`,
      'Titulaire : user-1',
      `Motif : ${label}`,
    ])
  })

  it("une entrée de document n'affiche que son identifiant, son type et sa taille", async () => {
    mockFetch({
      'GET /api/organization/audit': json({ items: DOCUMENT_ENTRIES, next_before_id: null }),
    })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })

    // Never a name nor a text, even when a detail carries one.
    expect(table()).not.toHaveTextContent(/Canari|CANARI/)
    expect(screen.queryByText(/Canari|CANARI/)).not.toBeInTheDocument()

    const [uploaded, mismatch, badName, dangerous, deleted] = within(table())
      .getAllByRole('row')
      .slice(1)
    expect(uploaded).toHaveTextContent('Document déposé')
    // The document by its id (start shown, full id in the title), type and size.
    const target = within(uploaded).getByText(`Document ${DOC_ID.slice(0, 8)}`)
    expect(target).toHaveAttribute('title', DOC_ID)
    expect(detailLines(DOCUMENT_ENTRIES[0])).toEqual([
      'Type : PDF',
      'Taille : 2,3 Mo',
      `Base : ${KB_ID}`,
    ])
    expect(detailLines(DOCUMENT_ENTRIES[4])).toEqual([
      'Type : PDF',
      'Taille : 2,3 Mo',
      `Base : ${KB_ID}`,
    ])
    expect(deleted).toHaveTextContent('Document supprimé')
    expect(deleted).toHaveTextContent(`Document ${DOC_ID.slice(0, 8)}`)

    // A refused upload created no document: the base is the target.
    expect(mismatch).toHaveTextContent('Dépôt refusé par les contrôles de sécurité')
    expect(mismatch).toHaveTextContent(`Base de connaissances ${KB_ID.slice(0, 8)}`)
    expect(mismatch).toHaveTextContent('Refusé')
    expect(detailLines(DOCUMENT_ENTRIES[1])).toEqual([
      'Type : PDF',
      'Taille : 1,2 Ko',
      "Motif : contenu qui ne correspond pas à l'extension",
    ])
    expect(badName).toHaveTextContent(
      "Motif : caractère d'inversion du sens d'écriture dans le nom du fichier",
    )
    expect(detailLines(DOCUMENT_ENTRIES[2])).toEqual([
      'Type : non reconnu',
      'Taille : 512 o',
      "Motif : caractère d'inversion du sens d'écriture dans le nom du fichier",
    ])

    // Refused by the worker: no author, the platform's own check.
    expect(dangerous).toHaveTextContent('Document refusé pour contenu dangereux')
    expect(dangerous).toHaveTextContent('Plateforme (contrôle automatique)')
    expect(dangerous).not.toHaveTextContent('Inconnu')
    expect(detailLines(DOCUMENT_ENTRIES[3])).toEqual([
      'Type : Word (DOCX)',
      'Taille : 10 Mo',
      `Base : ${KB_ID}`,
      'Motif : contenu dangereux',
    ])
    for (const entry of DOCUMENT_ENTRIES) {
      expect(detailLines(entry).join(' ')).not.toMatch(/Canari|CANARI|_/)
    }
  })

  it('accès administrateur à une base mis en évidence', async () => {
    mockFetch({
      'GET /api/organization/audit': json({
        items: [
          onBase(52, {
            action: 'knowledge_base.admin_access',
            details: { user_id: BOB_ID, role: 'reader' },
          }),
          onBase(51, {
            action: 'kb_member.added',
            details: { user_id: CAROLE_ID, role: 'editor' },
          }),
          onBase(50, {
            action: 'knowledge_base.admin_access',
            details: { user_id: BOB_ID, from_role: 'reader', to_role: 'owner' },
          }),
        ],
        next_before_id: null,
      }),
    })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })

    const [selfAdded, added, selfOwner] = within(table()).getAllByRole('row').slice(1)
    for (const row of [selfAdded, selfOwner]) {
      expect(within(row).getByRole('mark')).toHaveTextContent('Accès administrateur à une base')
      expect(row).toHaveTextContent(
        "Un administrateur s'est donné lui-même accès au contenu de cette base.",
      )
      expect(row).toHaveTextContent('Bob')
      expect(row).toHaveTextContent(`Base de connaissances ${KB_ID.slice(0, 8)}`)
    }
    expect(selfAdded).toHaveTextContent('Rôle dans la base : Lecteur')
    expect(selfOwner).toHaveTextContent('Rôle dans la base : Lecteur → Propriétaire de base')
    // An ordinary addition is not highlighted.
    expect(within(added).queryByRole('mark')).not.toBeInTheDocument()
    expect(added).not.toHaveTextContent('administrateur')
    expect(added).toHaveTextContent('Rôle dans la base : Éditeur')
  })

  it('détails des actions sur les bases et leurs membres, sans clé brute', () => {
    const lines = (fields: Partial<AuditEvent>) => detailLines(onBase(1, fields))
    expect(
      lines({ action: 'knowledge_base.created', details: { name: 'RH', level: 'confidential' } }),
    ).toEqual(['Nom : RH', 'Niveau : Confidentiel'])
    expect(
      lines({
        action: 'knowledge_base.renamed',
        details: { from_name: 'RH', to_name: 'Ressources humaines' },
      }),
    ).toEqual(['« RH » → « Ressources humaines »'])
    // AC-16: the level before and after.
    expect(
      lines({
        action: 'knowledge_base.level_changed',
        details: { from_level: 'standard', to_level: 'confidential' },
      }),
    ).toEqual(['Niveau : Standard → Confidentiel'])
    expect(
      lines({
        action: 'knowledge_base.deleted',
        details: { name: 'RH', level: 'standard', document_count: 3 },
      }),
    ).toEqual(['Nom : RH', 'Niveau : Standard', 'Documents supprimés avec la base : 3'])
    expect(
      lines({
        action: 'knowledge_base.owner_designated',
        details: { user_id: CAROLE_ID, role: 'owner' },
      }),
    ).toEqual([`Personne concernée : ${CAROLE_ID}`, 'Rôle dans la base : Propriétaire de base'])
    expect(lines({ action: 'knowledge_base.ownerless', details: { user_id: CAROLE_ID } })).toEqual(
      [`Personne concernée : ${CAROLE_ID}`],
    )
    expect(
      lines({ action: 'knowledge_base.access_denied', details: { permission: 'kb:read' } }),
    ).toEqual(['Permission : lire le contenu de la base'])
    expect(
      lines({
        action: 'kb_member.role_changed',
        details: { user_id: CAROLE_ID, from_role: 'editor', to_role: 'reader' },
      }),
    ).toEqual([`Personne concernée : ${CAROLE_ID}`, 'Rôle dans la base : Éditeur → Lecteur'])
    // FR-9: the memberships lost on leaving the organization.
    expect(
      lines({ action: 'kb_member.lost', details: { user_id: CAROLE_ID, role: 'owner' } }),
    ).toEqual([`Personne concernée : ${CAROLE_ID}`, 'Rôle dans la base : Propriétaire de base'])
    // The refusal of the last base Owner (FR-7).
    expect(
      lines({
        action: 'kb_member.removed',
        outcome: 'denied',
        details: { user_id: CAROLE_ID, role: 'owner', reason: 'last_knowledge_base_owner' },
      }),
    ).toEqual([
      `Personne concernée : ${CAROLE_ID}`,
      'Rôle dans la base : Propriétaire de base',
      'Motif : dernier Propriétaire de base',
    ])
    // A refusal on a base (AC-7): the base's permission; the base is the target, not repeated.
    expect(
      lines({
        action: 'permission.denied',
        outcome: 'denied',
        details: { permission: 'kb:write', knowledge_base_id: KB_ID },
      }),
    ).toEqual(['Permission : modifier les documents et les dossiers Drive de la base'])
    expect(
      lines({ action: 'permission.denied', details: { permission: 'kb:manage' } }),
    ).toEqual(['Permission : gérer la base et ses membres'])
    // The organization's roles stay the organization's.
    expect(
      detailLines(event(1, { action: 'member.left', details: { role: 'owner' } })),
    ).toEqual(['Rôle : Propriétaire'])
  })

  it('une Mission : de quoi elle était faite, jamais ce qu’elle disait (spec 033, AC-14)', async () => {
    mockFetch({
      'GET /api/organization/audit': json({
        items: [
          event(63, {
            action: 'agent.run',
            target_type: 'agent',
            target_id: 'mission',
            details: {
              stage: 'mission',
              capabilities: 'calculate,read,search,table,write',
              calculation_outcome: 'done',
              calculation_operations: 'filter,group',
              calculation_rows: '<1000',
              tasks: 5,
              dependencies: 6,
              tasks_failed: 2,
              tasks_avoided: 1,
              revisions: 2,
              ending: 'incomplete',
              limits: 'cost',
              plan: CANARY_TEXT,
              goal: CANARY_TEXT,
            },
          }),
          event(62, {
            action: 'agent.plan_decided',
            target_type: 'agent',
            target_id: 'mission',
            details: { decision: 'approved', tasks: 5, instructions: CANARY_TEXT },
          }),
        ],
        next_before_id: null,
      }),
    })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })
    const [run, decided] = within(table()).getAllByRole('row').slice(1)
    for (const line of [
      'Étape : mission',
      'Actions : Calculer, Lire, Chercher, Lire un tableau, Rédiger',
      'Calcul : fait',
      'Opérations : garder des lignes, regrouper',
      'Lignes lues : moins de 1 000',
      'Tâches : 5',
      'Dépendances : 6',
      'Tâches non faites ou échouées : 2',
      'Tâches évitées : 1',
      'Révisions du plan : 2',
      'État final : incomplet',
      'Limites atteintes : coût',
    ]) {
      expect(run).toHaveTextContent(line)
    }
    expect(decided).toHaveTextContent('Décision : approuvé')
    expect(table()).not.toHaveTextContent(CANARY_TEXT)
  })

  it("journal d'usage : exécution RAG et recherche directe, sans contenu", async () => {
    mockFetch({
      'GET /api/organization/audit': json({
        items: [
          event(61, {
            actor: { user_id: 'u-eve', name: 'Eve' },
            action: 'agent.run',
            target_type: 'agent',
            target_id: 'rag',
            details: {
              model_id: 'ollama:qwen3:1.7b',
              provider: 'ollama',
              mode: 'stream',
              result: 'completed',
              knowledge_base_ids: `${KB_ID},${KB2_ID}`,
              partial_access: true,
              passages: 6,
              document_ids: `${DOC_ID},${DOC2_ID}`,
              citations_kept: 2,
              citations_removed: 1,
              outcome: 'answered',
            },
          }),
          event(60, {
            actor: { user_id: 'u-eve', name: 'Eve' },
            action: 'knowledge_base.search',
            target_type: null,
            target_id: null,
            details: { knowledge_base_ids: KB_ID, passages: 0, document_ids: '' },
          }),
        ],
        next_before_id: null,
      }),
    })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })

    const [run, search] = within(table()).getAllByRole('row').slice(1)
    expect(run).toHaveTextContent('Assistant Documents')
    expect(run).toHaveTextContent('Eve')
    for (const line of [
      'Modèle : ollama:qwen3:1.7b (Local (Ollama))',
      'Résultat : terminée',
      `Bases : ${KB_ID}, ${KB2_ID}`,
      'Accès partiel : oui',
      'Passages : 6',
      `Documents : ${DOC_ID}, ${DOC2_ID}`,
      'Sources gardées : 2',
      'Sources retirées : 1',
      'Issue : Réponse avec sources',
    ]) {
      expect(run).toHaveTextContent(line)
    }
    expect(search).toHaveTextContent('Recherche directe dans des bases')
    expect(search).toHaveTextContent(`Bases : ${KB_ID}`)
    expect(search).toHaveTextContent('Passages : 0')
    expect(search).toHaveTextContent('Documents : aucun')
    for (const row of [run, search]) expect(row).not.toHaveTextContent(/_ids|citations_|partial/)
  })

  it('règles de modèles : modèles permis pour les bases confidentielles avant et après (AC-67)', () => {
    const rules = (from: string, to: string) =>
      detailLines(
        event(1, {
          action: 'models.rules_updated',
          details: {
            from_allowed_model_ids: 'anthropic:claude-opus-5-5,ollama:qwen3:1.7b',
            from_default_model_id: 'anthropic:claude-opus-5-5',
            to_allowed_model_ids: 'anthropic:claude-opus-5-5,ollama:qwen3:1.7b',
            to_default_model_id: 'anthropic:claude-opus-5-5',
            from_confidential_model_ids: from,
            to_confidential_model_ids: to,
          },
        }),
      )
    expect(rules('ollama:qwen3:1.7b', 'ollama:qwen3:1.7b,anthropic:claude-opus-5-5')).toContain(
      'Modèles permis pour les bases confidentielles : ollama:qwen3:1.7b → ollama:qwen3:1.7b, anthropic:claude-opus-5-5',
    )
    // An empty list is the empty string (plan, note after T042).
    expect(rules('', 'anthropic:claude-opus-5-5')).toContain(
      'Modèles permis pour les bases confidentielles : aucun → anthropic:claude-opus-5-5',
    )
    expect(rules('anthropic:claude-opus-5-5', '').join(' ')).not.toMatch(/confidential|_/)
  })

  it('motif lisible de chaque refus écrit par le serveur', () => {
    // Recopied from the backend: spec 001, refusals of a run (spec 003 and 004), base members,
    // uploads (file_checks.FileCheckCode and the name threats), the worker.
    const reasons = [
      'last_owner',
      'model_not_allowed',
      'conversation_model_fixed',
      'conversation_model_unavailable',
      'default_model_unavailable',
      'no_usable_model',
      'model_not_confidential',
      'conversation_model_not_confidential',
      'no_confidential_model',
      'embedding_model_unavailable',
      'conversation_knowledge_bases_fixed',
      'no_readable_knowledge_base',
      'last_knowledge_base_owner',
      'invalid_file_name',
      'unsupported_format',
      'file_type_mismatch',
      'invalid_text_file',
      'file_name_control_character',
      'file_name_bidi_control',
      'dangerous_content',
    ]
    const labels = reasons.map((reason) => detailLines(event(1, { details: { reason } }))[0])
    for (const label of labels) expect(label).toMatch(/^Motif : [^_]+$/)
    expect(new Set(labels).size).toBe(reasons.length)
  })
})

describe('AuditLogPanel — personne concernée (T087)', () => {
  const GINA_ID = '77777777-7777-4777-8777-777777777777'
  const named = (user_id: string, name: string | null) => ({ user_id, name })

  it("nom de la personne concernée affiché, identifiant en repli", async () => {
    const hostile = '<b>Carole</b> <img src=x onerror=alert(1)>'
    const items: AuditEvent[] = [
      // A member of a base, named by the server.
      onBase(90, {
        action: 'kb_member.added',
        details: { user_id: CAROLE_ID, role: 'editor' },
        subject: named(CAROLE_ID, 'Carole Dupont'),
      }),
      // A member of the organization (the target), named.
      event(89, {
        action: 'member.role_changed',
        target_type: 'member',
        target_id: CAROLE_ID,
        details: { from_role: 'member', to_role: 'guest' },
        subject: named(CAROLE_ID, 'Carole Dupont'),
      }),
      // Not named by the log: the id stays, in full in the details, its start in the target.
      onBase(88, {
        action: 'kb_member.removed',
        details: { user_id: GINA_ID, role: 'reader' },
        subject: named(GINA_ID, null),
      }),
      event(87, {
        action: 'member.removed',
        target_type: 'member',
        target_id: GINA_ID,
        details: { role: 'member' },
        subject: named(GINA_ID, null),
      }),
      // A name is untrusted: React text only.
      onBase(86, {
        action: 'knowledge_base.ownerless',
        details: { user_id: BOB_ID },
        subject: named(BOB_ID, hostile),
      }),
    ]
    const spy = mockFetch({
      'GET /api/organization/audit': json({ items, next_before_id: null }),
    })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })
    const [added, roleChanged, removed, memberRemoved, ownerless] = within(table())
      .getAllByRole('row')
      .slice(1)

    expect(added).toHaveTextContent('Personne concernée : Carole Dupont')
    expect(added).not.toHaveTextContent(CAROLE_ID)
    expect(detailLines(items[0])).toEqual([
      'Personne concernée : Carole Dupont',
      'Rôle dans la base : Éditeur',
    ])

    const target = within(roleChanged).getByText('Membre Carole Dupont')
    expect(target).toHaveAttribute('title', CAROLE_ID)
    expect(targetLabel(items[1])).toBe('Membre Carole Dupont')
    expect(roleChanged).toHaveTextContent('Membre → Invité')

    expect(removed).toHaveTextContent(`Personne concernée : ${GINA_ID}`)
    expect(targetLabel(items[3])).toBe(`Membre ${GINA_ID.slice(0, 8)}`)
    expect(memberRemoved).toHaveTextContent(`Membre ${GINA_ID.slice(0, 8)}`)

    expect(ownerless).toHaveTextContent(`Personne concernée : ${hostile}`)
    expect(table().querySelector('b, img, a')).toBeNull()
    expect(callsTo(spy, 'GET /api/organization/audit')).toHaveLength(1)
  })

  it('workflows : la personne nommée, une exécution sans auteur, aucun texte (AC-19)', async () => {
    const onWorkflow = (id: number, fields: Partial<AuditEvent>) =>
      event(id, { target_type: 'workflow', target_id: DOC_ID, ...fields })
    const items = [
      onWorkflow(73, {
        action: 'workflow.owner_changed',
        details: { from_user_id: null, user_id: CAROLE_ID, name: 'CANARI' },
        subject: named(CAROLE_ID, 'Carole Dupont'),
      }),
      onWorkflow(72, {
        action: 'workflow.deleted',
        details: { step_count: 5, by_administrator: true, instructions: 'CANARI' },
      }),
      onWorkflow(71, {
        actor: { user_id: null, name: null },
        action: 'workflow.run',
        details: { run_id: 'run-1', user_id: CAROLE_ID, result: 'stopped', answer: 'CANARI' },
        subject: named(CAROLE_ID, 'Carole Dupont'),
      }),
    ]
    mockFetch({ 'GET /api/organization/audit': json({ items, next_before_id: null }) })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })

    const [changed, deleted, ended] = within(table()).getAllByRole('row').slice(1)
    expect(changed).toHaveTextContent('Ancien propriétaire : aucun')
    expect(changed).toHaveTextContent('Nouveau propriétaire : Carole Dupont')
    expect(deleted).toHaveTextContent('Bob')
    expect(deleted).toHaveTextContent('Supprimé par un administrateur : oui')
    expect(ended).toHaveTextContent('Plateforme (contrôle automatique)')
    expect(ended).toHaveTextContent('Personne concernée : Carole Dupont')
    expect(table()).not.toHaveTextContent('CANARI')
  })

  it('sans subject : affichage inchangé', async () => {
    const lost = onBase(80, {
      action: 'kb_member.lost',
      details: { user_id: CAROLE_ID, role: 'owner' },
    })
    const nullSubject: AuditEvent = { ...ROLE_CHANGED, id: 79, subject: null }
    mockFetch({
      'GET /api/organization/audit': json({
        items: [lost, nullSubject, ROLE_CHANGED],
        next_before_id: null,
      }),
    })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })

    const [lostRow, nullRow, absentRow] = within(table()).getAllByRole('row').slice(1)
    expect(lostRow).toHaveTextContent(`Personne concernée : ${CAROLE_ID}`)
    expect(detailLines(lost)).toEqual([
      `Personne concernée : ${CAROLE_ID}`,
      'Rôle dans la base : Propriétaire de base',
    ])
    for (const row of [nullRow, absentRow]) {
      expect(row).toHaveTextContent(`Membre ${CAROLE_ID.slice(0, 8)}`)
      expect(row).toHaveTextContent('Membre → Invité')
    }
    expect(targetLabel(nullSubject)).toBe(`Membre ${CAROLE_ID.slice(0, 8)}`)
  })

  it('entrée de document : aucune personne', async () => {
    // Even if an entry about a document ever carried a person, nothing of them is shown (FR-66).
    const withPerson = DOCUMENT_ENTRIES.map((entry) => ({
      ...entry,
      details: { ...entry.details, user_id: GINA_ID },
      subject: named(GINA_ID, 'Gina Rossi'),
    }))
    mockFetch({
      'GET /api/organization/audit': json({ items: withPerson, next_before_id: null }),
    })
    render(<AuditLogPanel orgId="org-acme" />)
    await screen.findByRole('table', { name: "Journal d'audit" })

    expect(table()).not.toHaveTextContent(/Gina|Personne concernée/)
    expect(table()).not.toHaveTextContent(GINA_ID)
    withPerson.forEach((entry, i) => {
      expect(detailLines(entry)).toEqual(detailLines(DOCUMENT_ENTRIES[i]))
      expect(targetLabel(entry)).toBe(targetLabel(DOCUMENT_ENTRIES[i]))
    })
    const [uploaded] = within(table()).getAllByRole('row').slice(1)
    expect(within(uploaded).getByText(`Document ${DOC_ID.slice(0, 8)}`)).toHaveAttribute(
      'title',
      DOC_ID,
    )
    expect(uploaded).toHaveTextContent('Type : PDF')
    expect(uploaded).toHaveTextContent('Taille : 2,3 Mo')
  })
})

describe('targetLabel', () => {
  it.each([
    ['knowledge_base', 'Base de connaissances'],
    ['document', 'Document'],
  ] as const)('labels a %s target with its type and the start of its id', (type, label) => {
    const target = event(20, { target_type: type, target_id: '1a2b3c4d-0000-4000-8000-000000000000' })
    expect(targetLabel(target)).toBe(`${label} 1a2b3c4d`)
  })
})

describe('detailLines', () => {
  it.each([
    ['knowledge_bases:use', 'utiliser les bases de connaissances'],
    ['knowledge_bases:administer', 'administrer les bases de connaissances'],
    ['configured_agents:use', 'utiliser les assistants partagés'],
    ['configured_agents:create', 'créer des assistants'],
    ['configured_agents:administer', 'administrer les assistants'],
    ['spending:read_own', 'voir sa dépense'],
    ['spending:manage', "voir la dépense de l'organisation et gérer ses limites"],
    ['workflows:use', 'créer et lancer ses workflows'],
    ['workflows:administer', 'administrer les workflows'],
    ['results:export', 'envoyer un résultat vers Google'],
    ['results:manage_export', "permettre ou couper l'envoi vers Google et les fichiers"],
    ['results:download', 'télécharger un résultat en fichier'],
  ] as const)('labels the refused permission %s', (permission, label) => {
    expect(detailLines(event(1, { action: 'permission.denied', details: { permission } }))).toEqual(
      [`Permission : ${label}`],
    )
  })
})

// Spec 022 (FR-25, plan P7): the kind, the numbers and the reason; nothing else, even if received.
describe('envoi vers Google', () => {
  it('le type, les nombres et le motif, sans titre ni fichier', () => {
    const sent = event(30, {
      action: 'workflow_run.result_exported',
      target_type: 'workflow',
      details: {
        kind: 'spreadsheet',
        sections: 2,
        tables: 3,
        sources: 4,
        with_sources: true,
        title: 'Bilan secret',
        file_id: '1AbCdEfGhIjKlMn',
      },
    })
    expect(detailLines(sent)).toEqual([
      'Fichier : Google Sheets',
      'Sections : 2',
      'Tableaux : 3',
      'Sources : 4',
      'Avec les sources : oui',
    ])
    const refused = event(31, {
      action: 'workflow_run.result_exported',
      outcome: 'denied',
      details: { kind: 'document', reason: 'result_confidential', with_sources: false },
    })
    expect(detailLines(refused)).toEqual([
      'Fichier : Google Docs',
      'Avec les sources : non',
      'Motif : résultat tiré d’une base confidentielle',
    ])
    const changed = event(32, {
      action: 'organization.result_export_changed',
      details: { enabled: false },
    })
    expect(detailLines(changed)).toEqual(['Envoi vers Google : coupé'])
  })

  it('un fichier fait d’un résultat (spec 036, FR-16) : de même', () => {
    const made = event(33, {
      action: 'result.file_made',
      target_type: 'agent',
      details: { kind: 'slides', slides: 12, tables: 2, with_sources: true, title: 'Bilan secret' },
    })
    expect(detailLines(made)).toEqual([
      'Fichier : PowerPoint',
      'Tableaux : 2',
      'Diapositives : 12',
      'Avec les sources : oui',
    ])
    const refused = event(34, {
      action: 'result.file_made',
      outcome: 'denied',
      details: { kind: 'word', reason: 'result_files_disabled', with_sources: true },
    })
    expect(detailLines(refused)).toContain("Motif : fichiers coupés dans l'organisation")
    const changed = event(35, {
      action: 'organization.result_files_changed',
      details: { enabled: false },
    })
    expect(detailLines(changed)).toEqual(['Fichiers : coupés'])
  })
})


it('copilote : le réglage, et le nombre de sites sans dire lesquels', () => {
  const changed = event(1, {
    action: 'organization.copilot_access_changed',
    details: { before: 'off', after: 'confidential', site: 'secret.example' },
  })
  expect(detailLines(changed)).toEqual(['Copilote : coupé → pages confidentielles aussi'])
  const sites = event(2, {
    action: 'organization.copilot_sites_changed',
    details: { added: 2, removed: 1, site: 'secret.example' },
  })
  expect(detailLines(sites)).toEqual(['Sites ajoutés : 2 ; retirés : 1'])
})

it('copilote qui agit : des nombres, jamais une page, une valeur ni un site (spec 043, FR-21)', () => {
  const changed = event(1, {
    action: 'organization.copilot_actions_changed',
    details: { before: false, after: true, added: 1, removed: 0, site: 'secret.example' },
  })
  expect(detailLines(changed)).toEqual(['Agir : coupé → permis', 'Sites ajoutés : 1 ; retirés : 0'])
  const acted = event(2, {
    action: 'copilot.acted',
    details: { filled: 6, clicked: 1, confirmed: 1, refused: 0, undone: false, ending: 'done', value: 'TEMOIN' },
  })
  expect(detailLines(acted)).toEqual(['Champs remplis : 6', 'Clics : 1', 'Confirmés à part : 1', 'Fin : terminé'])
})

it('web : le réglage et des nombres, jamais un site ni une recherche (spec 037, AC-12)', () => {
  const changed = event(1, {
    action: 'organization.web_changed',
    details: { enabled: true, only_listed: false, added: 2, removed: 1, site: 'secret.example' },
  })
  expect(detailLines(changed)).toEqual([
    'Web : permis',
    'Liste : sites interdits',
    'Sites ajoutés : 2 ; retirés : 1',
  ])
  const run = event(2, {
    action: 'agent.run',
    details: {
      web_searches: 3, web_pages: 4, web_agreements: 2, web_refused: 1, reason: 'mission_no_web',
      web_words: 'secret',
    },
  })
  const lines = detailLines(run)
  expect(lines).toEqual(expect.arrayContaining([
    'Recherches sur le web : 3', 'Pages web lues : 4', 'Accords demandés : 2', 'Envois non faits : 1',
    "Motif : rien n'a pu être lu sur le web",
  ]))
  expect(lines.join(' ')).not.toContain('secret')
})

it("services d'une mission : des nombres, jamais un objet ni un paramètre (spec 044, AC-9)", () => {
  const run = event(2, {
    action: 'agent.run',
    details: {
      capabilities: 'mail,calendar,tool,write', reason: 'mission_no_service',
      services_found: 9, services_kept: 3, services_calls: 4, services_failed: 1,
      services_agreements: 2, services_refused: 1, services_words: 'secret',
    },
  })
  const lines = detailLines(run)
  expect(lines).toEqual(expect.arrayContaining([
    'Actions : Lire mes courriels, Lire mon agenda, Utiliser un outil externe, Rédiger',
    'Courriels et événements trouvés : 9', 'Courriels et événements lus : 3',
    "Appels d'outils externes : 4", 'Appels échoués : 1',
    'Accords demandés pour ces services : 2', 'Services refusés ou sans réponse : 1',
    'Motif : service refusé ou indisponible',
  ]))
  expect(lines.join(' ')).not.toContain('secret')
})

it('courriels : le réglage et les compteurs sans contenu des courriels', () => {
  const changed = event(1, {
    action: 'organization.mail_access_changed',
    details: { before: 'off', after: 'standard', subject: 'Secret' },
  })
  expect(detailLines(changed)).toEqual(['Lecture des courriels : coupée → permise'])
  const run = event(2, {
    action: 'workflow.run',
    details: { source: 'mail', emails_found: 5, emails_kept: 2, subject: 'Secret' },
  })
  expect(detailLines(run)).toEqual(expect.arrayContaining([
    'Source : courriels', 'Courriels trouvés : 5', 'Courriels gardés : 2',
  ]))
  expect(detailLines(run).join(' ')).not.toContain('Secret')
})

it("agenda : le réglage et les compteurs, avec les mots de l'agenda (spec 029, FR-18)", () => {
  const details = { before: 'standard', after: 'confidential' }
  expect(detailLines(event(1, { action: 'organization.calendar_access_changed', details }))).toEqual([
    "Lecture de l'agenda : permise → confidentielle",
  ])
  const run = event(2, {
    action: 'workflow.run',
    details: { source: 'calendar', emails_found: 5, emails_unread: 1 },
  })
  expect(detailLines(run)).toEqual(
    expect.arrayContaining(['Source : agenda', 'Événements trouvés : 5', 'Événements non lus : 1']),
  )
})

it('envoi de courriels : des nombres et une raison, jamais une adresse (spec 041, FR-22)', () => {
  const ended = event(1, {
    action: 'mail.batch_ended',
    details: {
      prepared: 23, set_aside: 2, sent: 11, refused: 0, uncertain: 1, not_sent: 11, removed: 0,
      reason: 'uncertain', to: 'eleve@ecole.example', subject: 'Secret',
    },
  })
  expect(detailLines(ended)).toEqual([
    'Préparés : 23',
    'Mis de côté : 2',
    'Envoyés : 11',
    'Incertains : 1',
    'Non envoyés : 11',
    expect.stringMatching(/^Fin : Un message est peut-être parti/),
  ])
  const changed = event(2, {
    action: 'organization.mail_sending_changed',
    details: { before: 'off', after: 'domain', batch_limit: 10, person_limit: 50, organization_limit: 200, domain: 'acme.example' },
  })
  const lines = detailLines(changed)
  expect(lines[0]).toBe('Envoi : Coupé → Vers notre domaine seulement')
  expect(lines).toContain('Messages par envoi : 10')
  expect(lines.join(' ')).not.toContain('acme.example')
})

it('envois automatiques : des nombres et une raison, jamais un texte (spec 045, FR-13)', () => {
  const activated = event(1, {
    action: 'mail.rule_activated',
    details: { per_sending: 10, per_day: 20, every_days: 7, days: 60, rule_id: 'r-1', text: 'Secret' },
  })
  expect(detailLines(activated)).toEqual([
    'Messages par envoi : 10',
    'Messages par jour : 20',
    'Jours entre deux messages à une adresse : 7',
    'Durée en jours : 60',
  ])
  const suspended = event(2, {
    action: 'mail.rule_suspended', details: { reason: 'numbers', sent: 4, rule_id: 'r-1' },
  })
  expect(detailLines(suspended)).toEqual([
    'Envoyés : 4',
    'Raison : nombre de messages inhabituel',
  ])
  const changed = event(3, {
    action: 'organization.mail_rules_changed', details: { allowed: false },
  })
  expect(detailLines(changed)).toEqual(['Envois automatiques coupés'])
  const ended = event(4, { action: 'mail.batch_ended', details: { sent: 3, by_rule: true } })
  expect(detailLines(ended)).toEqual(['Envoyés : 3', 'Sans clic, selon une règle'])
})
