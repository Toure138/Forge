import { describe, expect, it } from 'vitest'
import {
  CAPABILITY_LABELS,
  DESTINATION_SENTENCES,
  PROVIDER_LABELS,
  STATUS_LABELS,
  formatContextWindow,
  formatCost,
  modelRefLabel,
} from './models'

// Recopied from backend/app/schemas/models.py (the Literals of the contract), in their order.
const PROVIDERS = ['anthropic', 'google_genai', 'openai', 'ollama']
const CAPABILITIES = ['tools', 'streaming', 'reasoning']
const STATUSES = ['available', 'provider_not_configured', 'retired']
const DESTINATIONS = ['anthropic', 'google', 'openai', 'platform']

describe('lib/models', () => {
  it('every provider, destination, capability and status has a French label', () => {
    // The Records are exhaustive (tsc refuses a missing value); the keys mirror the backend lists.
    const cases: [Readonly<Record<string, string>>, string[]][] = [
      [PROVIDER_LABELS, PROVIDERS],
      [CAPABILITY_LABELS, CAPABILITIES],
      [STATUS_LABELS, STATUSES],
      [DESTINATION_SENTENCES, DESTINATIONS],
    ]
    for (const [labels, keys] of cases) {
      expect(Object.keys(labels).sort()).toEqual([...keys].sort())
      const values = Object.values(labels)
      for (const value of values) expect(value).toMatch(/[A-Za-zÀ-ÿ]/)
      expect(new Set(values).size).toBe(values.length)
    }
    expect(PROVIDER_LABELS).toEqual({
      anthropic: 'Anthropic',
      google_genai: 'Google',
      openai: 'OpenAI',
      ollama: 'Local (Ollama)',
    })
    expect(CAPABILITY_LABELS.tools).toBe("Appels d'outils")
    expect(STATUS_LABELS.provider_not_configured).toBe('Fournisseur non configuré')
    expect(STATUS_LABELS.retired).toBe('Retiré')
  })

  it('formats cost per million tokens (input / output)', () => {
    const perToken = (input: number, output: number) =>
      formatCost({
        pricing: 'per_token',
        cost: { input_usd_per_mtok: input, output_usd_per_mtok: output },
      })
    expect(perToken(3, 15)).toBe('3 $ / 15 $ par million de tokens (entrée / sortie)')
    expect(perToken(0.5, 1.25)).toBe('0,5 $ / 1,25 $ par million de tokens (entrée / sortie)')
  })

  it('formats a platform-hosted model without per-token billing', () => {
    expect(formatCost({ pricing: 'platform', cost: null })).toBe(
      'Hébergé par la plateforme, sans facturation au token',
    )
  })

  it('an unconfirmed price is not communicated, without any figure', () => {
    // FR-1 amended (decision of 2026-11-29, review M1).
    expect(formatCost({ pricing: 'unconfirmed', cost: null })).toBe('Prix non communiqué')
    // Defensive: a published price without its figures is not invented.
    expect(formatCost({ pricing: 'per_token', cost: null })).toBe('Prix non communiqué')
  })

  it('destination sentence per destination', () => {
    expect(DESTINATION_SENTENCES).toEqual({
      anthropic: 'Vos messages sont envoyés à Anthropic.',
      google: 'Vos messages sont envoyés à Google.',
      openai: 'Vos messages sont envoyés à OpenAI.',
      platform: "Vos messages restent sur l'infrastructure de la plateforme.",
    })
  })

  it('formats the context window and names a model with its provider', () => {
    expect(formatContextWindow(16_384).replace(/\s/g, ' ')).toBe('16 384 tokens')
    expect(formatContextWindow(1_048_576).replace(/\s/g, ' ')).toBe('1 048 576 tokens')
    expect(modelRefLabel({ display_name: 'Gemini 3.5 Flash', provider: 'google_genai' })).toBe(
      'Gemini 3.5 Flash · Google',
    )
  })
})
