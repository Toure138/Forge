/** The words of each application (spec 051, FR-2): exhaustive over the keys of the server. */
import type { Application, ApplicationKey, PlannedFamily, PlannedReason } from '../../lib/api'
import type { IconName } from '../layout/Icon'
import { matches } from '../agents/search'

interface Words {
  name: string
  publisher: string
  icon: IconName
  /** What it is for, in one sentence. */
  use: string
  /** What is asked of the person, or what leaves Forge. */
  rights: string
  /** Other words somebody may look for. */
  goals: readonly string[]
}

const WORDS: Readonly<Record<ApplicationKey, Words>> = {
  files: {
    name: 'Fichiers de votre appareil',
    publisher: 'Forge',
    icon: 'attach',
    use: 'Interroger un fichier et calculer sur toutes ses lignes.',
    rights: 'Seul le fichier que vous joignez est lu. Il est effacé à la date indiquée.',
    goals: ['excel', 'csv', 'pdf', 'word', 'facture', 'reçu', 'ventes', 'total', 'tableau', 'photo'],
  },
  result_files: {
    name: 'Word, PowerPoint et Excel',
    publisher: 'Forge',
    icon: 'document',
    use: 'Télécharger un résultat en fichier.',
    rights: 'Le fichier est fait dans Forge. Rien ne part ailleurs.',
    goals: ['rapport', 'présentation', 'diapositives', 'docx', 'pptx', 'xlsx', 'devis', 'exporter'],
  },
  public_data: {
    name: 'Données publiques',
    publisher: 'data.gouv.fr',
    icon: 'data',
    use: 'Trouver un fichier officiel français et poser une question dessus.',
    rights: 'Aucun compte. Seuls les mots que vous cherchez sont envoyés.',
    goals: ['open data', 'statistiques', 'population', 'communes', 'insee', 'état', 'officiel', 'france'],
  },
  web: {
    name: 'Recherche sur le web',
    publisher: 'Brave Search',
    icon: 'web',
    use: 'Chercher sur le web et citer les pages lues.',
    rights: "Aucun compte. Rien ne part d'un document sans votre accord.",
    goals: ['internet', 'actualité', 'prix', 'concurrent', 'site'],
  },
  google_drive: {
    name: 'Google Drive',
    publisher: 'Google',
    icon: 'drive',
    use: 'Prendre un Doc, un Sheet ou un fichier de votre Drive, et poser une question.',
    rights: 'Lecture seule, avec vos propres droits, vérifiés à chaque question.',
    goals: ['documents', 'dossier', 'facture', 'contrat', 'stockage', 'google docs'],
  },
  google_docs: {
    name: 'Google Docs et Sheets',
    publisher: 'Google',
    icon: 'document',
    use: 'Envoyer un résultat dans votre Drive.',
    rights: 'Créer des fichiers dans votre Drive. Vos autres fichiers ne sont pas lus.',
    goals: ['rapport', 'tableau', 'exporter', 'envoyer', 'document'],
  },
  gmail: {
    name: 'Gmail',
    publisher: 'Google',
    icon: 'mail',
    use: 'Retrouver une information dans vos courriels.',
    rights: 'Lecture seule, courriel par courriel, après votre accord.',
    goals: ['email', 'mail', 'courriel', 'message', 'facture', 'client', 'boîte de réception'],
  },
  google_calendar: {
    name: 'Google Agenda',
    publisher: 'Google',
    icon: 'calendar',
    use: 'Répondre à partir de vos rendez-vous.',
    rights: 'Lecture seule de votre agenda principal, après votre accord.',
    goals: ['calendrier', 'réunion', 'rendez-vous', 'planning', 'événement'],
  },
  gmail_send: {
    name: 'Envoi depuis Gmail',
    publisher: 'Google',
    icon: 'send',
    use: 'Préparer des courriels, que vous relisez avant le départ.',
    rights: "Envoyer en votre nom, après votre confirmation. Vos courriels ne sont pas lus.",
    goals: ['email', 'mail', 'courriel', 'relance', 'client', 'écrire'],
  },
  browser: {
    name: 'Copilote du navigateur',
    publisher: 'Forge',
    icon: 'browser',
    use: 'Poser une question sur la page ouverte dans Chrome.',
    rights: 'La page est lue quand vous le demandez, jamais autrement.',
    goals: ['chrome', 'extension', 'page', 'formulaire', 'site'],
  },
  postgresql: {
    name: 'PostgreSQL',
    publisher: "Base de l'organisation",
    icon: 'data',
    use: 'Interroger les données de votre entreprise, à jour.',
    rights: 'Lecture seule, sur les tables ouvertes par un administrateur. La base reçoit votre adresse.',
    goals: ['base de données', 'sql', 'ventes', 'commandes', 'clients', 'stock', 'total', 'entreprise'],
  },
  supabase: {
    name: 'Supabase',
    publisher: "Base de l'organisation",
    icon: 'data',
    use: 'Interroger les données de votre projet Supabase, à jour.',
    rights: 'Lecture seule, sur les tables ouvertes par un administrateur. La base reçoit votre adresse.',
    goals: ['base de données', 'sql', 'postgres', 'ventes', 'commandes', 'clients', 'stock', 'total'],
  },
  tool_server: {
    name: 'Serveur MCP',
    publisher: '',
    icon: 'servers',
    use: "Utiliser les outils ouverts par votre organisation.",
    rights: 'Vos messages peuvent lui être envoyés. Une action demande toujours votre accord.',
    goals: ['mcp', 'outil', 'api', 'connecteur'],
  },
}

/** Its words; the names of a server or of a base, and a host, are untrusted: React text only. */
export function wordsOf({ key, server_name, server_host, source_name }: Application): Words {
  const words = WORDS[key]
  if (source_name !== null) {
    return { ...words, name: source_name, publisher: words.name, goals: [...words.goals, words.publisher] }
  }
  return key === 'tool_server'
    ? { ...words, name: server_name ?? words.name, publisher: server_host ?? '' }
    : words
}

/** Words too common to tell two applications apart. */
const EMPTY = new Set(
  'a au aux avec chercher dans de des du en et il je la le les ma mes mon ou par pour quelqu retrouver sa ses sur trouver un une utiliser veux voir'.split(' '),
)

/** Those that count. « factures » and « facture » are the same goal. */
const wordsIn = (query: string): string[] =>
  query
    .toLowerCase()
    .split(/[\s,.;:!?'’]+/)
    .filter((word) => word !== '' && !EMPTY.has(word))
    .map((word) => (word.length > 4 ? word.replace(/[sx]$/, '') : word))

/** FR-3: by its name or by a goal, « retrouver une facture »; each word that counts is in it. */
export function isAbout(query: string, application: Application): boolean {
  const { name, publisher, use, goals } = wordsOf(application)
  return wordsIn(query).every((word) => matches(word, name, publisher, use, ...goals))
}

export const isNamed = (query: string, name: string): boolean =>
  wordsIn(query).every((word) => matches(word, name))

export const FAMILY_LABELS: Readonly<Record<PlannedFamily, string>> = {
  databases: 'Bases de données',
  public_data: 'Données publiques',
  files: 'Fichiers',
  communication: 'Communication',
  work: 'Travail',
  business: 'Entreprise et automatisation',
}

export const REASON_LABELS: Readonly<Record<PlannedReason, string>> = {
  next: 'Prévue ensuite',
  account: 'Demande un compte ou une licence',
  person: 'Demande une connexion personnelle, pas encore possible',
  to_study: 'À étudier',
}
