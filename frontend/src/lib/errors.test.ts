import { describe, expect, it } from 'vitest'
import { GENERIC_ERROR, errorMessage, messageFor } from './errors'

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
