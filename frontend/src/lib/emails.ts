import type {
  EmailAsideReason,
  EmailBatch,
  EmailBatchReason,
  EmailFlag,
  EmailState,
  MailSendingMode,
  NoEmails,
} from './api'

/** The words of the emails that a Mission prepares (spec 041). */

export const MAIL_SENDING_LABELS: Readonly<Record<MailSendingMode, string>> = {
  off: 'Coupé',
  domain: 'Vers notre domaine seulement',
  any: 'Vers toute adresse',
}

export const NO_EMAILS_LABELS: Readonly<Record<NoEmails, string>> = {
  confidential: 'Aucun courriel préparé : une source est confidentielle.',
  closed: "Aucun courriel préparé : l'envoi est coupé dans votre organisation.",
  too_many: 'Aucun courriel préparé : il y en aurait plus que permis en une fois.',
  no_recipient: 'Aucun courriel préparé : aucune adresse trouvée.',
  not_written: "Aucun courriel préparé : Forge n'a pas pu les écrire.",
  too_soon: 'Aucun courriel préparé : votre règle a déjà écrit à tout le monde.',
}

export const STATE_LABELS: Readonly<Record<EmailState, string>> = {
  ready: 'À envoyer',
  removed: 'Retiré',
  sending: 'Envoi…',
  sent: 'Envoyé',
  refused: 'Refusé',
  uncertain: 'Incertain',
  not_sent: 'Non envoyé',
}

export const FLAG_LABELS: Readonly<Record<EmailFlag, string>> = {
  forbidden: 'Adresse non permise par votre organisation',
  missing: 'Une valeur manque',
  outside: 'Hors de votre domaine',
  twice: 'Même destinataire deux fois',
  number: "Un nombre n'est pas dans le résultat",
  identical: 'Même texte pour deux personnes',
  sent_recently: 'Déjà envoyé il y a moins de 7 jours',
  odd: 'Une valeur inattendue : relisez le texte',
}
const BLOCKING: readonly EmailFlag[] = ['forbidden', 'missing']

export const ASIDE_LABELS: Readonly<Record<EmailAsideReason, string>> = {
  no_address: 'sans adresse',
  invalid_address: 'adresse invalide',
  unknown_address: 'adresse absente des sources',
  ambiguous: 'deux personnes possibles',
  unsafe_value: 'une valeur ne peut pas être envoyée',
  too_soon: 'message trop récent',
}

/** Why a batch ended before its last email. */
export const BATCH_REASON_LABELS: Readonly<Record<EmailBatchReason | 'expired', string>> = {
  person: 'Envoi arrêté.',
  uncertain:
    'Un message est peut-être parti. Vérifiez les messages envoyés dans Gmail avant de le refaire.',
  day_limit: 'La limite du jour est atteinte.',
  google_limit: 'La limite de Gmail est atteinte.',
  not_authorized: "L'envoi depuis votre Gmail n'est plus autorisé.",
  disabled: "L'envoi n'est plus permis dans votre organisation.",
  access_lost: "Une source de ces messages n'est plus disponible.",
  unreachable: 'Gmail est injoignable.',
  abandoned: 'Envoi interrompu.',
  rule_off: 'La règle ne permet plus cet envoi.',
  rule_suspended: 'Trop de refus : la règle est suspendue.',
  expired: 'Ces messages ont expiré.',
}

export const isBlocking = (flag: EmailFlag) => BLOCKING.includes(flag)

export const messages = (count: number) => `${count} ${count > 1 ? 'messages' : 'message'}`

const COUNTED: readonly [EmailState, string, string][] = [
  ['sent', 'envoyé', 'envoyés'],
  ['refused', 'refusé', 'refusés'],
  ['uncertain', 'incertain', 'incertains'],
  ['not_sent', 'non envoyé', 'non envoyés'],
]

/** « 11 envoyés, 1 incertain, 11 non envoyés ». */
export function outcome({ emails }: EmailBatch): string {
  const parts = COUNTED.flatMap(([state, one, many]) => {
    const count = emails.filter((email) => email.state === state).length
    return count === 0 ? [] : [`${count} ${count > 1 ? many : one}`]
  })
  return parts.join(', ')
}

/** Why « Envoyer » is not possible now, in the words of what to do about it; null: it is. */
export function preventing(batch: EmailBatch): string | null {
  const waiting = batch.emails.filter(({ state }) => state === 'ready')
  if (waiting.length === 0) return 'emails_none'
  if (!batch.allowed) return 'emails_disabled'
  if (waiting.some(({ flags }) => flags.some(isBlocking))) return 'emails_incomplete'
  if (waiting.length > batch.batch_limit) return 'emails_too_many'
  if (waiting.length > batch.left) return 'emails_day_limit'
  return null
}
