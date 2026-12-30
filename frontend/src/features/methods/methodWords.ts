import type { ConfiguredAgentScope } from '../../lib/api'

/** For the owner of a method (spec 020, FR-1; spec 039, FR-12). */
export const METHOD_SCOPE_SENTENCES: Readonly<Record<ConfiguredAgentScope, string>> = {
  private: 'Cette méthode est privée.',
  people: 'Cette méthode est partagée avec des personnes désignées.',
  organization: "Cette méthode est partagée avec toute l'organisation, sauf les Invités.",
}

/** Before an access is taken away: always the same words, for nothing tells who launched it. */
export const MISSIONS_MAY_STOP = "Des missions lancées avec cette méthode peuvent s'arrêter."

/** FR-10: all of them are needed, and none that is missing is named. */
export function missingBasesMessage(readable: number, total: number): string {
  if (total === 1) return "Vous n'avez pas accès à la base de cette méthode."
  return `Vous n'avez pas accès à ${total - readable} des ${total} bases de cette méthode. Elles sont toutes nécessaires.`
}
