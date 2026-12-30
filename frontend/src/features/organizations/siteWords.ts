/** What a list of sites means, and what its buttons do. */
export interface SiteWords {
  /** The name of the field. */
  label: string
  add: string
  added: string
  remove: string
  removed: string
  /** The name of the list. */
  list: string
}

export const FORBIDDEN_SITES: SiteWords = {
  label: 'Interdire un site',
  add: 'Interdire',
  added: 'Site interdit.',
  remove: 'Autoriser',
  removed: 'Site autorisé.',
  list: 'Sites interdits',
}

/** Where the copilot may act (spec 043). */
export const ACTION_SITES: SiteWords = {
  label: 'Site où agir',
  add: 'Ajouter',
  added: 'Site ajouté.',
  remove: 'Retirer',
  removed: 'Site retiré.',
  list: 'Sites où agir',
}

export const ALLOWED_SITES: SiteWords = {
  label: 'Autoriser un site',
  add: 'Autoriser',
  added: 'Site autorisé.',
  remove: 'Retirer',
  removed: 'Site retiré.',
  list: 'Seuls sites permis',
}
