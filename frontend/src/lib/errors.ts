/**
 * French messages for API error codes (FR-47). The UI never shows the server's own `message`
 * (English, generic, for developers): only `messageFor(code)`. A refusal never says anything about
 * other organizations: the server answers 404 for them, like for an id that does not exist.
 *
 * Independent of `api.ts`: `errorMessage` reads any value with a string `code`.
 */

export const GENERIC_ERROR = 'Une erreur est survenue. Réessayez dans un instant.'

const MESSAGES: Readonly<Record<string, string>> = {
  // Backend codes (plan, « Contrat API »).
  not_authenticated: 'Votre session a pris fin, reconnectez-vous.',
  csrf_failed: "La demande n'a pas pu être vérifiée. Rechargez la page et réessayez.",
  permission_denied: "Vous n'avez pas la permission d'effectuer cette action.",
  organization_required: 'Choisissez une organisation.',
  organization_not_found: "Cette organisation est introuvable, ou vous n'en êtes plus membre.",
  not_found: "Cet élément est introuvable. Il a peut-être déjà été modifié ou supprimé.",
  conversation_not_found: 'Cette conversation est introuvable. Commencez-en une nouvelle.',
  agent_not_found: 'Cet agent est introuvable.',
  already_member: "Cette personne est déjà membre de l'organisation.",
  invitation_already_pending: 'Une invitation est déjà en attente pour cette adresse.',
  last_owner: "L'organisation doit garder au moins un Propriétaire.",
  invitation_expired: 'Cette invitation a expiré.',
  // Client codes (lib/api.ts, chat).
  validation_error: 'Les informations saisies ne sont pas valides.',
  network_error: 'Le serveur est injoignable. Vérifiez votre connexion et réessayez.',
  agent_error: "L'agent a rencontré une erreur. Réessayez.",
  // Models (spec 003, FR-33): refusals before the run, provider failure, Models screen.
  model_not_allowed: "Ce modèle n'est pas autorisé dans votre organisation.",
  conversation_model_fixed:
    "Le modèle d'une conversation ne peut pas être changé. Démarrez une nouvelle conversation pour utiliser un autre modèle.",
  conversation_model_unavailable:
    "Le modèle de cette conversation n'est plus utilisable. Démarrez une nouvelle conversation.",
  default_model_unavailable:
    'Le modèle par défaut de votre organisation est indisponible. Choisissez un autre modèle ou contactez un administrateur.',
  no_usable_model:
    "Aucun modèle n'est utilisable pour cet agent dans votre organisation. Contactez un administrateur.",
  model_unavailable:
    'Le modèle est momentanément indisponible. Réessayez plus tard ou démarrez une conversation avec un autre modèle.',
  model_not_available:
    "Ce modèle n'est pas disponible : son fournisseur n'est pas configuré ou il a été retiré.",
}

export interface MessageContext {
  /** Display name of the conversation's model (from the catalog): named by `model_unavailable`. */
  model?: string
}

/** French message for an error code; a generic message for any unknown code. */
export function messageFor(code: string, context: MessageContext = {}): string {
  if (code === 'model_unavailable' && context.model !== undefined) {
    return `Le modèle ${context.model} est momentanément indisponible. Réessayez plus tard ou démarrez une conversation avec un autre modèle.`
  }
  return Object.hasOwn(MESSAGES, code) ? MESSAGES[code] : GENERIC_ERROR
}

/** French message for a caught value: its string `code` if any, never its text. */
export function errorMessage(error: unknown, context: MessageContext = {}): string {
  if (typeof error === 'object' && error !== null && 'code' in error) {
    const { code } = error
    if (typeof code === 'string') return messageFor(code, context)
  }
  return GENERIC_ERROR
}
