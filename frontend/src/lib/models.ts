/**
 * Models as shown in the UI (spec 003): French labels of the catalog's closed lists, and formats of
 * the cost and the context window. The Records are exhaustive over the contract's types (`api.ts`,
 * mirror of backend/app/schemas/models.py): `tsc` refuses a missing value.
 */
import type {
  CatalogModel,
  DataDestination,
  ModelCapability,
  ModelProvider,
  ModelRef,
  ModelStatus,
} from './api'

export const PROVIDER_LABELS: Readonly<Record<ModelProvider, string>> = {
  anthropic: 'Anthropic',
  google_genai: 'Google',
  openai: 'OpenAI',
  ollama: 'Local (Ollama)',
}

export const CAPABILITY_LABELS: Readonly<Record<ModelCapability, string>> = {
  tools: "Appels d'outils",
  streaming: 'Réponse en flux',
  reasoning: 'Réflexion',
  vision: 'Lecture des photos',
}

export const STATUS_LABELS: Readonly<Record<ModelStatus, string>> = {
  available: 'Disponible',
  provider_not_configured: 'Fournisseur non configuré',
  retired: 'Retiré',
}

/** Where the messages go (FR-1): the information an Admin decides from (US-1). */
export const DESTINATION_SENTENCES: Readonly<Record<DataDestination, string>> = {
  anthropic: 'Vos messages sont envoyés à Anthropic.',
  google: 'Vos messages sont envoyés à Google.',
  openai: 'Vos messages sont envoyés à OpenAI.',
  platform: "Vos messages restent sur l'infrastructure de la plateforme.",
}

/** Where the documents of an analysis go (spec 012, FR-3), said before the person approves. */
export const DOCUMENTS_SENTENCES: Readonly<Record<ModelProvider, string>> = {
  anthropic: 'Le texte des documents sera envoyé à Anthropic.',
  google_genai: 'Le texte des documents sera envoyé à Google.',
  openai: 'Le texte des documents sera envoyé à OpenAI.',
  ollama: "Le texte des documents restera sur l'infrastructure de la plateforme.",
}

const PRICE = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 2 })
const AMOUNT = new Intl.NumberFormat('fr-FR', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
const COUNT = new Intl.NumberFormat('fr-FR')

/**
 * Indicative cost (FR-1): the published price, « Prix non communiqué » while it is not confirmed
 * (never a figure), or a model hosted by the platform.
 */
export function formatCost({ pricing, cost }: Pick<CatalogModel, 'pricing' | 'cost'>): string {
  switch (pricing) {
    case 'platform':
      return 'Hébergé par la plateforme, sans facturation au token'
    case 'unconfirmed':
      return 'Prix non communiqué'
    case 'per_token': {
      if (cost === null) return 'Prix non communiqué'
      const input = PRICE.format(cost.input_usd_per_mtok)
      const output = PRICE.format(cost.output_usd_per_mtok)
      return `${input} $ / ${output} $ par million de tokens (entrée / sortie)`
    }
  }
}

function dollars(usd: number, round: (cents: number) => number): string {
  // The server counts in millionths of a dollar: a whole number of them, or 0.07 would round up.
  const cents = round(Math.round(usd * 1_000_000) / 10_000)
  return `${AMOUNT.format(cents / 100)}\u00a0$`
}

/**
 * « 1,88 $ » for 1.871234 $, an amount spent or a maximum: rounded up, so never less than it is,
 * and never « 0,00 $ » for something spent (spec 013).
 */
export function formatSpending(usd: number): string {
  return dollars(usd, Math.ceil)
}

/** What is left before a limit: rounded down, so never more than it is. */
export function formatRemaining(usd: number): string {
  return dollars(usd, Math.floor)
}

export function formatContextWindow(tokens: number): string {
  return `${COUNT.format(tokens)} tokens`
}

/** « Gemini 3.5 Flash · Google »: the model of a conversation and its provider (FR-21). */
export function modelRefLabel(model: Pick<ModelRef, 'display_name' | 'provider'>): string {
  return `${model.display_name} · ${PROVIDER_LABELS[model.provider]}`
}
