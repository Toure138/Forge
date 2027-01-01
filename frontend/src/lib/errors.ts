/**
 * French messages for API error codes (FR-47). The UI never shows the server's own `message`
 * (English, generic, for developers): only `messageFor(code)`. A refusal never says anything about
 * other organizations: the server answers 404 for them, like for an id that does not exist.
 *
 * Spec 004 (AC-85, FR-72): a message for each new code, each processing error reason, each
 * outcome of a RAG answer without an answer, each closed citation and the partial access.
 *
 * Spec 006 (AC-65, FR-63): the same for Google Drive: each new code, each reason of a suspended
 * mount or of an ignored file, each result of `?drive=` and each notice of FR-43.
 *
 * Spec 009: the same for the configured agents. Spec 012: the same for the Analyst, its fixed
 * notice about Drive and the names of its limits. Spec 013: the same for the spending limits; which
 * one is reached, when it starts again and what to do come from `spending`. Spec 018: the same for
 * the workflows; the rule that a list of steps breaks comes from `workflow`. Spec 021: the same for
 * a request for a proposal. Spec 022: the same for a sending to Google; none names a base nor a
 * document (FR-12). Spec 033: the same for the Missions, and why no plan could be proposed. Spec
 * 039: the same for the methods; what is wrong with one comes from `method`.
 *
 * Independent of `api.ts` at run time (types only): `errorMessage` reads any value with a string
 * `code`, the name of `existingDocument` for `duplicate_content`, `reason` and
 * `retryAfterSeconds` for the Drive refusals.
 */
import type {
  AnalysisLimit,
  CitationStatus,
  DocumentErrorReason,
  DriveCallbackResult,
  DriveNotice,
  DriveSkipReason,
  DriveSuspensionReason,
  MethodRefusal,
  MethodRule,
  MissionProblem,
  PartialAccess,
  RagOutcome,
  SpendingLimit,
  SpendingRefusal,
  WorkflowRefusal,
  WorkflowRule,
} from './api'
import type { Owned } from './agents'
import { formatDate, formatRenewal } from './format'
import { formatRemaining, formatSpending } from './models'

export const GENERIC_ERROR = 'Une erreur est survenue. Réessayez dans un instant.'

/** Spec 021, plan « Frontend »: two answers rejected, or a model that is down. */
const PROPOSAL_FAILED =
  "La proposition n'a pas pu être préparée. Réessayez, ou partez d'un exemple. Ce que le modèle a utilisé est compté sur votre budget."

const MESSAGES: Readonly<Record<string, string>> = {
  // Backend codes (plan, « Contrat API »).
  not_authenticated: 'Votre session a pris fin, reconnectez-vous.',
  csrf_failed: "La demande n'a pas pu être vérifiée. Rechargez la page et réessayez.",
  permission_denied: "Vous n'avez pas la permission d'effectuer cette action.",
  organization_required: 'Choisissez une organisation.',
  organization_not_found: "Cette organisation est introuvable, ou vous n'en êtes plus membre.",
  // Spec 030; with the date when the server gives it (`deletedOn`).
  organization_suspended: 'Cette organisation est en cours de suppression.',
  organization_name_mismatch: "Le nom saisi n'est pas celui de l'organisation.",
  deletion_not_scheduled: "La suppression de cette organisation n'est plus prévue.",
  not_found: "Cet élément est introuvable. Il a peut-être déjà été modifié ou supprimé.",
  conversation_deleted: 'Cette conversation a été supprimée.',
  attachment_level_required: 'Choisissez le niveau de confidentialit\u00e9 du fichier.',
  too_many_attachments: 'Le nombre maximal de fichiers joints est atteint.',
  attachment_quota_full: 'Votre espace de stockage de fichiers joints est plein.',
  conversation_closed: 'Cette conversation ne peut plus recevoir de fichiers.',
  attachment_not_found: 'Ce fichier joint est introuvable.',
  attachment_not_read: "Ce fichier n'a pas pu être lu.",
  photo_expected: 'Choisissez une photo au format JPEG ou PNG.',
  photo_without_table: "Aucun tableau n'a pu être lu sur cette photo.",
  attachment_confidential: 'Un fichier confidentiel ne peut aller que dans une base confidentielle.',
  preview_not_found: "Cette image n'est pas disponible.",
  conversation_not_found: 'Cette conversation est introuvable. Commencez-en une nouvelle.',
  // Also an agent deleted, no longer shared, or of another organization: never which (spec 009).
  agent_not_found: "Cet assistant n'est plus disponible.",
  already_member: "Cette personne est déjà membre de l'organisation.",
  invitation_already_pending: 'Une invitation est déjà en attente pour cette adresse.',
  last_owner: "L'organisation doit garder au moins un Propriétaire.",
  invitation_expired: 'Cette invitation a expiré.',
  // Client codes (lib/api.ts, chat).
  validation_error: 'Les informations saisies ne sont pas valides.',
  network_error: 'Le serveur est injoignable. Vérifiez votre connexion et réessayez.',
  agent_error: "L'assistant a rencontré une erreur. Réessayez.",
  // Models (spec 003, FR-33): refusals before the run, provider failure, Models screen.
  model_not_allowed: "Ce modèle n'est pas autorisé dans votre organisation.",
  conversation_model_fixed:
    "Le modèle d'une conversation ne peut pas être changé. Démarrez une nouvelle conversation pour utiliser un autre modèle.",
  conversation_model_unavailable:
    "Le modèle de cette conversation n'est plus utilisable. Démarrez une nouvelle conversation.",
  default_model_unavailable:
    'Le modèle par défaut de votre organisation est indisponible. Choisissez un autre modèle ou contactez un administrateur.',
  no_usable_model:
    "Aucun modèle n'est utilisable pour cet assistant dans votre organisation. Contactez un administrateur.",
  model_unavailable:
    'Le modèle est momentanément indisponible. Réessayez, ou choisissez un autre modèle.',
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
    'Cette personne ne peut pas recevoir ce rôle : elle doit faire partie de votre organisation, et un Invité ne peut être que Lecteur.',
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
  knowledge_bases_not_supported: "Cet assistant n'utilise pas de bases de connaissances.",
  conversation_knowledge_bases_fixed:
    "Les bases d'une conversation ne peuvent pas être changées. Démarrez une nouvelle conversation pour utiliser d'autres bases.",
  no_readable_knowledge_base:
    "Vous n'avez plus accès à aucune des bases de cette conversation. Démarrez une nouvelle conversation.",
  citation_not_found: 'Cette source est introuvable.',
  embedding_model_unavailable:
    'La recherche dans les documents est momentanément indisponible. Réessayez dans quelques minutes.',
  // Confidential bases (spec 004, FR-53, FR-54).
  model_not_confidential:
    "Ce modèle n'est pas permis pour les bases confidentielles dans votre organisation. Choisissez un autre modèle.",
  conversation_model_not_confidential:
    "Le modèle de cette conversation n'est pas permis pour une base confidentielle. Démarrez une nouvelle conversation.",
  no_confidential_model:
    "Aucun modèle n'est permis pour les bases confidentielles dans votre organisation. Contactez un administrateur.",
  // Configured agents (spec 009). An unknown person and one of another organization are not told
  // apart (FR-7); the bases are neither named nor counted (FR-11).
  agent_default_model_unavailable:
    "Le modèle par défaut de cet assistant n'est pas utilisable. Choisissez un autre modèle ou contactez le propriétaire de l'assistant.",
  agent_needs_file: 'Joignez un fichier : cet assistant travaille dessus.',
  guide_failed: "La suite n'a pas pu être préparée. Réessayez.",
  guide_changed: 'Cet assistant a été modifié ailleurs. Voici où il en est.',
  guide_not_found: "Cet assistant n'est plus en préparation. Recommencez.",
  guide_exists: 'Un autre assistant est en préparation. Rechargez la page pour le reprendre.',
  no_readable_agent_knowledge_base:
    "Vous n'avez accès à aucune base de cet assistant. Contactez son propriétaire ou un administrateur.",
  too_many_agent_knowledge_bases:
    "Cet assistant utilise trop de bases pour démarrer une conversation. Demandez à son propriétaire d'en débrancher.",
  person_not_eligible:
    "Cette personne ne peut pas être choisie pour cet assistant. Vérifiez qu'elle fait partie de votre organisation et que son rôle le permet.",
  agent_already_shared: 'Cette personne a déjà accès à cet assistant.',
  share_not_found: "Cet assistant n'est déjà plus partagé avec cette personne.",
  // Drafts and versions (spec 015).
  draft_changed: 'Ce brouillon a été modifié ailleurs. Rechargez-le avant de continuer.',
  draft_not_found: "Ce brouillon n'existe plus.",
  nothing_to_publish: 'Aucun changement à publier.',
  version_not_found: "Cette version n'existe plus.",
  version_published: 'La version publiée ne peut pas être supprimée.',
  no_knowledge_base_left: 'Vous ne pouvez plus lire aucune de ses bases.',
  // The Analyst (spec 012). A document no longer readable and one that failed are not told apart.
  agent_requires_approval:
    "L'Analyste propose d'abord un plan, que vous approuvez avant la lecture des documents.",
  plan_not_pending:
    "Ce plan n'attend plus votre accord : il a expiré, ou il a déjà été approuvé, refusé ou remplacé. Envoyez votre demande à nouveau.",
  analysis_already_running:
    "Vous avez déjà une analyse en cours dans cette organisation. Attendez sa fin ou arrêtez-la, puis approuvez ce plan.",
  documents_not_in_plan: 'Gardez au moins un document du plan proposé, sans en ajouter.',
  analysis_access_lost:
    "L'analyse s'est arrêtée : vous n'avez plus accès aux documents du plan. Aucun résultat n'a été rédigé.",
  analysis_model_not_allowed:
    "L'analyse s'est arrêtée : le modèle choisi n'est plus permis pour ces documents. Aucun autre modèle n'a été utilisé.",
  analysis_stopped: "L'analyse a été arrêtée. Aucun résultat n'a été rédigé.",
  // The Missions (spec 033): see `MISSION_PROBLEM_MESSAGES` for a plan that could not be proposed.
  mission_not_planned:
    "Forge n'a pas réussi à proposer un plan pour cette demande. Reformulez-la, ou coupez-la en plusieurs demandes.",
  mission_request_too_long:
    'Votre demande est trop longue, corrections comprises. Commencez une nouvelle conversation.',
  mission_changed:
    'Une base, le modèle ou un prix a changé depuis. Voici le plan à jour : vérifiez-le avant de l\'approuver.',
  mission_access_lost:
    "La mission s'est arrêtée : vous n'avez plus accès aux bases du plan. Aucun résultat n'a été rédigé.",
  mission_model_not_allowed:
    "La mission s'est arrêtée : le modèle choisi n'est plus permis pour ces documents. Aucun autre modèle n'a été utilisé.",
  // Spec 063.
  regular_task_not_found: "Cette tâche régulière n'existe plus.",
  mission_not_regular: 'Cette mission ne peut pas se refaire toute seule.',
  already_regular: 'Cette mission se refait déjà régulièrement.',
  too_many_regular_tasks:
    'Vous avez déjà 10 tâches régulières. Arrêtez-en une pour en ajouter une autre.',
  mission_not_running:
    "La mission ne travaille plus. Rouvrez la conversation pour voir ce qu'elle a donné.",
  mission_stopped: "La mission a été arrêtée. Aucun résultat n'a été rédigé.",
  // Spec 035: Forge never calculates on a part of a table in silence.
  mission_table_too_large:
    'Ces tableaux sont trop grands ou trop nombreux : 5 tableaux au plus, de 50 000 lignes et 100 colonnes.',
  mission_no_table: "Aucun tableau Excel ou CSV lisible n'a été trouvé pour ce calcul.",
  mission_not_calculable:
    "Le calcul n'a pas pu être fait. Précisez les colonnes et l'opération voulues.",
  // Spec 037.
  mission_no_web:
    "Rien n'a pu être lu sur le web, et le reste ne suffit pas pour répondre.",
  mission_no_service:
    "La mission s'est arrêtée : vos courriels, votre agenda ou l'outil externe n'ont pas pu être utilisés, et le reste ne suffit pas.",
  sending_not_pending: "La mission n'attend plus cette réponse.",
  // Methods (spec 039). A lost right is never explained, as for a workflow.
  invalid_method: 'Cette méthode ne peut pas être enregistrée. Relisez ses textes.',
  mission_not_reusable: 'Seule une mission complète peut devenir une méthode.',
  method_unavailable: "La méthode de cette mission n'est plus disponible.",
  method_bases_missing:
    "Vous n'avez pas accès à toutes les bases de cette méthode. Elles sont toutes nécessaires.",
  method_capability_unavailable: "Cette méthode demande une action qui n'est pas disponible ici.",
  invalid_method_answer: 'Une réponse manque ou ne convient pas. Vérifiez vos réponses.',
  method_answer_too_long: 'Vos réponses sont trop longues. Raccourcissez la plus longue.',
  method_confirmation_required: 'Relisez tous les textes de la méthode avant de la partager.',
  calculation_unavailable:
    "Ce calcul ne peut pas être refait : un document a changé ou n'est plus accessible.",
  // Spending limits (spec 013), without their details: see `spendingMessage`.
  spending_limit_reached:
    'Une limite de dépense du mois est atteinte. Contactez un administrateur.',
  limit_above_platform_cap: 'Aucune limite ne peut dépasser le plafond fixé par la plateforme.',
  // Workflows (spec 018). A lost right is never explained: neither which, nor for what (FR-28).
  invalid_workflow: "Cette suite d'étapes ne peut pas fonctionner. Revoyez l'ordre des étapes.",
  too_many_workflows:
    'Vous avez atteint le nombre maximal de workflows. Supprimez-en un pour en créer un autre.',
  launch_changed: 'Le workflow, ses bases ou son coût ont changé. Vérifiez avant de lancer.',
  invalid_answers:
    'Une réponse manque ou est trop longue. Vérifiez vos réponses avant de lancer.',
  answers_too_long: 'Vos réponses sont trop longues. Raccourcissez la plus longue.',
  run_in_progress:
    'Une exécution, une analyse ou une mission est déjà en cours. Attendez sa fin, ou arrêtez-la.',
  too_many_waiting_runs:
    "Trois exécutions attendent déjà votre accord. Répondez à l'une d'elles d'abord.",
  approval_closed: "Cette exécution n'attend plus votre accord. Relancez le workflow si besoin.",
  approval_expired: 'Le délai de 24 heures est passé. Relancez le workflow.',
  documents_not_in_list: 'Gardez au moins un document de la liste, sans en ajouter.',
  access_lost: "L'exécution s'est arrêtée : une partie des informations n'est plus disponible.",
  run_stopped: "L'exécution a été arrêtée. Aucun résultat n'a été rédigé.",
  tool_server_not_found: 'Cette application est introuvable.',
  tool_server_unavailable: 'Cette application est indisponible. Réessayez plus tard.',
  conversation_tool_server_fixed: "L'application ne change pas pendant une conversation.",
  tool_servers_not_supported: "Cet assistant n'utilise pas les applications.",
  tool_servers_need_stream: 'Les outils MCP nécessitent une réponse en flux.',
  confirmation_not_found: 'Cette demande de confirmation est introuvable.',
  confirmation_closed: 'Cette demande de confirmation est déjà terminée.',
  confirmation_expired: 'La demande de confirmation a expiré. Rien n’est parti.',
  confirmation_withdrawn: 'Cette demande n’est plus possible. Rien n’est parti.',
  tool_servers_unavailable: 'Les applications sont indisponibles.',
  registry_changed: 'La fiche du registre a changé. Cherchez ce serveur de nouveau.',
  registry_disabled: "Le registre MCP est coupé dans la configuration de l'installation.",
  tool_server_limit_reached: 'Le nombre maximal de connecteurs est atteint.',
  tool_server_url_invalid: 'Saisissez une adresse HTTPS valide.',
  tool_server_host_not_allowed: 'Cet hôte n’est pas autorisé.',
  discovery_unavailable: 'Hugging Face ne répond pas. Réessayez plus tard.',
  discovery_disabled: "Cette recherche est coupée dans la configuration de l'installation.",
  tool_server_unreachable: 'Forge n’a pas pu joindre ce serveur.',
  tool_server_incompatible: 'Le serveur n’utilise pas une version MCP compatible.',
  tool_server_unauthorized: 'Le serveur refuse l’autorisation. Vérifiez le secret.',
  // Spec 056: with the account of each person.
  tool_server_not_connected: 'Connectez-vous d’abord à cette application.',
  tool_server_app_needed:
    'Cet éditeur demande une application déclarée chez lui : donnez son identifiant.',
  tool_server_login_host_not_allowed:
    'Ce serveur envoie se connecter sur un hôte qui n’est pas autorisé.',
  tool_server_login_unsupported: 'Ce serveur ne permet pas à chacun de se connecter.',
  tool_server_signs_in: 'Impossible ici : chacun s’y connecte avec son compte. Ajoutez un autre serveur.',
  tool_changed: 'Cet outil a changé. Consultez sa nouvelle version.',
  tool_not_usable: 'Cet outil ne peut pas être utilisé.',
  too_many_open_tools: 'Le nombre maximal d’outils ouverts est atteint.',
  open_tools_too_long: 'Les outils ouverts sont trop longs ensemble. Fermez-en un avant d’ouvrir celui-ci.',
  // Spec 042: the browser copilot.
  copilot_links_limit: 'Vous avez déjà relié cinq navigateurs. Coupez-en un.',
  copilot_link_not_found: "Ce navigateur n'est plus relié.",
  copilot_link_invalid: "Ce navigateur n'est plus relié à Forge.",
  copilot_off: 'Le copilote est coupé dans votre organisation.',
  copilot_confidential_off: "Votre organisation n'autorise pas les pages confidentielles.",
  copilot_site_forbidden: 'Ce site est interdit au copilote.',
  // Spec 043: the copilot acts on the page.
  copilot_actions_off: "Votre organisation n'autorise pas le copilote à agir.",
  copilot_link_cannot_act: 'Reliez de nouveau ce navigateur pour agir.',
  copilot_site_not_listed: "Le copilote ne peut pas agir sur ce site.",
  copilot_actions_confidential: "Une base confidentielle ne peut pas servir à remplir une page.",
  copilot_no_proposal: "Le copilote n'a rien pu proposer. Reformulez la demande.",
  copilot_sources_changed: 'Une source n’est plus accessible. Recommencez.',
  // Spec 031: the support access.
  support_request_not_found: "Cette demande n'existe plus.",
  support_request_closed: "Cette demande n'est plus en attente.",
  support_request_open: 'Une demande avec ce code est déjà en cours.',
  too_many_support_requests: 'Vous avez fait dix demandes en une heure. Réessayez plus tard.',
  support_access_ended: 'Cet accès est terminé.',
  mail_disabled: "La lecture des courriels est coupée dans votre organisation.",
  mail_not_authorized: "Autorisez la lecture de vos courriels pour lancer ou relancer ce workflow.",
  mail_reconnect_required: "Renouvelez l'autorisation de lecture de vos courriels puis relancez le workflow.",
  mail_unreachable: 'Google ne répond pas. Relancez le workflow plus tard.',
  calendar_disabled: "La lecture de l'agenda est coupée dans votre organisation.",
  calendar_not_authorized: 'Autorisez la lecture de votre agenda pour lancer ou relancer ce workflow.',
  calendar_reconnect_required:
    "Renouvelez l'autorisation de lecture de votre agenda puis relancez le workflow.",
  calendar_unreachable: 'Google Agenda ne répond pas. Relancez le workflow plus tard.',
  // Spec 021: a request for a proposal. Rejected or down: the same words (FR-15).
  proposal_rejected: PROPOSAL_FAILED,
  proposal_cost_changed:
    'Le coût maximal a changé. Vérifiez le nouveau montant avant de renvoyer votre demande.',
  // Spec 020.
  workflow_already_shared: 'Cette personne a déjà accès à ce workflow.',
  // Spec 022: sending a result to Google Docs or Sheets.
  workflow_run_not_found: "Ce résultat n'est plus disponible. Relancez le workflow si besoin.",
  result_not_recognized:
    "Ce résultat n'a pas pu être vérifié. Relancez le workflow pour l'envoyer.",
  result_export_disabled: "L'envoi vers Google est coupé dans votre organisation.",
  result_has_no_table:
    'Ce résultat ne contient aucun tableau : envoyez-le plutôt vers Google Docs.',
  result_confidential:
    "Ce résultat vient d'une base confidentielle : il ne peut pas sortir de Forge.",
  result_access_lost:
    "Ce résultat ne peut plus être envoyé : une partie des informations n'est plus disponible pour vous.",
  export_not_authorized:
    'Autorisez d’abord Forge à créer des fichiers dans votre Google Drive, puis réessayez.',
  export_reconnect_required:
    "Votre autorisation d'envoi vers Google n'est plus valable. Renouvelez-la, puis réessayez.",
  result_export_in_progress: 'Un envoi de ce résultat est déjà en cours. Attendez sa fin.',
  // Spec 036: a result as a file.
  result_files_disabled: 'Les fichiers faits d’un résultat sont coupés dans votre organisation.',
  presentation_too_long:
    'Cette présentation a trop de diapositives : 25 au plus. Demandez un résultat plus court.',
  result_not_a_presentation:
    'Ce résultat n’est pas une présentation. Demandez une présentation à Mission.',
  result_file_failed: 'Le fichier n’a pas pu être fait. Le texte reste affiché : vous pouvez le copier.',
  result_too_large: 'Ce résultat est trop volumineux pour être envoyé vers Google.',
  export_refused:
    "Google n'a pas accepté la création du fichier. Réessayez dans quelques minutes.",
  export_unreachable:
    "Google est injoignable pour le moment : aucun fichier n'a été créé. Réessayez dans quelques minutes.",
  export_uncertain:
    'Le fichier a peut-être été créé : vérifiez votre Google Drive avant de réessayer.',
  // Spec 041: the emails that a Mission prepared.
  emails_changed: 'Ces messages ont changé. Relisez-les avant de continuer.',
  emails_over: "Ces messages n'attendent plus.",
  emails_busy: 'Un message est en train de partir.',
  emails_incomplete: 'Un message ne peut pas partir tel quel. Corrigez-le ou retirez-le.',
  emails_none: "Il n'y a plus de message à envoyer.",
  emails_too_many: 'Il y a plus de messages que permis en une fois. Retirez-en.',
  emails_day_limit: 'La limite du jour serait dépassée. Retirez des messages, ou attendez demain.',
  emails_disabled: "L'envoi de courriels est coupé dans votre organisation.",
  emails_not_authorized: "Autorisez d'abord l'envoi depuis votre Gmail.",
  emails_confidential: 'Une source de ces messages est confidentielle : ils ne peuvent pas partir.',
  emails_access_lost: "Une source de ces messages n'est plus disponible pour vous.",
  // Spec 045: the rules by which emails leave without a click.
  rules_disabled: "Les envois automatiques sont coupés dans votre organisation.",
  rule_not_possible: 'Ces envois ne peuvent pas être automatisés.',
  rule_too_early: "Envoyez d'abord vous-même deux lots de cette méthode.",
  rule_changed: 'Les messages ont changé. Refaites un essai.',
  rule_incomplete: 'Cette règle ne peut rien envoyer.',
  recent_login_required: 'Reconnectez-vous pour continuer.',
  email_address_invalid: "Ce n'est pas l'adresse d'une personne.",
  email_empty: 'Un message a besoin d’un objet et d’un texte.',
  // Public data (spec 051).
  public_data_disabled: 'Les données publiques sont coupées dans votre organisation.',
  public_data_unreachable: 'data.gouv.fr ne répond pas. Réessayez dans quelques minutes.',
  public_data_timeout: 'data.gouv.fr met trop de temps à répondre. Réessayez.',
  public_file_not_found: "Ce fichier n'est plus sur data.gouv.fr.",
  public_file_elsewhere: "Ce fichier n'est pas hébergé par data.gouv.fr. Ouvrez-le sur le site, puis joignez-le.",
  // The databases of the organization (spec 052).
  data_source_not_found: "Cette base ou cette table ne vous est plus ouverte.",
  data_sources_unavailable: 'Les bases de données ne sont pas activées sur cette installation.',
  data_table_changed: 'Cette table a changé. Fermez, puis choisissez-la de nouveau.',
  data_source_limit_reached: 'Le nombre maximal de bases est atteint.',
  data_too_many_rows: 'Trop de lignes. Ajoutez un filtre, ou choisissez un résumé.',
  data_no_rows: 'Aucune ligne ne correspond.',
  data_request_invalid: 'Cette demande ne convient pas à ces colonnes.',
  data_host_not_allowed: "Cette adresse n'est pas permise sur cette installation.",
  data_role_can_write: 'Ce compte peut modifier la base. Donnez un compte en lecture seule.',
  data_role_privileged: 'Ce compte a trop de droits. Donnez un compte limité à la lecture.',
  data_source_unreachable: 'La base ne répond pas. Réessayez dans quelques minutes.',
  data_source_refused: "La base refuse la connexion. Vérifiez le nom de la base, l'utilisateur et le mot de passe.",
  data_certificate_refused: "L'identité du serveur n'a pas pu être vérifiée. Collez son certificat.",
  data_source_timeout: 'La base met trop de temps à répondre. Ajoutez un filtre, puis réessayez.',
  // Google Drive (spec 006).
  drive_unavailable: "Drive n'est pas disponible sur cette installation.",
  drive_unreachable: 'Google Drive est injoignable pour le moment. Réessayez dans quelques minutes.',
  drive_not_connected: "Votre Drive n'est pas connecté. Connectez-le depuis l'onglet Mon Drive.",
  drive_reconnect_required:
    "La connexion de votre Drive n'est plus valable. Renouvelez-la depuis l'onglet Mon Drive.",
  drive_file_not_found: 'Fichier introuvable ou inaccessible dans votre Drive.',
  drive_file_removed:
    "Un fichier n'est plus accessible dans votre Drive. Forge l'a retiré de la discussion.",
  drive_not_permitted:
    'Votre rôle ne permet plus de lire les fichiers venus de Drive.',
  drive_export_refused:
    "Google n'a pas pu convertir ce fichier. Téléchargez-le depuis Drive, puis joignez-le.",
  attachment_not_refreshable: 'Cette source ne peut pas être relue. Reprenez le fichier.',
  attachment_from_drive:
    'Un fichier pris dans Drive ne se garde pas dans une base. Branchez plutôt son dossier Drive sur la base.',
  // One answer for a folder that does not exist, is not mine, is in the trash or is a file (FR-11).
  drive_folder_not_found: 'Dossier introuvable ou inaccessible.',
  drive_root_not_allowed:
    "Un Drive entier ne peut pas être branché : choisissez un dossier à l'intérieur.",
  drive_mount_overlap:
    'Ce dossier est déjà branché sur cette base, ou il contient un dossier déjà branché, ou il est contenu dans un tel dossier.',
  drive_mount_limit:
    "Cette base a atteint le nombre maximal de dossiers branchés. Débranchez-en un pour en brancher un autre.",
  drive_mount_not_found: "Ce dossier n'est plus branché sur cette base.",
  drive_mount_suspended: 'La synchronisation de ce dossier est suspendue.',
  drive_mount_not_suspended:
    "La synchronisation de ce dossier n'est plus suspendue : il n'y a rien à reprendre.",
  drive_sync_too_soon: 'Ce dossier vient d\'être synchronisé. Réessayez dans quelques minutes.',
  drive_document_not_deletable:
    'Ce document vient de Drive : retirez-le du dossier dans Drive (puis resynchronisez), ou débranchez le dossier.',
}

/** Spec 018, FR-5: why a list of steps cannot work, and what to do. */
export const WORKFLOW_RULE_MESSAGES: Readonly<Record<WorkflowRule, string>> = {
  step_count: 'Un workflow compte de 2 à 6 étapes.',
  ask_first: 'Placez Demander au début : les questions sont posées avant le lancement.',
  search_once: 'Ajoutez Chercher : les étapes suivantes ont besoin de documents.',
  read_after_search: 'Placez Lire après Chercher : il lit les documents trouvés.',
  approve_before_step:
    'Placez Faire valider avant une autre étape : ici, rien ne dépend de cet accord.',
  write_last: "Terminez par Rédiger : c'est l'étape qui écrit le résultat.",
  mail_alone: "Choisissez une seule source : des bases ou vos courriels.",
  mail_approval:
    "Ajoutez Faire valider puis Lire après Chercher : vous verrez la liste de vos courriels avant que Forge ne les lise.",
  calendar_alone: 'Choisissez une seule source : des bases ou votre agenda.',
  calendar_approval:
    'Ajoutez Faire valider puis Lire après Chercher : vous verrez la liste de vos événements avant que Forge ne les lise.',
}

/** Spec 039, FR-5: why a method cannot be saved; for `wrong_plan`, see `MISSION_PROBLEM_MESSAGES`. */
export const METHOD_RULE_MESSAGES: Readonly<Record<Exclude<MethodRule, 'wrong_plan'>, string>> = {
  duplicate_variable: 'Deux questions ont le même nom. Changez-en un.',
  unknown_variable: 'Un texte utilise un nom entre accolades qui n\'a pas de question.',
  unused_variable: "Une question n'est utilisée dans aucun texte. Retirez-la.",
  address_in_text: 'Un texte contient une adresse web. Retirez-la.',
  tasks_changed: 'Chaque tâche « Chercher » doit garder au moins une base.',
  too_many_bases: 'Une méthode compte 10 bases au plus, toutes tâches comprises.',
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
export const OUTCOME_MESSAGES: Readonly<
  Record<Exclude<RagOutcome, 'answered' | 'unsourced' | 'acted'>, string>
> = {
  not_found: 'Je ne trouve pas cette information dans les documents.',
  no_source: "Je n'ai pas trouvé de source vérifiable pour répondre à cette question.",
  no_documents: 'Ces bases ne contiennent aucun document prêt à être lu.',
}

/** Spec 042 (FR-11): above an answer written from a page without any citation. */
export const UNSOURCED = 'Sans source'

/** FR-49: a citation that can no longer be opened, shown without any text of its passage. */
export const CITATION_STATUS_MESSAGES: Readonly<
  Record<Exclude<CitationStatus, 'available'>, string>
> = {
  document_deleted: "Document supprimé : ce passage n'est plus disponible.",
  // Spec 006: the base or the share in Drive, without saying which.
  access_removed: "Accès retiré : vous n'avez plus accès à ce document.",
}

/** Spec 006, FR-17: why a mounted folder is suspended, and how it starts again. */
export const SUSPENSION_MESSAGES: Readonly<Record<DriveSuspensionReason, string>> = {
  holder_connection_unusable:
    "Suspendu : la connexion Drive du titulaire n'est plus utilisable. Le titulaire doit la renouveler, ou une autre personne reprendre le branchement.",
  holder_not_editor:
    "Suspendu : le titulaire n'a plus le droit de déposer des documents dans cette base. Une autre personne doit reprendre le branchement.",
  holder_left_organization:
    "Suspendu : le titulaire a quitté l'organisation ou y est devenu Invité. Une autre personne doit reprendre le branchement.",
  holder_lost_folder_access:
    "Suspendu : le titulaire ne peut plus ouvrir ce dossier dans Drive. Le dossier doit lui être partagé à nouveau, ou une autre personne reprendre le branchement.",
}

/** Spec 006, FR-25: why a file of a mounted folder is not indexed. */
export const SKIP_REASON_MESSAGES: Readonly<Record<DriveSkipReason, string>> = {
  unsupported_format: "Fichier ignoré : son format n'est pas pris en charge.",
  file_type_mismatch: 'Fichier ignoré : son contenu ne correspond pas à son extension.',
  file_too_large: 'Fichier ignoré : il dépasse la taille maximale permise.',
  export_failed:
    "Fichier ignoré : Google n'a pas permis de le convertir. Il est peut-être trop volumineux, ou son téléchargement est interdit.",
}

/** Spec 006: how the authorization asked of Google ended (`?drive=`, closed list). */
export const DRIVE_RESULT_MESSAGES: Readonly<Record<DriveCallbackResult, string>> = {
  connected: 'Votre Drive est connecté.',
  denied: "Vous avez refusé l'accès à votre Drive : la connexion n'a pas été faite.",
  partial:
    "L'accès à Drive n'a pas été accordé en entier : la connexion n'a pas été faite. Recommencez en laissant cochée la case qui concerne Drive.",
  wrong_account:
    "Vous avez choisi un autre compte Google que celui de votre connexion à Forge : la connexion n'a pas été faite. Recommencez avec le même compte.",
  blocked: "L'administrateur de votre domaine Google n'autorise pas Forge à accéder à Drive.",
  expired: "La demande de connexion à Drive a expiré ou n'est plus valable. Recommencez.",
  error: 'La connexion de votre Drive a échoué. Réessayez dans quelques minutes.',
}

/**
 * Spec 006, FR-43: the Drive documents are left out for me, whatever the question. Nothing else is
 * ever said about documents left out: not how many, nor that some were (FR-42).
 */
export const DRIVE_NOTICE_MESSAGES: Readonly<Record<DriveNotice, string>> = {
  drive_not_connected:
    'Les documents venus de Drive ne sont pas pris en compte : connectez votre Drive.',
  drive_reconnect_required:
    'Les documents venus de Drive ne sont pas pris en compte : renouvelez la connexion de votre Drive.',
  drive_unreachable:
    'Les documents venus de Drive ne sont pas pris en compte : Google Drive est injoignable pour le moment.',
  drive_unavailable:
    "Les documents venus de Drive ne sont pas pris en compte : Drive n'est pas disponible sur cette installation.",
  // Spec 009 (FR-15): connecting a Drive would change nothing, so the message does not suggest it.
  drive_not_permitted:
    'Les documents venus de Drive ne sont pas pris en compte : votre rôle dans cette organisation ne le permet pas.',
}

/**
 * Spec 012, FR-17: a folder is mounted on a base of the conversation. A fixed sentence: it depends
 * neither on the request nor on what was found, and says nothing of a document left out.
 */
export const DRIVE_MAY_BE_MISSING = 'Des documents Drive peuvent manquer.'

/** Spec 012, FR-12: the limits an analysis names. The one on attempts is never among them. */
export const ANALYSIS_LIMIT_LABELS: Readonly<Record<AnalysisLimit, string>> = {
  documents: 'nombre de documents',
  volume: 'volume lu',
  searches: 'nombre de recherches',
  duration: 'durée',
  cost: 'coût',
}

/** « Limite atteinte : volume lu. » */
export function limitsSentence(limits: readonly AnalysisLimit[]): string {
  const names = limits.map((limit) => ANALYSIS_LIMIT_LABELS[limit]).join(', ')
  return `${limits.length > 1 ? 'Limites atteintes' : 'Limite atteinte'} : ${names}.`
}

/** Spec 012, FR-3: what a limit reached while preparing changes in the plan. */
export const PLAN_LIMIT_MESSAGES: Readonly<Record<AnalysisLimit, string>> = {
  documents:
    "Le plan contient déjà le nombre maximal de documents : d'autres pouvaient aussi correspondre à votre demande.",
  volume:
    'Il y a trop de texte pour tout lire : les documents les plus longs seront lus en partie.',
  searches: "La recherche s'est arrêtée à sa limite : des documents utiles peuvent manquer.",
  duration: 'La préparation a atteint sa durée maximale : des documents utiles peuvent manquer.',
  cost: 'La préparation a atteint son coût maximal : des documents utiles peuvent manquer.',
}

/**
 * Spec 012, FR-6: nothing to read. Always the same words: they say nothing of a document that
 * exists but cannot be read.
 */
export const NO_MATCHING_DOCUMENT =
  "Aucun document ne correspond à votre demande dans les bases choisies. Aucune lecture n'a été lancée."

/**
 * Spec 033, FR-8: why the plans that the model proposed were refused. In simple words: several of
 * the rules say the same thing to a person.
 */
export const MISSION_PROBLEM_MESSAGES: Readonly<Record<MissionProblem, string>> = {
  unreadable_answer: "Le modèle n'a pas répondu dans la forme attendue.",
  already_asked: 'Le modèle a posé de nouvelles questions, alors que vous aviez déjà répondu.',
  too_few_tasks: 'Le plan ne comptait pas assez de tâches.',
  too_many_tasks: 'Le plan comptait trop de tâches.',
  duplicate_task: 'Le plan contenait deux fois la même tâche.',
  unknown_capability: 'Le plan demandait une action que Forge ne sait pas faire.',
  unknown_dependency: "Une tâche attendait une tâche qui n'existe pas.",
  cycle: "Des tâches s'attendaient l'une l'autre.",
  wrong_input: 'Une tâche ne recevait pas ce dont elle a besoin.',
  useless_task: 'Une tâche ne servait pas au résultat.',
  several_results: 'Le plan menait à plusieurs résultats.',
  no_result: 'Le plan ne menait à aucun résultat.',
  unknown_knowledge_base: "Le plan utilisait une base que vous n'avez pas choisie.",
  unknown_address: "Le plan ouvrait une adresse que vous n'avez pas écrite.",
  unknown_tool: "Le plan utilisait un outil externe qui n'est pas disponible.",
  several_servers: 'Le plan utilisait plusieurs applications : une seule est possible.',
  wrong_call: "Un appel à l'outil externe était mal formé.",
  too_many_documents: 'Le plan lisait trop de documents.',
  empty_text: 'Une tâche était incomplète.',
  wrong_items: "Le plan ne disait pas ce qu'il faut attendre du résultat.",
  too_costly: 'Le plan coûtait trop cher.',
}

/** FR-47: « vous n'avez plus accès à N des M bases de cette conversation ». */
export function partialAccessMessage({ readable, total }: PartialAccess): string {
  return `Vous n'avez plus accès à ${total - readable} des ${total} bases de cette conversation. La réponse ne porte que sur celles que vous pouvez encore lire.`
}

/** Spec 009 (FR-11): the bases of a configured agent that I cannot read, never named. */
export function agentPartialAccessMessage({ readable, total }: PartialAccess): string {
  return `Vous n'avez pas accès à ${total - readable} des ${total} bases de cet assistant. Les réponses ne portent que sur celles que vous pouvez lire.`
}

/** Spec 018 (FR-27): the same for the bases of a workflow, before its launch. */
export function workflowPartialAccessMessage({ readable, total }: PartialAccess): string {
  return `Vous n'avez pas accès à ${total - readable} des ${total} bases de ce workflow. Seules celles que vous pouvez lire seront utilisées.`
}

/** Spec 020 (FR-8): I can read none of its bases; only its owner is told to choose others. */
function noReadableWorkflowBase({ is_owner, owner_name }: Owned): string {
  const none = "Vous n'avez accès à aucune des bases de ce workflow."
  if (is_owner) return `${none} Demandez un accès, ou choisissez d'autres bases dans le workflow.`
  if (owner_name === null) {
    return `${none} Ce workflow n'a plus de propriétaire. Contactez un administrateur de votre organisation pour demander un accès.`
  }
  return `${none} Contactez ${owner_name}, propriétaire du workflow, pour demander un accès.`
}

/** Spec 013, FR-12: an answer of the assistant stopped between two calls. What is shown stays. */
export const STOPPED_BY_LIMIT = 'Incomplet : limite de dépense atteinte.'
/** Spec 013, FR-13. */
export const ANSWER_CUT = 'Réponse coupée : longueur maximale atteinte.'
/** Spec 025, FR-27: the connection was lost; the text already received stays. */
export const ANSWER_INCOMPLETE = 'Réponse incomplète.'
/** Spec 025, FR-28. */
export const ANSWER_STOPPED = 'Réponse arrêtée.'

/** Spec 025, FR-30: what a stop may change, without any amount. */
export function stoppedMessage(hasText: boolean): string {
  return `${hasText ? 'Ce texte' : 'Cet échange'} peut ne pas être gardé. Un arrêt peut compter plus qu'une réponse complète.`
}

const LIMIT_REACHED: Readonly<Record<SpendingLimit, string>> = {
  person: 'Vous avez atteint votre limite du mois. Elle',
  organization: 'Votre organisation a atteint sa limite du mois. Elle',
  platform: 'La plateforme a atteint sa limite du mois. Elle',
}
/** The refusal of an analysis: only my own limit comes with what is left (FR-17, FR-20). */
const TOO_LITTLE_LEFT: Readonly<Record<SpendingLimit, string>> = {
  person: " : c'est plus que ce qu'il vous reste ce mois-ci. Votre limite",
  organization: " : c'est plus que ce qu'il reste à votre organisation ce mois-ci. Sa limite",
  platform: " : c'est plus que ce qu'il reste à la plateforme ce mois-ci. Sa limite",
}

/** What to do, by who can change the limit reached: that of the platform, only its operator. */
function spendingAdvice(
  { limit, free_model_available: free }: SpendingRefusal,
  canManage: boolean,
): string {
  if (canManage && limit !== 'platform') {
    const change = "Vous pouvez changer cette limite dans l'onglet « Dépenses »"
    return free ? `${change}, ou commencer une conversation avec un modèle gratuit.` : `${change}.`
  }
  const contact = canManage
    ? "Contactez l'exploitant de la plateforme"
    : 'Contactez un administrateur'
  return free ? `${contact}, ou commencez une conversation avec un modèle gratuit.` : `${contact}.`
}

/** Spec 013, FR-11: which limit is reached, when it starts again and what to do. */
function spendingMessage(
  spending: SpendingRefusal,
  canManage: boolean,
  purpose?: keyof typeof MAY_COST,
): string {
  const { limit, needed_usd: needed, available_usd: available } = spending
  let reached = LIMIT_REACHED[limit]
  if (needed !== null) {
    // Its preparation is already paid: a little less than the maximum shown in the plan.
    const what = purpose === undefined ? 'Cette analyse peut encore' : MAY_COST[purpose]
    reached = `${what} coûter ${formatSpending(needed)} au plus`
    reached +=
      available === null
        ? TOO_LITTLE_LEFT[limit]
        : `, et il vous reste ${formatRemaining(available)} ce mois-ci. Votre limite`
  }
  const advice = spendingAdvice(spending, canManage)
  return `${reached} se renouvelle le ${formatRenewal(spending.renews_on)}. ${advice}`
}

const MAY_COST = {
  workflow: 'Cette exécution peut',
  proposal: 'Cette demande peut',
  method: 'Cette demande peut',
} as const

/** Spec 021: where the usual message speaks of a conversation, of an agent or of a run. */
const PROPOSAL_MESSAGES: Readonly<Record<string, string>> = {
  model_unavailable: PROPOSAL_FAILED,
  agent_error: PROPOSAL_FAILED,
  access_lost: "La demande s'est arrêtée : vous ne pouvez plus créer de workflow ici.",
  no_usable_model:
    "Aucun modèle n'est utilisable pour préparer une proposition. Contactez un administrateur, ou partez d'un exemple.",
  model_not_allowed: "Ce modèle n'est plus utilisable ici. Choisissez-en un autre.",
}

/** Spec 018: where the usual message speaks of a conversation or of an agent. */
const WORKFLOW_MESSAGES: Readonly<Record<string, string>> = {
  not_found: "Ce workflow n'est plus disponible.",
  no_readable_knowledge_base: noReadableWorkflowBase({ is_owner: true, owner_name: null }),
  agent_default_model_unavailable:
    "Le modèle par défaut de ce workflow n'est pas utilisable. Choisissez un autre modèle.",
  no_usable_model:
    "Aucun modèle n'est utilisable pour ce workflow dans votre organisation. Contactez un administrateur.",
  model_unavailable:
    'Le modèle est momentanément indisponible. Relancez plus tard, ou avec un autre modèle.',
  agent_error: "L'exécution a rencontré une erreur. Relancez le workflow.",
  // Spec 020 (C1): the rule, the same whoever the person is.
  person_not_eligible:
    "Cette personne ne peut pas être choisie pour ce workflow. Vérifiez qu'elle fait partie de votre organisation et qu'elle n'est pas Invitée.",
  share_not_found: "Ce workflow n'est déjà plus partagé avec cette personne.",
}

/** Spec 039: where the usual message speaks of a conversation, of an agent or of a workflow. */
const METHOD_MESSAGES: Readonly<Record<string, string>> = {
  not_found: "Cette méthode n'est plus disponible.",
  conversation_not_found: "Cette mission n'est plus dans votre historique.",
  no_usable_model:
    "Aucun modèle n'est utilisable pour cette méthode dans votre organisation. Contactez un administrateur.",
  model_not_allowed: "Ce modèle n'est plus utilisable ici. Choisissez-en un autre.",
  default_model_unavailable: 'Choisissez un modèle.',
  model_unavailable: 'Le modèle est momentanément indisponible. Réessayez plus tard.',
  agent_error: "Le modèle n'a rien pu proposer. Écrivez vos questions vous-même.",
  person_not_eligible:
    "Cette personne ne peut pas être choisie pour cette méthode. Vérifiez qu'elle fait partie de votre organisation et qu'elle n'est pas Invitée.",
  workflow_already_shared: 'Cette personne a déjà accès à cette méthode.',
  share_not_found: "Cette méthode n'est déjà plus partagée avec cette personne.",
}

/** What a file says otherwise than a sending to Google (spec 036). */
const FILE_MESSAGES: Readonly<Record<string, string>> = {
  result_access_lost:
    "Ce fichier ne peut plus être fait : une partie des informations n'est plus disponible pour vous.",
  result_not_recognized: "Ce résultat n'a pas pu être vérifié. Relancez le workflow.",
  result_too_large: 'Ce résultat est trop volumineux pour un fichier.',
  conversation_not_found: "Ce résultat n'est plus disponible.",
}

export interface MessageContext {
  /** The screens of a workflow (specs 018 and 021) and the files of a discussion (spec 017) have
   *  their own words for some codes. */
  purpose?: 'workflow' | 'method' | 'proposal' | 'attachment' | 'file'
  /** Whose the workflow is (its name: untrusted, plain text): `no_readable_knowledge_base`. */
  owner?: Owned
  /** Display name of the conversation's model (from the catalog): named by `model_unavailable`. */
  model?: string
  /** Name of the document already in the base (untrusted, plain text): `duplicate_content`; of the
   *  file already in the discussion, with the purpose `attachment`: `duplicate_name` too. */
  existingDocument?: string
  /** Why a mount is suspended (closed list, else ignored): `drive_mount_suspended`. */
  reason?: string
  /** Seconds before another request is accepted: `drive_sync_too_soon`. */
  retryAfterSeconds?: number
  /** The limit reached: `spending_limit_reached`. */
  spending?: SpendingRefusal
  /** `spending:manage` in the active organization; unknown is no: `spending_limit_reached`. */
  canManageSpending?: boolean
  /** The rule broken (closed list, else ignored): `invalid_workflow`. */
  workflow?: Pick<WorkflowRefusal, 'rule'>
  /** What is wrong (closed lists, else ignored): `invalid_method`. */
  method?: MethodRefusal
  /** How many slides there would be: `presentation_too_long`. */
  slides?: number
  /** The highest limit permitted: `limit_above_platform_cap`. */
  platformCapUsd?: number
}

/** Why a file could not be read during its upload (spec 047, FR-3). */
const NOT_READ: Readonly<Record<string, string>> = {
  no_text: "Il n'y a pas de texte à lire\u00a0: c'est une image ou un document scanné.",
  password_protected: 'Ce fichier est protégé par un mot de passe.',
  too_long: 'Ce fichier est trop long.',
  timeout: 'La lecture a pris trop de temps.',
  dangerous_content: 'Ce fichier contient un élément dangereux.',
}

function isSuspensionReason(reason: string): reason is DriveSuspensionReason {
  return Object.hasOwn(SUSPENSION_MESSAGES, reason)
}

/** Spec 017 (FR-8): the file is already in the discussion. Never a word of a base. */
function duplicateAttachment(
  code: 'duplicate_name' | 'duplicate_content',
  existing: string | undefined,
): string {
  if (code === 'duplicate_name') {
    const named = existing === undefined ? '.' : ` : « ${existing} ».`
    return `Un fichier joint à cette discussion porte déjà ce nom${named} Renommez votre fichier ou supprimez l'ancien.`
  }
  return existing === undefined
    ? 'Ce contenu est déjà joint à cette discussion.'
    : `Ce contenu est déjà joint à cette discussion sous le nom « ${existing} ».`
}

function methodMessage({ rule, problems }: MethodRefusal): string {
  if (rule !== 'wrong_plan') return METHOD_RULE_MESSAGES[rule]
  const why = problems.map((problem) => MISSION_PROBLEM_MESSAGES[problem])
  return [MESSAGES.invalid_method, ...why].join(' ')
}

/** French message for an error code; a generic message for any unknown code. */
export function messageFor(code: string, context: MessageContext = {}): string {
  if (code === 'no_readable_knowledge_base' && context.purpose === 'workflow' && context.owner) {
    return noReadableWorkflowBase(context.owner)
  }
  if (context.purpose === 'workflow' && Object.hasOwn(WORKFLOW_MESSAGES, code)) {
    return WORKFLOW_MESSAGES[code]
  }
  if (context.purpose === 'method' && Object.hasOwn(METHOD_MESSAGES, code)) {
    return METHOD_MESSAGES[code]
  }
  if (code === 'invalid_method' && context.method !== undefined) {
    return methodMessage(context.method)
  }
  if (context.purpose === 'proposal' && Object.hasOwn(PROPOSAL_MESSAGES, code)) {
    return PROPOSAL_MESSAGES[code]
  }
  if (context.purpose === 'file' && Object.hasOwn(FILE_MESSAGES, code)) return FILE_MESSAGES[code]
  if (code === 'presentation_too_long' && context.slides !== undefined) {
    return `Cette présentation aurait ${context.slides} diapositives, pour 25 au plus. Demandez un résultat plus court.`
  }
  if (code === 'model_unavailable' && context.model !== undefined) {
    return `Le modèle ${context.model} est momentanément indisponible. Réessayez, ou choisissez un autre modèle.`
  }
  if (
    context.purpose === 'attachment' &&
    (code === 'duplicate_name' || code === 'duplicate_content')
  ) {
    return duplicateAttachment(code, context.existingDocument)
  }
  if (code === 'duplicate_content' && context.existingDocument !== undefined) {
    return `Ce contenu existe déjà dans cette base sous le nom « ${context.existingDocument} ».`
  }
  if (code === 'spending_limit_reached' && context.spending !== undefined) {
    const { spending, canManageSpending = false, purpose } = context
    // Attaching a file costs nothing: it has no words of its own here.
    const costly = purpose === 'attachment' || purpose === 'file' ? undefined : purpose
    return spendingMessage(spending, canManageSpending, costly)
  }
  if (code === 'limit_above_platform_cap' && context.platformCapUsd !== undefined) {
    const cap = formatSpending(context.platformCapUsd)
    return `Aucune limite ne peut dépasser ${cap}, le plafond fixé par la plateforme.`
  }
  const rule = context.workflow?.rule
  if (code === 'invalid_workflow' && rule && Object.hasOwn(WORKFLOW_RULE_MESSAGES, rule)) {
    return WORKFLOW_RULE_MESSAGES[rule]
  }
  const { reason, retryAfterSeconds } = context
  if (code === 'attachment_not_read' && reason !== undefined && Object.hasOwn(NOT_READ, reason)) {
    return NOT_READ[reason]
  }
  if (code === 'drive_mount_suspended' && reason !== undefined && isSuspensionReason(reason)) {
    return SUSPENSION_MESSAGES[reason]
  }
  if (code === 'drive_sync_too_soon' && retryAfterSeconds !== undefined) {
    const minutes = Math.max(1, Math.ceil(retryAfterSeconds / 60))
    return `Vous pourrez relancer la synchronisation dans ${minutes} min.`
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

/** `reason` and `retryAfterSeconds` of a caught value (`ApiError` of a Drive refusal). */
function driveContext(error: object): Pick<MessageContext, 'reason' | 'retryAfterSeconds'> {
  const reason = 'reason' in error ? error.reason : undefined
  const seconds = 'retryAfterSeconds' in error ? error.retryAfterSeconds : undefined
  return {
    reason: typeof reason === 'string' ? reason : undefined,
    retryAfterSeconds: typeof seconds === 'number' ? seconds : undefined,
  }
}

/** The rule of a caught value (`ApiError` of `invalid_workflow`), checked by `messageFor`. */
function brokenRule(error: object): MessageContext['workflow'] {
  if (!('workflow' in error)) return undefined
  const { workflow } = error
  if (typeof workflow !== 'object' || workflow === null || !('rule' in workflow)) return undefined
  return typeof workflow.rule === 'string' ? { rule: workflow.rule as WorkflowRule } : undefined
}

/** What is wrong with a method, on a caught value (`ApiError`, which checked it). */
function wrongMethod(error: object): MethodRefusal | undefined {
  if (!('method' in error) || typeof error.method !== 'object' || error.method === null) {
    return undefined
  }
  return error.method as MethodRefusal
}

/** Spec 030 (FR-4): the same words on the screen of the organization and on any refusal. */
export function deletedOn(dueAt: string): string {
  return `Cette organisation sera supprimée le ${formatDate(dueAt)}.`
}

/**
 * French message for a caught value: its string `code` if any, never its text. The name of the
 * existing document, the reason, the delay and the broken rule are taken from the error itself.
 */
export function errorMessage(error: unknown, context: MessageContext = {}): string {
  if (typeof error === 'object' && error !== null && 'code' in error) {
    const { code } = error
    if (code === 'organization_suspended' && 'deletionDueAt' in error) {
      const { deletionDueAt } = error
      if (typeof deletionDueAt === 'string') return deletedOn(deletionDueAt)
    }
    if (typeof code === 'string') {
      const existingDocument = context.existingDocument ?? existingDocumentName(error)
      const own = {
        ...driveContext(error),
        workflow: brokenRule(error),
        method: wrongMethod(error),
      }
      return messageFor(code, { ...own, ...context, existingDocument })
    }
  }
  return GENERIC_ERROR
}
