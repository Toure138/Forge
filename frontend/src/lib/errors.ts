/**
 * French messages for API error codes (FR-47). The UI never shows the server's own `message`
 * (English, generic, for developers): only `messageFor(code)`. A refusal never says anything about
 * other organizations: the server answers 404 for them, like for an id that does not exist.
 *
 * Spec 004 (AC-85, FR-72): a message for each new code, each processing error reason, each
 * outcome of a RAG answer without an answer, each closed citation and the partial access.
 *
 * Independent of `api.ts` at run time (types only): `errorMessage` reads any value with a string
 * `code`, and the name of `existingDocument` for `duplicate_content`.
 */
import type { CitationStatus, DocumentErrorReason, PartialAccess, RagOutcome } from './api'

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
  // Models screen (422 of spec 003): the rules sent break an invariant the server re-checks.
  invalid_model_rules:
    'Ces règles ne sont pas valides : autorisez au moins un modèle, choisissez le modèle par défaut parmi eux, et ne permettez pour les bases confidentielles que des modèles autorisés.',
  // Knowledge bases and their members (spec 004). A base the user may not see is « introuvable »,
  // exactly like one that does not exist (FR-4).
  knowledge_base_not_found:
    "Cette base de connaissances est introuvable. Elle a peut-être été supprimée, ou vous n'en êtes pas membre.",
  not_a_knowledge_base_member:
    "Vous n'êtes pas membre de cette base : son contenu ne vous est pas accessible. Vous pouvez vous y ajouter depuis la gestion des bases.",
  member_not_found: "Cette personne n'est pas membre de la base.",
  member_not_eligible:
    "Cette personne ne peut pas être ajoutée : seuls les Propriétaires, Admins et Membres de votre organisation peuvent rejoindre une base.",
  already_a_member: 'Cette personne est déjà membre de la base.',
  last_knowledge_base_owner: 'La base doit garder au moins un Propriétaire de base.',
  // Documents (spec 004): upload refusals.
  document_not_found: 'Ce document est introuvable. Il a peut-être été supprimé.',
  unsupported_format:
    'Format non pris en charge. Formats acceptés : PDF, DOCX, PPTX, XLSX, images PNG, JPEG ou TIFF, texte brut, Markdown, CSV et HTML.',
  file_type_mismatch:
    'Le contenu de ce fichier ne correspond pas à son extension. Le fichier a été refusé.',
  invalid_text_file:
    "Ce fichier n'est pas un texte lisible : il contient des données binaires ou un encodage non reconnu.",
  invalid_file_name:
    'Le nom de ce fichier ne peut pas être accepté : il est vide, trop long ou contient des caractères interdits.',
  file_too_large: 'Ce fichier est trop volumineux : il dépasse la taille maximale permise.',
  length_required: "Le fichier n'a pas été reçu en entier. Réessayez de le déposer.",
  too_many_files: 'Ce dépôt contient trop de fichiers. Déposez-les en plusieurs fois.',
  storage_full: "L'espace de stockage de votre organisation est plein.",
  duplicate_name:
    "Un document porte déjà ce nom dans cette base. Renommez le fichier ou supprimez l'ancien document.",
  duplicate_content: 'Ce contenu existe déjà dans cette base, sous un autre nom.',
  // Search and RAG conversations (spec 004).
  knowledge_bases_required:
    'Choisissez au moins une base de connaissances, sans dépasser le nombre permis par conversation.',
  knowledge_bases_not_supported: "Cet agent n'utilise pas de bases de connaissances.",
  conversation_knowledge_bases_fixed:
    "Les bases d'une conversation ne peuvent pas être changées. Démarrez une nouvelle conversation pour utiliser d'autres bases.",
  no_readable_knowledge_base:
    "Vous n'avez plus accès à aucune des bases de cette conversation. Démarrez une nouvelle conversation.",
  citation_not_found: 'Cette citation est introuvable.',
  embedding_model_unavailable:
    'La recherche dans les documents est momentanément indisponible. Réessayez dans quelques minutes.',
  // Confidential bases (spec 004, FR-53, FR-54).
  model_not_confidential:
    "Ce modèle n'est pas permis pour les bases confidentielles dans votre organisation. Choisissez un autre modèle.",
  conversation_model_not_confidential:
    "Le modèle de cette conversation n'est pas permis pour une base confidentielle. Démarrez une nouvelle conversation.",
  no_confidential_model:
    "Aucun modèle n'est permis pour les bases confidentielles dans votre organisation. Contactez un administrateur.",
}

/** FR-28: why a document could not be indexed (shown with its `error` status). */
export const PROCESSING_ERROR_MESSAGES: Readonly<Record<DocumentErrorReason, string>> = {
  password_protected:
    'Fichier protégé par mot de passe : retirez la protection, puis déposez-le à nouveau.',
  unreadable: 'Fichier illisible ou corrompu : il ne peut pas être lu.',
  no_text: "Aucun texte exploitable : le fichier ne contient pas de texte qu'on puisse lire.",
  too_long: 'Document trop long : il dépasse le nombre de pages permis. Découpez-le en plusieurs fichiers.',
  dangerous_content:
    'Contenu dangereux : le fichier a été refusé pour raison de sécurité, et son original supprimé.',
  timeout: 'Délai dépassé : la lecture du document a pris trop de temps.',
  internal_error:
    'Erreur interne pendant le traitement. Supprimez le document, puis déposez-le à nouveau.',
}

/** A RAG answer without an answer (FR-43, FR-45, FR-48): shown in its place. */
export const OUTCOME_MESSAGES: Readonly<Record<Exclude<RagOutcome, 'answered'>, string>> = {
  not_found: 'Je ne trouve pas cette information dans les documents.',
  no_source: "Je n'ai pas trouvé de source vérifiable pour répondre à cette question.",
  no_documents: 'Aucun document indexé dans ces bases.',
}

/** FR-49: a citation that can no longer be opened, shown without any text of its passage. */
export const CITATION_STATUS_MESSAGES: Readonly<
  Record<Exclude<CitationStatus, 'available'>, string>
> = {
  document_deleted: "Document supprimé : ce passage n'est plus disponible.",
  access_removed: "Accès retiré : vous n'avez plus accès à la base de ce document.",
}

/** FR-47: « vous n'avez plus accès à N des M bases de cette conversation ». */
export function partialAccessMessage({ readable, total }: PartialAccess): string {
  return `Vous n'avez plus accès à ${total - readable} des ${total} bases de cette conversation. La réponse ne porte que sur celles que vous pouvez encore lire.`
}

export interface MessageContext {
  /** Display name of the conversation's model (from the catalog): named by `model_unavailable`. */
  model?: string
  /** Name of the document already in the base (untrusted, plain text): `duplicate_content`. */
  existingDocument?: string
}

/** French message for an error code; a generic message for any unknown code. */
export function messageFor(code: string, context: MessageContext = {}): string {
  if (code === 'model_unavailable' && context.model !== undefined) {
    return `Le modèle ${context.model} est momentanément indisponible. Réessayez plus tard ou démarrez une conversation avec un autre modèle.`
  }
  if (code === 'duplicate_content' && context.existingDocument !== undefined) {
    return `Ce contenu existe déjà dans cette base sous le nom « ${context.existingDocument} ».`
  }
  return Object.hasOwn(MESSAGES, code) ? MESSAGES[code] : GENERIC_ERROR
}

/** The name of `existingDocument` on a caught value (`ApiError` of `duplicate_content`). */
function existingDocumentName(error: object): string | undefined {
  if (!('existingDocument' in error)) return undefined
  const { existingDocument } = error
  if (typeof existingDocument !== 'object' || existingDocument === null) return undefined
  if (!('name' in existingDocument)) return undefined
  return typeof existingDocument.name === 'string' ? existingDocument.name : undefined
}

/**
 * French message for a caught value: its string `code` if any, never its text. The name of the
 * existing document is taken from the error itself for `duplicate_content`.
 */
export function errorMessage(error: unknown, context: MessageContext = {}): string {
  if (typeof error === 'object' && error !== null && 'code' in error) {
    const { code } = error
    if (typeof code === 'string') {
      const existingDocument = context.existingDocument ?? existingDocumentName(error)
      return messageFor(code, { ...context, existingDocument })
    }
  }
  return GENERIC_ERROR
}
