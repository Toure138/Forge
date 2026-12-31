import type { Attachment } from '../../lib/api'
import { ERROR_REASON_LABELS } from '../../lib/knowledgeBases'

/** The state of an attached file, in the words of the person (spec 017, FR-12). */
export function attachmentState({ status, error_reason }: Attachment): string {
  switch (status) {
    case 'pending':
      return 'En attente'
    case 'processing':
      return 'En cours'
    case 'indexed':
      return 'Prêt'
    case 'error':
      return error_reason === null ? 'Erreur' : `Erreur : ${ERROR_REASON_LABELS[error_reason]}`
  }
}

/** Spec 047 (FR-4): what the answer did not see. `calculated`: a calculation of Forge is with it,
 * which reads every line (spec 048). */
export function partlyReadMessage(read: number, total: number, calculated: boolean): string {
  const extracts = `${read} ${read > 1 ? 'extraits' : 'extrait'} sur ${total}`
  return calculated
    ? `Le calcul porte sur toutes les lignes. Le reste de la réponse vient de ${extracts}.`
    : `Fichier lu en partie : ${extracts}.`
}

/** FR-13: told before the answer, whatever the question. */
export function filesNotReadyMessage(count: number): string {
  return count === 1
    ? "1 fichier joint n'est pas encore prêt : il n'a pas été lu pour cette question."
    : `${count} fichiers joints ne sont pas encore prêts : ils n'ont pas été lus pour cette question.`
}
