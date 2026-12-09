import { describe, expect, it } from 'vitest'
import {
  CITATION_STATUS_MESSAGES,
  GENERIC_ERROR,
  OUTCOME_MESSAGES,
  PROCESSING_ERROR_MESSAGES,
  errorMessage,
  messageFor,
  partialAccessMessage,
} from './errors'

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
      "Aucun modèle n'est utilisable pour cet agent dans votre organisation. Contactez un administrateur.",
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
