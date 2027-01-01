/** Display labels of the automatic choice (spec 038); exhaustive over the contract's closed words. */
import type { ChoiceMode, ChoiceRule, ChoiceView, Strength, UsageMode } from './api'
import { formatSpending } from './models'

export const MODE_LABELS: Readonly<Record<ChoiceMode, string>> = {
  direct: 'Réponse directe',
  question: 'Question sur documents',
  analysis: 'Analyse',
  mission: 'Mission',
}

/** The agent of each mode, as `app/api/routes/choices.py`. */
export const MODE_AGENTS: Readonly<Record<ChoiceMode, string>> = {
  direct: 'assistant',
  question: 'rag',
  analysis: 'analyst',
  mission: 'mission',
}

export const USAGE_LABELS: Readonly<Record<UsageMode, string>> = {
  ...MODE_LABELS,
  configured: 'Assistants partagés',
  choice: 'Choix du mode',
  photo: 'Lecture de photos',
  guide: "Création d'assistants",
}

export const STRENGTH_LABELS: Readonly<Record<Strength, string>> = {
  fast: 'Rapide',
  balanced: 'Équilibré',
  strong: 'Fort',
}

/** FR-3: why this mode. */
export const RULE_SENTENCES: Readonly<Record<ChoiceRule, string>> = {
  person: 'Vous avez choisi ce mode.',
  no_document: "Votre demande n'a besoin d'aucun document.",
  one_answer: 'Votre demande attend une réponse précise, tirée de vos documents.',
  several_documents: 'Votre demande porte sur plusieurs documents ensemble.',
  several_steps: 'Votre demande comporte plusieurs étapes.',
  unclear: "Votre demande n'est pas assez précise : Forge commence par le plus simple.",
  mission_not_offered:
    'Votre demande comporte plusieurs étapes, mais les Missions ne sont pas proposées ici.',
  mission_waiting: 'Votre message complète la mission en attente.',
  regular: 'Votre demande doit se refaire à des dates régulières.',
  fallback: "Forge n'a pas pu lire ce que vous attendez : il cherche dans vos documents.",
}

/** « 0,03 $ au plus » and what it is the maximum of. */
export function mostSentence({ max_cost_usd, cost_of }: ChoiceView): string {
  if (max_cost_usd === null) return 'sans coût'
  const most = `${formatSpending(max_cost_usd)} au plus`
  switch (cost_of) {
    case 'answer':
      return most
    case 'call':
      return `${most} par appel`
    case 'preparation':
      return `${most} pour préparer le plan`
  }
}

/** An answer costs little, and far less than its maximum: read under « Détails » (spec 050, FR-8). */
const TELLS_ITS_COST: Readonly<Record<ChoiceMode, boolean>> = {
  direct: false,
  question: false,
  analysis: true,
  mission: true,
}

/** « Analyse · Gemini 4 Hydrogen · 0,03 $ au plus », for a screen reader too. */
export function choiceSentence(choice: ChoiceView): string {
  const said = [MODE_LABELS[choice.mode], choice.model.display_name]
  if (TELLS_ITS_COST[choice.mode]) said.push(mostSentence(choice))
  return said.join(' · ')
}
