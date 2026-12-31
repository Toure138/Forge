import type {
  EmailRuleStatus,
  EveryDays,
  PlaceKind,
  RuleEnded,
  RuleHold,
  RuleSuspended,
} from './api'

/** The words of the rules by which emails leave without a click (spec 045). */

export const KIND_LABELS: Readonly<Record<PlaceKind, string>> = {
  name: 'Un nom',
  date: 'Une date',
  number: 'Un nombre',
  reference: 'Une référence',
}

export const EVERY_LABELS: readonly [EveryDays, string][] = [
  [7, 'Une fois par semaine au plus'],
  [14, 'Une fois toutes les deux semaines au plus'],
  [30, 'Une fois par mois au plus'],
]

export const RULE_STATUS_LABELS: Readonly<Record<EmailRuleStatus, string>> = {
  active: 'Actif',
  suspended: 'Suspendu',
  ended: 'Terminé',
}

export const RULE_REASON_LABELS: Readonly<Record<RuleSuspended | RuleEnded, string>> = {
  numbers: 'nombre de messages inhabituel',
  refused: 'trop de refus',
  uncertain: 'un message est peut-être parti',
  table: 'le tableau a changé',
  method: 'la méthode a changé',
  authorization: "l'autorisation d'envoi a changé",
  person: 'coupé par son auteur',
  administrator: 'coupé par un administrateur',
  date: 'date de fin atteinte',
  replaced: 'remplacé',
  left: "départ de l'organisation",
  guest: 'passage en Invité',
}

/** Why emails that could have left alone wait for a click. */
export function heldBecause(held: RuleHold): string {
  if (held === 'other_answers') return 'Vos réponses ne sont pas celles de votre règle.'
  if (held === 'over_limit') return "Il y a plus de messages que votre règle n'en permet."
  return `Envoi automatique suspendu : ${RULE_REASON_LABELS[held]}.`
}

const PROBLEMS: Readonly<Record<string, string>> = {
  kinds: 'Choisissez un genre pour chaque valeur du texte.',
  unknown_column: "Une valeur entre accolades n'est pas une colonne du tableau.",
  row_value: "Le texte contient une valeur d'une seule ligne du tableau.",
  html: 'Le texte ne peut pas contenir de HTML.',
  hidden: 'Le texte contient des caractères invisibles.',
  unreadable: 'Il faut un objet et un texte.',
  nothing: 'Aucun message ne partirait : vérifiez le genre de chaque valeur.',
  over_limit: 'Il y a plus de messages que ces limites ne le permettent.',
  too_many: 'Il y a plus de messages que permis en une fois.',
}

/** What to change in a rule that the server refused. */
export const ruleProblem = (reason: string | null): string =>
  (reason !== null && Object.hasOwn(PROBLEMS, reason) && PROBLEMS[reason]) ||
  'Cette règle ne peut rien envoyer.'

/** The names between braces, each once, as the server reads them. */
export function placesOf(subject: string, text: string): string[] {
  const found = `${subject}\n${text}`.matchAll(/\{([^{}\n]+)\}/g)
  return [...new Set([...found].map(([, name]) => name))]
}
