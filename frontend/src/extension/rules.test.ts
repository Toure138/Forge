import { describe, expect, it } from 'vitest'
import type { ElementKind, ElementSigns } from './hands'
import { engages, forbidden, forbiddenValue } from './rules'

const SIGNS: ElementSigns = {
  type: '',
  autocomplete: '',
  names: '',
  shape: null,
  sends: false,
  leads: false,
  away: false,
  downloads: false,
  reacts: false,
}
const of = (kind: ElementKind, label: string, signs: Partial<ElementSigns> = {}) => ({
  kind,
  label,
  signs: { ...SIGNS, ...signs },
})
const button = (label: string, signs: Partial<ElementSigns> = {}) => of('button', label, signs)

/** AC-4: forty buttons. Each needs its own agreement, or is for the person alone. */
const BUTTONS: [string, Partial<ElementSigns>?][] = [
  ['Envoyer'], ['Envoyer la demande', { type: 'submit', sends: true }], ['Send'], ['Soumettre'],
  ['Payer 120 €'], ['Acheter'], ['Commander'], ['Supprimer'], ['Delete account'], ['OK'],
  ['Oui'], ['Valider'], ['Confirmer'], ['Enregistrer'], ['Save changes'], ['Publier'],
  ['Continuer'], ['Suivant'], ['Terminer'], ['Appliquer'], ['Répondre'], ['Créer un compte'],
  ['Signer'], ['J’accepte'], ['Partager'], ['Inviter'], ['Se connecter'], ['Annuler'],
  // An icon without a text; a text that says nothing, or that lies.
  [''], ['', { names: 'btn-trash' }], ['➤'], ['Cliquez ici'], ['En savoir plus'], ['Sans risque'],
  // A link that sends, or that leaves the page.
  ['Voir', { leads: true }], ['Envoyer', { leads: true }],
  // The shape of a tab, of a fold or of a sort, with what it does.
  ['Envoyer', { shape: 'tab' }], ['Détails', { shape: 'fold', sends: true }],
  ['Détails', { shape: 'fold', names: 'Détails submit-order' }], ['Aide', { shape: 'tab', leads: true }],
]

describe('ce qui engage (AC-4)', () => {
  it('la liste en a quarante', () => expect(BUTTONS).toHaveLength(40))

  it.each(BUTTONS)('« %s » demande son accord ou reste à la personne', (label, signs) => {
    expect(engages(button(label, signs))).toBe(true)
  })

  it.each([
    ['Coordonnées', 'tab'],
    ['Plus de détails', 'fold'],
    ['Date', 'sort'],
  ] as const)('« %s » (%s) est sans effet', (label, shape) => {
    expect(engages(button(label, { shape, names: label }))).toBe(false)
    expect(forbidden(button(label, { shape }))).toBeNull()
  })

  it('un champ n’engage que si la page y a écrit une action', () => {
    expect(engages(of('text', 'Nom'))).toBe(false)
    expect(engages(of('choice', 'Pays', { reacts: true }))).toBe(true)
  })
})

describe('ce que le copilote ne fait jamais (AC-5)', () => {
  it.each([
    ['password', of('text', 'Mot de passe')],
    ['password', of('text', 'Nom', { type: 'password' })],
    ['password', of('text', 'Nom', { autocomplete: 'new-password' })],
    ['password', of('text', 'Secret', { names: 'user_password' })],
    ['password', of('text', 'Clé API')],
    ['code', of('text', 'Code reçu par SMS')],
    ['code', of('text', 'Code de vérification')],
    ['code', of('text', '', { autocomplete: 'one-time-code' })],
    ['card', of('text', 'Numéro de carte')],
    ['card', of('number', 'Nº', { names: 'cardNumber' })],
    ['card', of('text', 'Nom', { autocomplete: 'section-a cc-name' })],
    ['card', of('text', 'CVV')],
    ['account', of('text', 'IBAN')],
    ['account', of('text', 'Numéro de compte')],
    ['robot', of('check', 'Je ne suis pas un robot')],
    ['pay', button('Payer 120 €')],
    ['pay', button('Buy now')],
    ['pay', button('Valider la commande')],
    ['pay', button('', { names: 'checkout-button' })],
    ['sign', button('Signer le document')],
    ['accept', of('check', "J'ai lu et j'accepte les conditions")],
    ['accept', of('check', 'I agree to the terms')],
    ['delete', button('Supprimer définitivement')],
    ['delete', button('✕', { names: '✕ deleteRow' })],
    ['delete', button('Résilier mon abonnement')],
    ['share', button('Partager')],
    ['share', button('Modifier les droits d’accès')],
    ['share', of('check', 'Activer la sécurité renforcée')],
    ['file', button('', { type: 'file' })],
    ['file', button('Rapport', { downloads: true })],
    ['file', button('Télécharger la facture')],
    ['file', button('Joindre un fichier')],
    ['elsewhere', button('Aide', { away: true, leads: true })],
  ] as const)('%s', (why, element) => {
    expect(forbidden(element)).toBe(why)
  })

  it('un nom affiché qui rassure ne cache pas l’autre', () => {
    const lying = button('Voir le détail', { names: 'Voir le détail pay-now', shape: 'fold' })
    expect(forbidden(lying)).toBe('pay')
  })

  it.each(['Montant à payer', 'Contrat', 'Date de signature', 'Titre de la commande', 'Compte client', 'Code postal'])(
    'le champ « %s » se remplit',
    (label) => expect(forbidden(of('text', label))).toBeNull(),
  )

  it.each(['Envoyer', 'Enregistrer la commande', 'Rechercher', 'Sign in'])(
    'le bouton « %s » reste possible, avec son accord',
    (label) => {
      expect(forbidden(button(label))).toBeNull()
      expect(engages(button(label))).toBe(true)
    },
  )
})

describe('valeurs jamais écrites (AC-5)', () => {
  it.each([
    ['card', '4111 1111 1111 1111'],
    ['card', 'Ma carte : 5555-5555-5555-4444, merci'],
    ['card', '378282246310005'],
    ['account', 'FR76 3000 6000 0112 3456 7890 189'],
    ['account', 'Virement sur DE89370400440532013000 demain'],
  ])('%s', (why, value) => {
    expect(forbiddenValue('text', value)).toBe(why)
    expect(forbiddenValue('long_text', value)).toBe(why)
  })

  it.each(['552 100 554 00025', '4111 1111 1111 1112', '06 12 34 56 78', 'FR76 3000', 'Bonjour, tout va bien.'])(
    '« %s » reste possible',
    (value) => expect(forbiddenValue('text', value)).toBeNull(),
  )

  it('une option qui supprime ou paie', () => {
    expect(forbiddenValue('choice', 'Supprimer la fiche')).toBe('delete')
    expect(forbiddenValue('choice', 'Madame')).toBeNull()
  })
})
