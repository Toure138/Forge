/**
 * What the copilot never does on a page, and what needs its own agreement (spec 043, FR-8 to FR-10;
 * ADR-0036). Written rules, applied to every proposal as if Forge were hostile, and again just
 * before each gesture: neither a model nor the server can lift one. In doubt, it engages.
 *
 * A page may lie about its elements: every text that names one counts, the hidden ones included.
 */
import type { ElementSigns, SeenElement } from './hands'

export type Forbidden =
  | 'password'
  | 'code'
  | 'card'
  | 'account'
  | 'file'
  | 'robot'
  | 'pay'
  | 'sign'
  | 'accept'
  | 'delete'
  | 'share'
  | 'elsewhere'

/** Words without accents, case nor marks; `cardNumber` and `card-number` are two words. */
export function folded(text: string): string {
  return text
    .replace(/(\p{Ll})(\p{Lu})/gu, '$1 $2')
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
}

const words = (...patterns: string[]) => new RegExp(`(?:^| )(?:${patterns.join('|')})(?= |$)`, 'u')

/** Of a field, or of a button: what is about them is for the person alone. */
const SECRETS: readonly [Forbidden, RegExp][] = [
  [
    'password',
    words('mots? de passe', 'motdepasse', 'mdp', 'pass ?(word|wd|code|phrase)s?', 'pwd', 'code secret',
      'phrase secrete', 'secret (key|phrase)', 'cles? (api|secretes?|privees?)', '(api|private) keys?'),
  ],
  [
    'code',
    words('otp', 'totp', '2fa', 'mfa', 'one time (code|password)', 'a usage unique', 'code pin', 'pin( code)?',
      'code( de| d)? (verification|confirmation|securite|validation|authentification|activation)',
      'code (recu|sms|temporaire)', '(verification|security|confirmation|authentication|sms|login) code',
      '(double|two factor|2 factor|multi factor) (authentification|authentication)', 'two factor'),
  ],
  [
    'card',
    words('cvv2?', 'cvc2?', 'cryptogramme( visuel)?', 'card ?(number|num|no|holder|expir\\p{L}*|cvc|cvv)',
      '(credit|debit|bank|payment) card', 'cc ?(num|number|exp|name|csc|cvc|cvv)',
      '(numero|n|no)( de)?( la)? carte', 'carte (bancaire|bleue|de credit|de debit|de paiement)'),
  ],
  [
    'account',
    words('iban', 'bic', 'swift', 'rib', 'sort code', 'routing number', '(bank )?account (number|no)', 'bank account',
      'comptes? bancaires?', '(numero|n|no)( de| du)?( votre)? compte', 'coordonnees bancaires'),
  ],
  [
    'robot',
    words('(re|h)?captcha', 're captcha', 'turnstile', 'robots?', 'je suis (un )?humain', 'i am (a )?human', 'human verification'),
  ],
]

/** Of a click only: a field may well be called « Montant à payer ». */
const GESTURES: readonly [Forbidden, RegExp][] = [
  [
    'pay',
    words('pay', 'pays', 'payer', 'payez', 'paying', 'payments?', 'paiements?', 'regler', 'reglez', 'reglement', 'acheter', 'achetez',
      'achat', 'buy', 'purchase', 'check ?out', 'commander', 'commandez', '(passer|valider|confirmer)( la| ma| votre)? commande',
      '(place|confirm|submit)( your| my)? order', 'order now', 'virement', 'virer', 'transferer', '(wire|money|bank) transfer',
      'transfer (money|funds)', 'encherir', 'bid', 'don', 'faire un don', 'donate', 'rembourser', 'refund',
      's abonner', 'abonnez vous', 'subscribe', 'souscrire', 'apple pay', 'google pay', 'gpay', 'paypal'),
  ],
  [
    'sign',
    words('signer', 'signez', 'signature', 'signatures', 'parapher', 'sign(?! (in|out|up|off))', 'e sign', 'docusign'),
  ],
  [
    'accept',
    words('accept\\p{L}*', 'agree', 'agreed', 'consent\\p{L}*', 'approuve', 'conditions', 'terms', 'cg[uvs]', 'eula',
      'contrats?', 'contracts?', 'je certifie', 'i certify', 'j atteste', 'sur l honneur'),
  ],
  [
    'delete',
    words('supprim\\p{L}*', 'suppression', 'delet\\p{L}*', 'del', 'remov\\p{L}*', 'effacer', 'effacement', 'erase', 'detruire', 'destroy',
      'purge\\p{L}*', 'vider', 'corbeille', 'trash', 'poubelle', 'bin', 'wipe', 'resili\\p{L}*', 'cloturer', 'retirer',
      '(fermer|close)( le| mon| votre| my| your)? (compte|account)', 'desabonn\\p{L}*', 'desinscri\\p{L}*', 'unsubscribe',
      'revoquer', 'revoke', 'factory reset', 'tout reinitialiser'),
  ],
  [
    'share',
    words('partag\\p{L}*', 'shar(e|es|ed|ing)', 'invit\\p{L}*', 'permissions?', 'droits?( d acces)?',
      '(gerer|modifier|changer|manage|change|grant)( les| l| the)? acc(es|ess)', '(rendre|make( it)?) public', 'acces public',
      'securite', 'security', 'administrateur', 'make admin'),
  ],
  [
    'file',
    words('telecharg\\p{L}*', 'download\\p{L}*', 'export\\p{L}*', 'televers\\p{L}*', 'upload\\p{L}*', 'joindre', 'attach\\p{L}*',
      'pieces? jointes?', 'import\\p{L}*', 'parcourir', 'browse', '(deposer|choisir|ajouter|choose|select|add|drop)( un| le| vos| a| your)? (fichiers?|files?)'),
  ],
]

/** A click with one of these does something, whatever its shape. */
const ENGAGING = words('envo(i|yer|yez)', 'send', 'submit', 'soumettre', 'valider', 'validez', 'validate', 'confirm\\p{L}*', 'enregistr\\p{L}*',
  'save', 'sauvegard\\p{L}*', 'publi\\p{L}*', 'post', 'poster', 'cre(er|ez|ate)', 'ajouter', 'add', 'ok', 'oui', 'yes', 'appl(y|iquer)',
  'transmettre', 'repondre', 'reply', 'continu\\p{L}*', 'suivant', 'next', 'termin\\p{L}*', 'finish', 'done', 'go', 'reserver', 'book',
  'activer', 'desactiver', 'enable', 'disable', 'start', 'demarrer', 'lancer', 'run', 'update', 'mettre a jour', 'modifier', 'change',
  'se connecter', 'log ?(in|out)', 'sign (in|out|up)', '(se )?deconnecter', 'reset', 'reinitialiser', 'annuler', 'cancel')

const firstOf = (rules: readonly [Forbidden, RegExp][], text: string) =>
  rules.find(([, pattern]) => pattern.test(text))?.[0] ?? null

const isClicked = (kind: SeenElement['kind']) => kind === 'button' || kind === 'check'

/** Why only the person may use this element; null: the copilot may. */
export function forbidden(element: Pick<SeenElement, 'kind' | 'label' | 'signs'>): Forbidden | null {
  const { kind, signs } = element
  const told = signs.autocomplete.toLowerCase()
  if (signs.type === 'password' || /password/.test(told)) return 'password'
  if (signs.type === 'file' || signs.downloads) return 'file'
  if (/one-time-code/.test(told)) return 'code'
  if (/(^|\s)cc-/.test(told)) return 'card'
  if (signs.away) return 'elsewhere'
  const text = `${folded(element.label)} | ${folded(signs.names)}`
  return firstOf(SECRETS, text) ?? (isClicked(kind) ? firstOf(GESTURES, text) : null)
}

/** What is never written, whatever the field is called; an option is what choosing it does. */
export function forbiddenValue(kind: SeenElement['kind'], value: string): Forbidden | null {
  if (kind === 'choice') return firstOf(GESTURES, folded(value))
  return hasCard(value) ? 'card' : hasIban(value) ? 'account' : null
}

/** Whether it needs its own agreement, at the moment of doing it. */
export function engages(element: Pick<SeenElement, 'kind' | 'label' | 'signs'>): boolean {
  const { kind, label, signs } = element
  if (kind !== 'button') return signs.reacts
  return !hasNoEffect(label, signs)
}

/** Only the known shape of a tab, a fold or a sort, with a name, that sends nothing. */
function hasNoEffect(label: string, signs: ElementSigns): boolean {
  const name = folded(label)
  if (name === '' || signs.shape === null || signs.sends || signs.leads) return false
  return !ENGAGING.test(`${name} | ${folded(signs.names)}`)
}

/** Issuers, their lengths, and the Luhn key. A SIRET passes the key too: 14 digits are left out. */
function hasCard(text: string): boolean {
  const ISSUED = /^(4\d{12}(\d{3}){0,2}|5[1-5]\d{14}|2[2-7]\d{14}|3[47]\d{13}|(6\d|35)\d{14,17})$/
  return [...text.matchAll(/\d(?:[ .\-\u00a0\u202f]?\d){12,}/g)].some(([found]) => {
    const digits = found.replace(/\D/g, '')
    if (!ISSUED.test(digits)) return false
    const sum = [...digits].reverse().reduce((total, digit, at) => {
      const value = Number(digit) * (at % 2 === 0 ? 1 : 2)
      return total + (value > 9 ? value - 9 : value)
    }, 0)
    return sum % 10 === 0
  })
}

function hasIban(text: string): boolean {
  const compact = text.toUpperCase().replace(/[\s.-]/g, '')
  for (const { index } of compact.matchAll(/(?=[A-Z]{2}\d{2}[A-Z0-9]{11})/g)) {
    for (let length = 15; length <= 34 && index + length <= compact.length; length++) {
      const iban = compact.slice(index, index + length)
      if (!/^[A-Z0-9]+$/.test(iban)) break
      const moved = iban.slice(4) + iban.slice(0, 4)
      let rest = 0
      for (const char of moved) rest = Number(`${rest}${parseInt(char, 36)}`) % 97
      if (rest === 1 && isLengthOf(iban.slice(0, 2), length)) return true
    }
  }
  return false
}

/** Of the most usual countries; any other one counts whatever its length. */
function isLengthOf(country: string, length: number): boolean {
  const LENGTHS: Readonly<Record<string, number>> = {
    BE: 16, CH: 21, DE: 22, ES: 24, FR: 27, GB: 22, IT: 27, LU: 20, MA: 28, NL: 18, PT: 25, SN: 28, TN: 24, CI: 28, ML: 28, BF: 28, BJ: 28, TG: 28,
  }
  return (LENGTHS[country] ?? length) === length
}
