import { describe, expect, it } from 'vitest'
import type { SpendingRefusal, WorkflowRule } from './api'
import {
  CITATION_STATUS_MESSAGES,
  DRIVE_MAY_BE_MISSING,
  DRIVE_NOTICE_MESSAGES,
  DRIVE_RESULT_MESSAGES,
  GENERIC_ERROR,
  OUTCOME_MESSAGES,
  PROCESSING_ERROR_MESSAGES,
  SKIP_REASON_MESSAGES,
  SUSPENSION_MESSAGES,
  WORKFLOW_RULE_MESSAGES,
  errorMessage,
  messageFor,
  partialAccessMessage,
} from './errors'
import * as messages from './errors'

// Every code of the plan (« Contrat API »), plus the client codes of lib/api.ts.
const BACKEND_CODES = [
  'not_authenticated',
  'csrf_failed',
  'permission_denied',
  'organization_required',
  'organization_not_found',
  'not_found',
  'conversation_not_found',
  'agent_not_found',
  'already_member',
  'invitation_already_pending',
  'last_owner',
  'invitation_expired',
]
const CLIENT_CODES = ['validation_error', 'network_error', 'agent_error']

it('provides messages for attachment refusals', () => {
  for (const code of ['attachment_level_required', 'too_many_attachments', 'attachment_quota_full',
    'conversation_closed', 'attachment_not_found']) {
    expect(messageFor(code)).not.toBe(GENERIC_ERROR)
  }
})

it('an image that cannot be seen says nothing of its document (spec 028)', () => {
  expect(messageFor('preview_not_found')).toBe("Cette image n'est pas disponible.")
})

it('a duplicate attachment names the file of the discussion, never a base (spec 017, AC-5)', () => {
  const name = 'Offre <b>Globex</b>.pdf'
  const caught = (code: string) =>
    errorMessage({ code, existingDocument: { id: 'd-1', name } }, { purpose: 'attachment' })

  expect(caught('duplicate_name')).toBe(
    `Un fichier joint à cette discussion porte déjà ce nom : « ${name} ». Renommez votre fichier ou supprimez l'ancien.`,
  )
  expect(caught('duplicate_content')).toBe(
    `Ce contenu est déjà joint à cette discussion sous le nom « ${name} ».`,
  )
  for (const code of ['duplicate_name', 'duplicate_content']) {
    const unnamed = messageFor(code, { purpose: 'attachment' })
    expect(unnamed).not.toBe(GENERIC_ERROR)
    expect(unnamed).not.toMatch(/base/)
  }
  // Any other code keeps its own message.
  expect(messageFor('storage_full', { purpose: 'attachment' })).toBe(messageFor('storage_full'))
})
// Spec 003 (FR-33): refusals and errors of the models (tasks.md, journal of phase 4).
const MODEL_CODES = [
  'model_not_allowed',
  'conversation_model_fixed',
  'conversation_model_unavailable',
  'default_model_unavailable',
  'no_usable_model',
  'model_unavailable',
  'model_not_available',
  // Models screen (spec 003, 422): its own message since spec 004 (T069).
  'invalid_model_rules',
]

describe('model error messages', () => {
  it('maps every model error code to its own French message', () => {
    const all = [...BACKEND_CODES, ...CLIENT_CODES, ...MODEL_CODES].map((c) => messageFor(c))

    for (const code of MODEL_CODES) expect(messageFor(code)).not.toBe(GENERIC_ERROR)
    expect(new Set(all).size).toBe(all.length)
    expect(messageFor('model_not_allowed')).toBe(
      "Ce modèle n'est pas autorisé dans votre organisation.",
    )
    expect(messageFor('conversation_model_unavailable')).toBe(
      "Le modèle de cette conversation n'est plus utilisable. Démarrez une nouvelle conversation.",
    )
    expect(messageFor('default_model_unavailable')).toBe(
      'Le modèle par défaut de votre organisation est indisponible. Choisissez un autre modèle ou contactez un administrateur.',
    )
    expect(messageFor('no_usable_model')).toBe(
      "Aucun modèle n'est utilisable pour cet assistant dans votre organisation. Contactez un administrateur.",
    )
    expect(messageFor('model_unavailable')).toBe(
      'Le modèle est momentanément indisponible. Réessayez plus tard ou démarrez une conversation avec un autre modèle.',
    )
  })

  it('invalid_model_rules has its own message, which says the rules (spec 004, T069)', () => {
    expect(messageFor('invalid_model_rules')).toBe(
      'Ces règles ne sont pas valides : autorisez au moins un modèle, choisissez le modèle par défaut parmi eux, et ne permettez pour les bases confidentielles que des modèles autorisés.',
    )
    expect(
      errorMessage({ code: 'invalid_model_rules', status: 422, message: 'Raw server message.' }),
    ).toBe(messageFor('invalid_model_rules'))
  })

  it('model_unavailable can name the model', () => {
    expect(messageFor('model_unavailable', { model: 'Gemini 3.5 Flash' })).toBe(
      'Le modèle Gemini 3.5 Flash est momentanément indisponible. Réessayez plus tard ou démarrez une conversation avec un autre modèle.',
    )
    expect(errorMessage({ code: 'model_unavailable' }, { model: 'GPT-5.5' })).toContain(
      'Le modèle GPT-5.5 est',
    )
    // Only this message names the model; the others stay as they are.
    expect(messageFor('model_not_allowed', { model: 'GPT-5.5' })).toBe(
      messageFor('model_not_allowed'),
    )
  })

  it('never exposes the raw server message', () => {
    const raw = 'AnthropicRateLimitError: sk-ant-canary-123 quota exceeded'
    for (const code of MODEL_CODES) {
      const error = Object.assign(new Error(raw), { code, status: 409 })
      expect(errorMessage(error)).toBe(messageFor(code))
      expect(errorMessage(error)).not.toContain('canary')
    }
  })
})

describe('messageFor', () => {
  it('maps every backend error code to a French message', () => {
    const messages = [...BACKEND_CODES, ...CLIENT_CODES].map((c) => messageFor(c))

    for (const message of messages) {
      expect(message).not.toBe(GENERIC_ERROR)
      expect(message).toMatch(/[a-zà-ÿ]/i)
    }
    // Each code has its own message.
    expect(new Set(messages).size).toBe(messages.length)
    expect(messageFor('last_owner')).toBe("L'organisation doit garder au moins un Propriétaire.")
    expect(messageFor('already_member')).toBe("Cette personne est déjà membre de l'organisation.")
  })

  it('falls back to a generic message for unknown codes', () => {
    expect(messageFor('something_new')).toBe(GENERIC_ERROR)
    expect(messageFor('http_error')).toBe(GENERIC_ERROR)
    expect(messageFor('constructor')).toBe(GENERIC_ERROR)
  })

  it('never exposes the raw message', () => {
    const raw = 'psycopg.errors.UniqueViolation: duplicate key acme-secret'
    const withCode = Object.assign(new Error(raw), { code: 'last_owner' })

    expect(errorMessage(withCode)).toBe(messageFor('last_owner'))
    expect(errorMessage(new Error(raw))).toBe(GENERIC_ERROR)
    expect(errorMessage(raw)).toBe(GENERIC_ERROR)
    expect(errorMessage({ code: 42, message: raw })).toBe(GENERIC_ERROR)
  })
})

// --- Spec 004 (AC-85, FR-72, R8) ---------------------------------------------------------------

// Every new error code of the plan (« Codes d'erreur nouveaux »), in its order.
const KB_CODES = [
  'knowledge_base_not_found',
  'not_a_knowledge_base_member',
  'document_not_found',
  'member_not_found',
  'citation_not_found',
  'member_not_eligible',
  'already_a_member',
  'last_knowledge_base_owner',
  'unsupported_format',
  'file_type_mismatch',
  'invalid_text_file',
  'invalid_file_name',
  'file_too_large',
  'length_required',
  'too_many_files',
  'storage_full',
  'duplicate_name',
  'duplicate_content',
  'knowledge_bases_required',
  'knowledge_bases_not_supported',
  'conversation_knowledge_bases_fixed',
  'no_readable_knowledge_base',
  'model_not_confidential',
  'conversation_model_not_confidential',
  'no_confidential_model',
  'embedding_model_unavailable',
]
// Recopied from backend/app/schemas/documents.py (`DocumentErrorReason`) and agents.py.
const REASONS = [
  'password_protected',
  'unreadable',
  'no_text',
  'too_long',
  'dangerous_content',
  'timeout',
  'internal_error',
]
const OUTCOMES_WITHOUT_ANSWER = ['not_found', 'no_source', 'no_documents']
const CITATION_STATES = ['document_deleted', 'access_removed']

/** Words and marks of a technical text: codes, markup, HTTP statuses, internals (FR-72). */
const TECHNICAL =
  /[_{}<>`\\[\]|]|https?:|\b\d{3}\b|\b(?:http|api|json|uuid|sse|sha|null|undefined|error|exception|embeddings?|bge|docling|worker|token|utf|kb)\b/i

function expectHumanMessage(message: string): void {
  expect(message).not.toBe(GENERIC_ERROR)
  expect(message).toMatch(/^[A-ZÀ-Ý]/)
  expect(message).toMatch(/[.!]$/)
  expect(message).not.toMatch(TECHNICAL)
}

const partial = partialAccessMessage({ readable: 1, total: 3 })
const spec004Messages = (): string[] => [
  ...KB_CODES.map((code) => messageFor(code)),
  ...Object.values(PROCESSING_ERROR_MESSAGES),
  ...Object.values(OUTCOME_MESSAGES),
  ...Object.values(CITATION_STATUS_MESSAGES),
  partial,
]

describe('message propre à chaque code, raison et issue de la spec 004', () => {
  it.each(KB_CODES)('code %s', (code) => {
    expectHumanMessage(messageFor(code))
    expect(errorMessage({ code, status: 409, message: 'Raw server message.' })).toBe(
      messageFor(code),
    )
  })

  it('each processing reason, outcome and citation state has its message', () => {
    // Exhaustive Records over the contract's lists; recopied keys, so a new value fails here.
    expect(Object.keys(PROCESSING_ERROR_MESSAGES).sort()).toEqual([...REASONS].sort())
    expect(Object.keys(OUTCOME_MESSAGES).sort()).toEqual([...OUTCOMES_WITHOUT_ANSWER].sort())
    expect(Object.keys(CITATION_STATUS_MESSAGES).sort()).toEqual([...CITATION_STATES].sort())
    for (const message of [
      ...Object.values(PROCESSING_ERROR_MESSAGES),
      ...Object.values(OUTCOME_MESSAGES),
      ...Object.values(CITATION_STATUS_MESSAGES),
    ]) {
      expectHumanMessage(message)
    }
    // « document trop long » (AC-85), and the words of FR-28, FR-43, FR-45, FR-48 and FR-49.
    expect(PROCESSING_ERROR_MESSAGES.too_long).toMatch(/^Document trop long/)
    expect(PROCESSING_ERROR_MESSAGES.password_protected).toMatch(/protégé par mot de passe/)
    expect(PROCESSING_ERROR_MESSAGES.unreadable).toMatch(/illisible ou corrompu/)
    expect(PROCESSING_ERROR_MESSAGES.no_text).toMatch(/Aucun texte exploitable/)
    expect(OUTCOME_MESSAGES.no_source).toBe(
      "Je n'ai pas trouvé de source vérifiable pour répondre à cette question.",
    )
    expect(OUTCOME_MESSAGES.no_documents).toBe('Aucun document indexé dans ces bases.')
    expect(OUTCOME_MESSAGES.not_found).toBe(
      'Je ne trouve pas cette information dans les documents.',
    )
    expect(CITATION_STATUS_MESSAGES.document_deleted).toMatch(/^Document supprimé/)
    expect(CITATION_STATUS_MESSAGES.access_removed).toMatch(/^Accès retiré/)
  })

  it('partial access says how many bases of the conversation are no longer readable', () => {
    expectHumanMessage(partial)
    // FR-47: « vous n'avez plus accès à N des M bases de cette conversation ».
    expect(partial).toMatch(/^Vous n'avez plus accès à 2 des 3 bases de cette conversation\./)
    expect(partialAccessMessage({ readable: 2, total: 3 })).toMatch(/à 1 des 3 bases/)
    expect(partialAccessMessage({ readable: 4, total: 10 })).toMatch(/à 6 des 10 bases/)
  })

  it('every message is its own, also against the codes of the previous specs', () => {
    const all = [
      ...spec004Messages(),
      ...[...BACKEND_CODES, ...CLIENT_CODES, ...MODEL_CODES].map((c) => messageFor(c)),
    ]
    expect(new Set(all).size).toBe(all.length)
  })

  it('duplicate_content names the existing document', () => {
    const name = 'Contrat <b>A</b> été.pdf'
    const expected = `Ce contenu existe déjà dans cette base sous le nom « ${name} ».`

    expect(messageFor('duplicate_content', { existingDocument: name })).toBe(expected)
    // From the caught error (`ApiError.existingDocument`, read from `existing_document`).
    const error = Object.assign(new Error('Raw server message.'), {
      status: 409,
      code: 'duplicate_content',
      existingDocument: { id: 'd-1', name },
    })
    expect(errorMessage(error)).toBe(expected)
    // Without the name (never expected from the server): still its own message, no name.
    expect(messageFor('duplicate_content')).toBe(
      'Ce contenu existe déjà dans cette base, sous un autre nom.',
    )
    expect(errorMessage({ code: 'duplicate_content', existingDocument: null })).toBe(
      messageFor('duplicate_content'),
    )
    expect(errorMessage({ code: 'duplicate_content', existingDocument: { name: 7 } })).toBe(
      messageFor('duplicate_content'),
    )
    // Only this code names a document.
    expect(messageFor('duplicate_name', { existingDocument: name })).toBe(
      messageFor('duplicate_name'),
    )
  })

  it('embedding_model_unavailable has its own message, without technical words (R8)', () => {
    expect(messageFor('embedding_model_unavailable')).toBe(
      'La recherche dans les documents est momentanément indisponible. Réessayez dans quelques minutes.',
    )
  })

  it('the messages of the plan, word for word', () => {
    expect(messageFor('storage_full')).toBe("L'espace de stockage de votre organisation est plein.")
    expect(messageFor('no_confidential_model')).toBe(
      "Aucun modèle n'est permis pour les bases confidentielles dans votre organisation. Contactez un administrateur.",
    )
    expect(messageFor('conversation_model_not_confidential')).toBe(
      "Le modèle de cette conversation n'est pas permis pour une base confidentielle. Démarrez une nouvelle conversation.",
    )
  })

  it('never exposes the raw server message of a spec 004 refusal', () => {
    const raw = 'IntegrityError: uq_documents_sha256 key (acme-secret.pdf) already exists'
    for (const code of KB_CODES) {
      const error = Object.assign(new Error(raw), { code, status: 409 })
      expect(errorMessage(error)).toBe(messageFor(code))
      expect(errorMessage(error)).not.toContain('acme-secret')
    }
  })
})

// --- Spec 006 (AC-65, FR-63) -------------------------------------------------------------------

// Every new error code of the plan (« Codes d'erreur nouveaux »), in its order.
const DRIVE_CODES = [
  'drive_unavailable',
  'drive_unreachable',
  'drive_not_connected',
  'drive_reconnect_required',
  'drive_folder_not_found',
  'drive_root_not_allowed',
  'drive_mount_overlap',
  'drive_mount_limit',
  'drive_mount_not_found',
  'drive_mount_suspended',
  'drive_mount_not_suspended',
  'drive_sync_too_soon',
  'drive_document_not_deletable',
]
// Recopied from backend/app/schemas/drive.py: a value added or forgotten fails here.
const DRIVE_LISTS: [string, Readonly<Record<string, string>>, string[]][] = [
  [
    'raisons de suspension',
    SUSPENSION_MESSAGES,
    [
      'holder_connection_unusable',
      'holder_not_editor',
      'holder_left_organization',
      'holder_lost_folder_access',
    ],
  ],
  [
    "raisons d'un fichier ignoré",
    SKIP_REASON_MESSAGES,
    ['unsupported_format', 'file_type_mismatch', 'file_too_large', 'export_failed'],
  ],
  [
    'résultats de ?drive=',
    DRIVE_RESULT_MESSAGES,
    ['connected', 'denied', 'partial', 'wrong_account', 'blocked', 'expired', 'error'],
  ],
  [
    'avertissements',
    DRIVE_NOTICE_MESSAGES,
    [
      'drive_not_connected',
      'drive_reconnect_required',
      'drive_unreachable',
      'drive_unavailable',
      'drive_not_permitted',
    ],
  ],
]

describe('spec 009 : un Invité ne peut être que Lecteur', () => {
  it('le refus le dit, sans dire pourquoi cette personne est refusée', () => {
    expect(messageFor('member_not_eligible')).toBe(
      'Cette personne ne peut pas recevoir ce rôle : elle doit faire partie de votre organisation, et un Invité ne peut être que Lecteur.',
    )
  })
})

describe('limites de dépense (spec 013)', () => {
  const spending = (changes: Partial<SpendingRefusal> = {}): SpendingRefusal => ({
    limit: 'person',
    renews_on: '2027-02-01',
    free_model_available: false,
    needed_usd: null,
    available_usd: null,
    ...changes,
  })
  const shown = (changes: Partial<SpendingRefusal> = {}) =>
    messageFor('spending_limit_reached', { spending: spending(changes) }).replace(/\s/g, ' ')

  it('chaque limite atteinte a son message, sa date et sa conduite à tenir', () => {
    // Word for word (spec, « Comportement attendu »).
    expect(shown()).toBe(
      'Vous avez atteint votre limite du mois. Elle se renouvelle le 1er février. Contactez un administrateur.',
    )
    expect(shown({ limit: 'organization' })).toBe(
      'Votre organisation a atteint sa limite du mois. Elle se renouvelle le 1er février. Contactez un administrateur.',
    )
    expect(shown({ limit: 'platform' })).toBe(
      'La plateforme a atteint sa limite du mois. Elle se renouvelle le 1er février. Contactez un administrateur.',
    )
  })

  it("un modèle gratuit n'est proposé que s'il en existe un permis", () => {
    for (const limit of ['person', 'organization', 'platform'] as const) {
      expect(shown({ limit })).not.toMatch(/gratuit/)
      expect(shown({ limit, free_model_available: true })).toMatch(
        / Contactez un administrateur, ou commencez une conversation avec un modèle gratuit\.$/,
      )
    }
  })

  it("accord d'une analyse : ce qu'elle peut encore coûter, et ce qu'il me reste", () => {
    // Rounded apart, so the two amounts always show why it is refused.
    expect(shown({ needed_usd: 1.710001, available_usd: 1.709999 })).toBe(
      "Cette analyse peut encore coûter 1,72 $ au plus, et il vous reste 1,70 $ ce mois-ci. Votre limite se renouvelle le 1er février. Contactez un administrateur.",
    )
  })

  it("accord refusé par une autre limite : jamais ce qu'il lui reste", () => {
    expect(shown({ limit: 'organization', needed_usd: 1.7 })).toBe(
      "Cette analyse peut encore coûter 1,70 $ au plus : c'est plus que ce qu'il reste à votre organisation ce mois-ci. Sa limite se renouvelle le 1er février. Contactez un administrateur.",
    )
    expect(shown({ limit: 'platform', needed_usd: 1.7 })).toBe(
      "Cette analyse peut encore coûter 1,70 $ au plus : c'est plus que ce qu'il reste à la plateforme ce mois-ci. Sa limite se renouvelle le 1er février. Contactez un administrateur.",
    )
  })

  it.each([
    ['person', "Vous pouvez changer cette limite dans l'onglet « Dépenses »", 'commencer'],
    ['organization', "Vous pouvez changer cette limite dans l'onglet « Dépenses »", 'commencer'],
    ['platform', "Contactez l'exploitant de la plateforme", 'commencez'],
  ] as const)('avec spending:manage, le conseil suit la limite [%s]', (limit, advice, start) => {
    const said = (canManageSpending?: boolean, changes: Partial<SpendingRefusal> = {}) =>
      messageFor('spending_limit_reached', {
        spending: spending({ limit, ...changes }),
        canManageSpending,
      }).replace(/\s/g, ' ')
    const tail = (text: string) => text.split('se renouvelle le 1er février. ')[1]

    for (const changes of [{}, { needed_usd: 1.7 }]) {
      expect(tail(said(true, changes))).toBe(`${advice}.`)
      expect(tail(said(true, { ...changes, free_model_available: true }))).toBe(
        `${advice}, ou ${start} une conversation avec un modèle gratuit.`,
      )
    }
    // Without the permission, or when it is unknown: the advice for everyone.
    expect(tail(said(false))).toBe('Contactez un administrateur.')
    expect(said(undefined)).toBe(said(false))
  })

  it('sans détails lisibles, ou au-dessus du plafond : un message propre', () => {
    for (const code of ['spending_limit_reached', 'limit_above_platform_cap']) {
      expectHumanMessage(messageFor(code))
      expect(errorMessage({ code, status: 409 })).toBe(messageFor(code))
    }
    expect(messageFor('limit_above_platform_cap', { platformCapUsd: 40 }).replace(/\s/g, ' ')).toBe(
      'Aucune limite ne peut dépasser 40,00 $, le plafond fixé par la plateforme.',
    )
  })
})

// Every code of the configured agents (spec 009, « Contrat API »), `agent_not_found` included.
const AGENT_CODES = [
  'agent_not_found',
  'agent_default_model_unavailable',
  'no_readable_agent_knowledge_base',
  'too_many_agent_knowledge_bases',
  'person_not_eligible',
  'agent_already_shared',
  'share_not_found',
  // Spec 015.
  'draft_changed',
  'draft_not_found',
  'nothing_to_publish',
  'version_not_found',
  'version_published',
  'no_knowledge_base_left',
]

describe('assistants configurés (spec 009)', () => {
  it.each(AGENT_CODES)('code %s', (code) => {
    expectHumanMessage(messageFor(code))
    expect(errorMessage({ code, status: 409, message: 'Raw server message.' })).toBe(
      messageFor(code),
    )
  })

  it('chaque code a son propre message', () => {
    const all = [
      ...AGENT_CODES.map((code) => messageFor(code)),
      ...spec004Messages(),
      ...DRIVE_CODES.map((code) => messageFor(code)),
      ...[...BACKEND_CODES, ...CLIENT_CODES, ...MODEL_CODES]
        .filter((code) => code !== 'agent_not_found')
        .map((code) => messageFor(code)),
    ]
    expect(new Set(all).size).toBe(all.length)
  })

  it('ne disent pas pourquoi un assistant, une personne ou une base manque', () => {
    // FR-9: deleted, unshared or of another organization, the agent looks the same.
    expect(messageFor('agent_not_found')).toBe("Cet assistant n'est plus disponible.")
    // FR-7, AC-5: an unknown person and one of another organization get this same text.
    expect(messageFor('person_not_eligible')).toBe(
      "Cette personne ne peut pas être choisie pour cet assistant. Vérifiez qu'elle fait partie de votre organisation et que son rôle le permet.",
    )
    // FR-11: neither the bases nor their number.
    expect(messageFor('no_readable_agent_knowledge_base')).toBe(
      "Vous n'avez accès à aucune base de cet assistant. Contactez son propriétaire ou un administrateur.",
    )
  })
})

describe('codes, raisons et résultats Drive : messages distincts sans texte technique', () => {
  it.each(DRIVE_CODES)('code %s', (code) => {
    expectHumanMessage(messageFor(code))
    const raw = 'HttpError 403 https://www.googleapis.com/drive/v3/files/1Secret acme-secret'
    const error = Object.assign(new Error(raw), { code, status: 409 })
    expect(errorMessage(error)).toBe(messageFor(code))
  })

  it.each(DRIVE_LISTS)('%s', (_name, messages, values) => {
    expect(Object.keys(messages).sort()).toEqual([...values].sort())
    for (const message of Object.values(messages)) expectHumanMessage(message)
  })

  it('every message is its own, also against those of the previous specs', () => {
    const all = [
      ...DRIVE_CODES.map((code) => messageFor(code)),
      ...DRIVE_LISTS.flatMap(([, messages]) => Object.values(messages)),
      messageFor('drive_sync_too_soon', { retryAfterSeconds: 540 }),
      ...spec004Messages(),
      ...[...BACKEND_CODES, ...CLIENT_CODES, ...MODEL_CODES].map((c) => messageFor(c)),
    ]
    expect(new Set(all).size).toBe(all.length)
  })

  it('drive_sync_too_soon gives the delay in whole minutes, never less than one', () => {
    const after = (retryAfterSeconds: number | null) =>
      errorMessage({ code: 'drive_sync_too_soon', status: 429, retryAfterSeconds })
    expect(after(540)).toBe('Vous pourrez relancer la synchronisation dans 9 min.')
    expect(after(541)).toBe('Vous pourrez relancer la synchronisation dans 10 min.')
    expect(after(3)).toBe('Vous pourrez relancer la synchronisation dans 1 min.')
    expect(after(null)).toBe(messageFor('drive_sync_too_soon'))
  })

  it('drive_mount_suspended says its reason; an unknown one stays general', () => {
    const suspended = (reason: string | null) =>
      errorMessage({ code: 'drive_mount_suspended', status: 409, reason })
    for (const [reason, message] of Object.entries(SUSPENSION_MESSAGES)) {
      expect(suspended(reason)).toBe(message)
    }
    expect(suspended('quota')).toBe(messageFor('drive_mount_suspended'))
    expect(suspended('constructor')).toBe(messageFor('drive_mount_suspended'))
    expect(suspended(null)).toBe(messageFor('drive_mount_suspended'))
  })

  it('the messages of the spec and of the plan, word for word', () => {
    expect(messageFor('drive_folder_not_found')).toBe('Dossier introuvable ou inaccessible.')
    expect(messageFor('drive_document_not_deletable')).toBe(
      'Ce document vient de Drive : retirez-le du dossier dans Drive (puis resynchronisez), ou débranchez le dossier.',
    )
    expect(DRIVE_RESULT_MESSAGES.blocked).toBe(
      "L'administrateur de votre domaine Google n'autorise pas Forge à accéder à Drive.",
    )
    // FR-43: the only thing said of the Drive documents left out, whatever the question.
    expect(DRIVE_NOTICE_MESSAGES.drive_not_connected).toBe(
      'Les documents venus de Drive ne sont pas pris en compte : connectez votre Drive.',
    )
    expect(DRIVE_NOTICE_MESSAGES.drive_reconnect_required).toBe(
      'Les documents venus de Drive ne sont pas pris en compte : renouvelez la connexion de votre Drive.',
    )
    // Spec 009 (FR-15): a Guest is never invited to connect a Drive.
    expect(DRIVE_NOTICE_MESSAGES.drive_not_permitted).not.toMatch(/connect|renouvel/i)
    for (const message of Object.values(DRIVE_NOTICE_MESSAGES)) {
      expect(message).toMatch(/^Les documents venus de Drive ne sont pas pris en compte : /)
      expect(message).not.toMatch(/\d|certains|exclu|masqué|caché/i)
    }
  })

  it("« accès retiré » ne dit pas lequel des deux droits manque (base ou Drive)", () => {
    expect(CITATION_STATUS_MESSAGES.access_removed).toBe(
      "Accès retiré : vous n'avez plus accès à ce document.",
    )
  })
})

// Spec 012, plan « Contrat API » and « Événements SSE ».
describe("codes de l'Analyste et des Missions (specs 012 et 033)", () => {
  const ANALYSIS_CODES = [
    'agent_requires_approval',
    'plan_not_pending',
    'analysis_already_running',
    'documents_not_in_plan',
    'analysis_access_lost',
    'analysis_model_not_allowed',
    'analysis_stopped',
    // Spec 033.
    'mission_not_planned',
    'mission_request_too_long',
    'mission_changed',
    'mission_access_lost',
    'mission_model_not_allowed',
    'mission_stopped',
  ]

  it('chaque code a son propre message, sans texte du serveur', () => {
    const others = [...BACKEND_CODES, ...CLIENT_CODES, ...MODEL_CODES]
    const all = [...ANALYSIS_CODES, ...others].map((code) => messageFor(code))
    for (const code of ANALYSIS_CODES) {
      expect(messageFor(code)).not.toBe(GENERIC_ERROR)
      expect(errorMessage({ code, message: 'Raw server message.' })).toBe(messageFor(code))
    }
    expect(new Set(all).size).toBe(all.length)
  })

  it("l'avis Drive est fixe : ni nombre, ni raison, ni certitude", () => {
    expect(DRIVE_MAY_BE_MISSING).toBe('Des documents Drive peuvent manquer.')
  })

  it("l'accès perdu ne dit pas quel droit manque, ni pour quel document", () => {
    expect(messageFor('analysis_access_lost')).not.toMatch(/drive|base|\d/i)
  })
})

// Spec 018, FR-5 and plan « Messages principaux », word for word.
describe('workflows (spec 018)', () => {
  const RULES: Readonly<Record<WorkflowRule, string>> = {
    step_count: 'Un workflow compte de 2 à 6 étapes.',
    ask_first: 'Placez Demander au début : les questions sont posées avant le lancement.',
    search_once: 'Ajoutez Chercher : les étapes suivantes ont besoin de documents.',
    read_after_search: 'Placez Lire après Chercher : il lit les documents trouvés.',
    approve_before_step:
      'Placez Faire valider avant une autre étape : ici, rien ne dépend de cet accord.',
    write_last: "Terminez par Rédiger : c'est l'étape qui écrit le résultat.",
    mail_alone: "Choisissez une seule source : des bases ou vos courriels.",
    mail_approval:
      "Ajoutez Faire valider puis Lire après Chercher : vous verrez la liste de vos courriels avant que Forge ne les lise.",
    calendar_alone: 'Choisissez une seule source : des bases ou votre agenda.',
    calendar_approval:
      'Ajoutez Faire valider puis Lire après Chercher : vous verrez la liste de vos événements avant que Forge ne les lise.',
  }
  const MESSAGES = {
    launch_changed: 'Le workflow, ses bases ou son coût ont changé. Vérifiez avant de lancer.',
    run_in_progress:
      'Une exécution, une analyse ou une mission est déjà en cours. Attendez sa fin, ou arrêtez-la.',
    too_many_waiting_runs:
      "Trois exécutions attendent déjà votre accord. Répondez à l'une d'elles d'abord.",
    approval_expired: 'Le délai de 24 heures est passé. Relancez le workflow.',
    access_lost:
      "L'exécution s'est arrêtée : une partie des informations n'est plus disponible.",
    answers_too_long: 'Vos réponses sont trop longues. Raccourcissez la plus longue.',
    mail_disabled: 'La lecture des courriels est coupée dans votre organisation.',
    mail_not_authorized: 'Autorisez la lecture de vos courriels pour lancer ou relancer ce workflow.',
    mail_reconnect_required: "Renouvelez l'autorisation de lecture de vos courriels puis relancez le workflow.",
    mail_unreachable: 'Google ne répond pas. Relancez le workflow plus tard.',
    calendar_disabled: "La lecture de l'agenda est coupée dans votre organisation.",
    calendar_not_authorized: 'Autorisez la lecture de votre agenda pour lancer ou relancer ce workflow.',
    calendar_reconnect_required:
      "Renouvelez l'autorisation de lecture de votre agenda puis relancez le workflow.",
    calendar_unreachable: 'Google Agenda ne répond pas. Relancez le workflow plus tard.',
  }
  const OTHERS = [
    'invalid_workflow',
    'too_many_workflows',
    'invalid_answers',
    'approval_closed',
    'documents_not_in_list',
    'run_stopped',
  ]

  it.each(Object.entries(RULES))('règle %s', (rule, message) => {
    const workflow = { rule: rule as WorkflowRule, step_index: 1 }
    expect(errorMessage({ code: 'invalid_workflow', status: 422, workflow })).toBe(message)
    expect(WORKFLOW_RULE_MESSAGES[workflow.rule]).toBe(message)
  })

  it.each(Object.entries(MESSAGES))('code %s', (code, message) => {
    expect(errorMessage({ code, message: 'Raw server message.' })).toBe(message)
  })

  it('chaque code et chaque règle a son propre message, sans texte du serveur', () => {
    const codes = [...Object.keys(MESSAGES), ...OTHERS]
    const others = [...BACKEND_CODES, ...CLIENT_CODES, ...MODEL_CODES]
    const all = [...codes, ...others].map((code) => messageFor(code))
    for (const code of codes) expectHumanMessage(messageFor(code))
    expect(new Set([...all, ...Object.values(RULES)]).size).toBe(
      all.length + Object.keys(RULES).length,
    )
    // An unknown rule: the general message, never what the server wrote.
    const unknown = { code: 'invalid_workflow', workflow: { rule: 'constructor', step_index: 0 } }
    expect(errorMessage(unknown)).toBe(messageFor('invalid_workflow'))
  })

  it("l'accès perdu ne dit pas quel droit manque, ni pour quel document", () => {
    expect(messageFor('access_lost')).not.toMatch(/drive|base|document|\d/i)
  })

  it("l'écran d'un workflow ne parle ni de conversation ni d'assistant ; le chat ne change pas", () => {
    const inWorkflow = (code: string) => messageFor(code, { purpose: 'workflow' })
    for (const code of [
      'not_found',
      'no_readable_knowledge_base',
      'agent_default_model_unavailable',
      'no_usable_model',
      'model_unavailable',
      'agent_error',
    ]) {
      expectHumanMessage(inWorkflow(code))
      expect(inWorkflow(code)).not.toMatch(/conversation|agent/i)
      expect(inWorkflow(code)).not.toBe(messageFor(code))
    }
    expect(messageFor('no_readable_knowledge_base')).toMatch(/cette conversation/)
    expect(messageFor('agent_default_model_unavailable')).toMatch(/cet assistant/)
    expect(inWorkflow('launch_changed')).toBe(messageFor('launch_changed'))
  })

  // Spec 020 (C1): the rule, never which case it is.
  it("partage d'un workflow : un seul refus pour toute personne non éligible", () => {
    const inWorkflow = (code: string) => messageFor(code, { purpose: 'workflow' })
    expect(inWorkflow('person_not_eligible')).toBe(
      "Cette personne ne peut pas être choisie pour ce workflow. Vérifiez qu'elle fait partie de votre organisation et qu'elle n'est pas Invitée.",
    )
    expect(messageFor('workflow_already_shared')).toBe('Cette personne a déjà accès à ce workflow.')
    expect(inWorkflow('share_not_found')).toBe(
      "Ce workflow n'est déjà plus partagé avec cette personne.",
    )
    expect(messageFor('person_not_eligible')).toMatch(/cet assistant/)
    expect(messageFor('share_not_found')).toMatch(/Cet assistant/)
  })
})

// Spec 021, plan « Frontend ».
it('messages de la proposition', () => {
  const ofProposal = (code: string) => messageFor(code, { purpose: 'proposal' })
  const failed =
    "La proposition n'a pas pu être préparée. Réessayez, ou partez d'un exemple. Ce que le modèle a utilisé est compté sur votre budget."
  expect(messageFor('proposal_rejected')).toBe(failed)
  expect(messageFor('proposal_cost_changed')).toBe(
    'Le coût maximal a changé. Vérifiez le nouveau montant avant de renvoyer votre demande.',
  )
  // Rejected or down: the same words, and no technical detail (FR-15).
  expect(ofProposal('model_unavailable')).toBe(failed)
  expect(ofProposal('agent_error')).toBe(failed)
  // A proposal is neither a conversation, nor an agent, nor a run.
  for (const code of ['access_lost', 'no_usable_model', 'model_not_allowed']) {
    expectHumanMessage(ofProposal(code))
    expect(ofProposal(code)).not.toMatch(/conversation|assistant|exécution/i)
  }
  const spending = {
    limit: 'person',
    renews_on: '2027-01-01',
    free_model_available: false,
    needed_usd: 0.34,
    available_usd: 0.1,
  } satisfies SpendingRefusal
  expect(messageFor('spending_limit_reached', { purpose: 'proposal', spending })).toMatch(
    /^Cette demande peut coûter .* au plus, et il vous reste /,
  )
})

// Spec 026 (FR-20): a cited passage is a « source ».
it('aucun message ne dit citation', () => {
  const codes = [...BACKEND_CODES, ...CLIENT_CODES, ...MODEL_CODES, ...KB_CODES, ...DRIVE_CODES, ...AGENT_CODES]
  const texts = Object.values(messages).flatMap((value) =>
    typeof value === 'string' ? value : typeof value === 'object' ? Object.values(value) : [],
  )
  for (const text of [...codes.map((code) => messageFor(code)), ...texts]) {
    expect(text).not.toMatch(/citation/i)
  }
  expect(messageFor('citation_not_found')).toBe('Cette source est introuvable.')
})

// Spec 022: a sending to Google. Each code its own message, none naming a base nor a document.
describe('envoi vers Google (spec 022)', () => {
  const CODES = [
    'workflow_run_not_found',
    'result_not_recognized',
    'result_export_disabled',
    'result_has_no_table',
    'result_confidential',
    'result_access_lost',
    'export_not_authorized',
    'export_reconnect_required',
    'result_export_in_progress',
    'result_too_large',
    'export_refused',
    'export_unreachable',
    'export_uncertain',
  ]

  it('chaque code a son propre message, sans texte du serveur ni mot technique', () => {
    const others = [...BACKEND_CODES, ...CLIENT_CODES, ...MODEL_CODES]
    const all = [...CODES, ...others].map((code) => messageFor(code))
    expect(new Set(all).size).toBe(all.length)
    for (const code of CODES) {
      expectHumanMessage(messageFor(code))
      expect(errorMessage({ code, status: 409, message: 'Raw server message.' })).toBe(
        messageFor(code),
      )
    }
  })

  it('les messages de la spec, mot pour mot ; un refus ne nomme ni base ni document', () => {
    expect(messageFor('result_confidential')).toBe(
      "Ce résultat vient d'une base confidentielle : il ne peut pas sortir de Forge.",
    )
    expect(messageFor('export_uncertain')).toBe(
      'Le fichier a peut-être été créé : vérifiez votre Google Drive avant de réessayer.',
    )
    expect(messageFor('result_access_lost')).not.toMatch(/base|document|\d/i)
    expect(messageFor('export_refused')).toMatch(/Réessayez/)
  })
})


it('messages MCP sans détail du serveur', () => {
  expect(messageFor('tool_server_unreachable')).toBe('Forge n’a pas pu joindre ce serveur.')
  expect(messageFor('tool_changed')).toBe('Cet outil a changé. Consultez sa nouvelle version.')
  expect(messageFor('confirmation_expired')).toBe('La demande de confirmation a expiré. Rien n’est parti.')
})

it('explains a deleted conversation', () => {
  expect(messageFor('conversation_deleted')).toBe('Cette conversation a été supprimée.')
})

describe('message propre à chaque refus du copilote (spec 042)', () => {
  it.each([
    'copilot_links_limit',
    'copilot_link_not_found',
    'copilot_link_invalid',
    'copilot_off',
    'copilot_confidential_off',
    'copilot_site_forbidden',
    'copilot_actions_off',
    'copilot_link_cannot_act',
    'copilot_site_not_listed',
    'copilot_actions_confidential',
    'copilot_no_proposal',
    'copilot_sources_changed',
  ])('code %s', (code) => {
    expectHumanMessage(messageFor(code))
  })
})

it('says when a suspended organization is erased, as soon as the server gives it (spec 030)', () => {
  const code = 'organization_suspended'
  expect(errorMessage({ code, deletionDueAt: '2027-01-12T10:00:00Z' })).toBe(
    'Cette organisation sera supprimée le 12 janvier 2027.',
  )
  for (const known of [code, 'organization_name_mismatch', 'deletion_not_scheduled']) {
    expect(messageFor(known)).not.toBe(GENERIC_ERROR)
  }
})
