/**
 * Typed client for the FastAPI backend. Types mirror backend/app/schemas (the Pydantic schemas are
 * the source of truth): UUIDs and datetimes are strings in JSON.
 *
 * Every call goes through `request()`, which:
 * - sends the session cookie (same origin, through the Vite proxy in dev);
 * - adds `X-CSRF-Token` on unsafe methods (token kept in this module's memory only, never in
 *   `localStorage` / `sessionStorage`; set by `setCsrfToken()` from `GET /api/auth/session`);
 * - adds `X-Organization-Id` when an `orgId` is given (always passed explicitly by the caller);
 * - calls the `onUnauthenticated` handler on any 401, then throws an `ApiError`.
 */
import { readSSE } from './sse'

// --- Contract types (backend/app/schemas) ---------------------------------------------------

/** `app/schemas/common.py` */
export type Role = 'owner' | 'admin' | 'member' | 'guest'
export type Permission =
  | 'organization:read'
  | 'organization:leave'
  | 'organization:rename'
  // Spec 030: an Owner alone.
  | 'organization:delete'
  | 'agents:use'
  | 'members:read'
  | 'members:manage'
  | 'admins:manage'
  | 'owners:manage'
  | 'audit:read'
  | 'models:read'
  | 'models:manage'
  // Spec 004 (FR-65)
  | 'knowledge_bases:use'
  | 'knowledge_bases:administer'
  // Spec 006 (FR-1, FR-55)
  | 'drive:connect'
  // Spec 009
  | 'configured_agents:use'
  | 'configured_agents:create'
  | 'configured_agents:administer'
  // Spec 013: my own spending; the organization's, and its limits.
  | 'spending:read_own'
  | 'spending:manage'
  // Spec 018: one's own workflows; a Guest has none.
  | 'workflows:use'
  // Spec 020: see every workflow (never its content), delete one, designate its owner.
  | 'workflows:administer'
  // Spec 022: send the result of one's own run to Google; allow or stop it for the organization.
  | 'results:export'
  | 'results:manage_export'
  // Spec 036: download my result as a file.
  | 'results:download'
  | 'mail:connect'
  | 'mail:manage'
  // Spec 041: send from my own Gmail; decide what the organization allows of it.
  | 'mail:send'
  | 'mail:manage_sending'
  // Spec 029: read one's own calendar; decide what the organization allows of it.
  | 'calendar:connect'
  | 'calendar:manage'
  | 'tool_servers:manage'
  // Spec 052: connect the databases of the organization.
  | 'data_sources:manage'
  | 'conversations:manage_own'
  | 'attachments:add'
  // Spec 042: use the browser copilot; decide what the organization allows of it.
  | 'copilot:use'
  | 'copilot:manage'
  // Spec 043: have it act on a page.
  | 'copilot:act'
  // Spec 037: send searches to the web; decide what the organization allows of it.
  | 'web:use'
  | 'web:manage'
  // Spec 031: know that a support access is open; the code, the requests and every decision.
  | 'support:read'
  | 'support:manage'
/**
 * Spec 009: what a person may do with one configured agent (`AgentAction`, `app/core/authz.py`).
 * Derived by the server, never granted by a role: only met in a refusal of the audit log.
 */
export type AgentAction = 'agent:run' | 'agent:manage' | 'agent:delete' | 'agent:assign_owner'
/** Spec 020: the same for one workflow (`WorkflowAction`, `app/core/authz.py`). */
export type WorkflowAction =
  | 'workflow:launch'
  | 'workflow:manage'
  | 'workflow:delete'
  | 'workflow:assign_owner'

/** `app/schemas/auth.py` : `UserOut`, `SessionOut` */
export interface User {
  id: string
  email: string
  name: string
  picture_url: string | null
}
export interface SessionInfo {
  user: User
  csrf_token: string
  /** Spec 031: designated by the platform to ask organizations for a support access. */
  support_operator: boolean
}

/** `app/schemas/organizations.py` */
interface OrganizationIdentity {
  id: string
  name: string
  role: Role
}
/** Spec 030: a deletion that is asked. Nothing is usable until `due_at`, then all is erased. */
export interface OrganizationDeletion {
  due_at: string
  can_cancel: boolean
}
export interface OrganizationSummary extends OrganizationIdentity {
  deletion: OrganizationDeletion | null
}
/** Spec 030 (FR-2): what a deletion asked now would erase, in numbers only. */
export interface DeletionPreview {
  due_at: string
  members: number
  knowledge_bases: number
  documents: number
}
export interface ActiveOrganization extends OrganizationIdentity {
  /** Sorted alphabetically by the server. */
  permissions: Permission[]
  /** Spec 022 (FR-14): may the results of this organization be sent to Google. */
  result_export_enabled: boolean
  /** Spec 036 (FR-15): may its results be downloaded as files. */
  result_files_enabled: boolean
  /** Spec 051 (FR-10): may the public data be searched; the operator allows it too. */
  public_data: boolean
  mail_access: MailAccessMode
  calendar_access: CalendarAccessMode
  mail_sending: MailSendingMode
  copilot_access: CopilotAccess
  /** Spec 031: the platform has operators, and I may know of the open accesses. */
  support_available: boolean
  /** Spec 040: the chat opens with « Forge ». */
  forge_home: boolean
}

/** `app/schemas/members.py` */
export interface Member {
  user_id: string
  name: string
  email: string
  picture_url: string | null
  role: Role
  joined_at: string
}

/** `app/schemas/invitations.py` */
export interface UserRef {
  user_id: string
  name: string
}
export interface Invitation {
  id: string
  /** Normalized (lower-case) address. */
  email: string
  role: Role
  invited_by: UserRef
  created_at: string
  expires_at: string
}
export interface MyInvitation {
  id: string
  organization_id: string
  organization_name: string
  role: Role
  invited_by_name: string
  expires_at: string
}

/** `app/schemas/audit.py` */
export type AuditAction =
  | 'organization.created'
  | 'organization.renamed'
  | 'invitation.created'
  | 'invitation.accepted'
  | 'invitation.declined'
  | 'invitation.revoked'
  | 'invitation.expired_on_use'
  | 'member.role_changed'
  | 'member.removed'
  | 'member.left'
  | 'permission.denied'
  | 'models.rules_updated'
  | 'agent.run'
  // Spec 004 (FR-66): an entry about a document carries its id, type and size, never its name.
  | 'knowledge_base.created'
  | 'knowledge_base.renamed'
  | 'knowledge_base.level_changed'
  | 'knowledge_base.deleted'
  | 'knowledge_base.admin_access'
  | 'knowledge_base.owner_designated'
  | 'knowledge_base.ownerless'
  | 'knowledge_base.access_denied'
  | 'knowledge_base.search'
  | 'kb_member.added'
  | 'kb_member.removed'
  | 'kb_member.role_changed'
  | 'kb_member.lost'
  | 'document.uploaded'
  | 'document.upload_rejected'
  | 'document.rejected_dangerous'
  | 'document.deleted'
  // Spec 006 (FR-56): a Drive mount and its files by identifiers, never by name.
  | 'drive_mount.created'
  | 'drive_mount.deleted'
  | 'drive_mount.suspended'
  | 'drive_mount.resumed'
  | 'drive_mount.sync_completed'
  | 'drive_mount.sync_delayed'
  | 'drive_mount.purged'
  | 'drive_mount.taken_over'
  | 'drive_mount.sync_requested'
  | 'drive_document.deleted'
  // Spec 009 (FR-22): a configured agent by its id, never by its name.
  | 'agent.created'
  // Before spec 015; a change is now a publication.
  | 'agent.updated'
  | 'agent.published'
  | 'agent.duplicated'
  | 'agent.shared'
  | 'agent.unshared'
  | 'agent.owner_changed'
  | 'agent.admin_access'
  | 'agent.ownerless'
  | 'agent.deleted'
  // Spec 012 (FR-24): the plan of an analysis approved, refused or abandoned.
  | 'agent.plan_decided'
  // Spec 063 (FR-13): a regular task by its id, never by its request.
  | 'agent.regular_created'
  | 'agent.regular_paused'
  | 'agent.regular_ended'
  | 'agent.mode_chosen'
  // Spec 040 (FR-21): the screen of an action was opened, never the request.
  | 'agent.action_opened'
  // Spec 013 (FR-22): the limits, before and after.
  | 'spending.limits_updated'
  | 'spending.member_limit_updated'
  // Spec 018 (FR-35): a workflow by its id, a step by its number, never by their names.
  | 'workflow.created'
  | 'workflow.updated'
  | 'workflow.deleted'
  | 'workflow.run'
  // Spec 020 (FR-20): who shares, receives or owns it, by identifiers.
  | 'workflow.shared'
  | 'workflow.unshared'
  | 'workflow.owner_changed'
  | 'workflow.admin_access'
  | 'workflow.ownerless'
  // Spec 021 (FR-28): a request for a proposal, never its texts.
  | 'workflow.proposed'
  // Spec 022 (FR-25): a sending to Google or its refusal, never a title, a text nor the file.
  | 'workflow_run.result_exported'
  // Spec 022 (FR-14): sending to Google allowed or stopped for the organization.
  | 'organization.result_export_changed'
  // Spec 036 (FR-16): a file made from a result or its refusal, never a title nor a text.
  | 'result.file_made'
  | 'organization.result_files_changed'
  | 'organization.mail_access_changed'
  | 'organization.calendar_access_changed'
  // Spec 041 (FR-22): numbers only, never an address, a subject nor a text; the mode and the
  // limits, never the domain.
  | 'organization.mail_sending_changed'
  | 'mail.batch_ended'
  | 'mail.rule_activated'
  | 'mail.rule_suspended'
  | 'mail.rule_ended'
  | 'organization.mail_rules_changed'
  // Spec 042: what is allowed of the copilot; how many forbidden sites, never which ones.
  | 'organization.copilot_access_changed'
  | 'organization.copilot_sites_changed'
  // Spec 043: on or off and how many sites; what was done on a page, in numbers.
  | 'organization.copilot_actions_changed'
  | 'copilot.acted'
  // Spec 037: the web allowed or stopped; how many sites, never which ones.
  | 'organization.web_changed'
  // Spec 051 (FR-10).
  | 'organization.public_data_changed'
  // Spec 030 (FR-16).
  | 'organization.deletion_scheduled'
  | 'organization.deletion_cancelled'
  | 'tool_server.created'
  | 'tool_server.updated'
  | 'tool_server.deleted'
  | 'tool_server.secret_replaced'
  | 'tool_server.secret_cleared'
  | 'tool_server.tool_opened'
  | 'tool_server.tool_closed'
  | 'tool_server.tool_kind_changed'
  | 'tool_server.tool_changed'
  // Spec 052.
  | 'data_source.created'
  | 'data_source.updated'
  | 'data_source.reconnected'
  | 'data_source.deleted'
  | 'data_source.tables_changed'
  | 'data_source.taken'
  // Spec 031 (FR-13): never the text of a request.
  | 'support.requested'
  | 'support.accepted'
  | 'support.refused'
  | 'support.stopped'
  | 'support.ended'
  | 'support.viewed'
  | 'support.code_replaced'
export type AuditTargetType =
  | 'organization'
  | 'member'
  | 'invitation'
  | 'agent'
  | 'knowledge_base'
  | 'document'
  | 'drive_mount'
  // Spec 018: a workflow by its id, never by its name.
  | 'workflow'
  | 'tool_server'
  | 'data_source'
export type AuditOutcome = 'success' | 'denied' | 'error'
export type AuditDetailValue = string | number | boolean | null
/**
 * A person of an entry: who acted (`actor`) or whom it is about (`subject`). `name` is null when
 * the log cannot name them (show the id instead).
 */
export interface AuditActor {
  user_id: string | null
  name: string | null
}
export interface AuditEvent {
  id: number
  occurred_at: string
  actor: AuditActor
  action: AuditAction
  target_type: AuditTargetType | null
  target_id: string | null
  outcome: AuditOutcome
  details: Record<string, AuditDetailValue>
  /**
   * Spec 004 (T087): the person the entry is about (`details.user_id`, else the target of a
   * `member` entry), named like `actor`; null or absent when it designates no one.
   */
  subject?: AuditActor | null
}
export interface AuditPage {
  /** Newest first. */
  items: AuditEvent[]
  /** Pass it as `before_id` for the next (older) page; null on the last page. */
  next_before_id: number | null
}

/** `app/schemas/models.py` */
export type ModelProvider = 'anthropic' | 'google_genai' | 'openai' | 'ollama'
export type ModelCapability = 'tools' | 'streaming' | 'reasoning' | 'vision'
export type ModelStatus = 'available' | 'provider_not_configured' | 'retired'
export type DataDestination = 'anthropic' | 'google' | 'openai' | 'platform'
/**
 * How the price is shown (FR-1, amended 2026-11-29, review M1): a published price, with its `cost`;
 * a price not communicated yet (no figure); a model hosted by the platform.
 */
export type ModelPricing = 'per_token' | 'unconfirmed' | 'platform'
/** Indicative public price, in US dollars per million tokens. */
export interface ModelCost {
  input_usd_per_mtok: number
  output_usd_per_mtok: number
}
export interface CatalogModel {
  id: string
  provider: ModelProvider
  display_name: string
  /** In French, shown as is. */
  description: string
  /** Sorted by the server. */
  capabilities: ModelCapability[]
  context_window: number
  pricing: ModelPricing
  /** Non-null for `pricing: 'per_token'` only. */
  cost: ModelCost | null
  data_destination: DataDestination
  status: ModelStatus
}
/**
 * Anomaly: `allowed` and `status !== 'available'`. `confidential` (spec 004, FR-53): permitted
 * for confidential knowledge bases (an allowed model only).
 */
export interface OrganizationModel extends CatalogModel {
  allowed: boolean
  is_default: boolean
  confidential: boolean
}
/** Never any part of a key: only whether the provider is configured. */
export interface ProviderState {
  provider: ModelProvider
  configured: boolean
}
export interface OrganizationModels {
  /** The whole catalog, retired entries included, in catalog order. */
  models: OrganizationModel[]
  providers: ProviderState[]
  default_model_id: string
  ranks: ModelRanks
}
/** What a model is for (spec 038, FR-6). */
export type Strength = 'fast' | 'balanced' | 'strong'
/** One allowed model for each strength; null: the default one stands for it. */
export type ModelRanks = Record<Strength, string | null>
/**
 * Body of `PUT /api/organization/models`: 1 to 50 distinct ids, the default among them, and the
 * models permitted for confidential bases, always sent, distinct, among the allowed ones (spec
 * 004, RP8: the body is the authority). `ranks`: among the allowed ones too.
 */
export interface OrganizationModelsUpdate {
  allowed_model_ids: string[]
  default_model_id: string
  confidential_model_ids: string[]
  ranks: ModelRanks
}
/**
 * `GET /api/agents/{name}/models`. Spec 004 (FR-54, FR-70): for the RAG agent, on the bases of the
 * request (`knowledge_base_ids`, required for it, refused for any other agent). In a scope holding
 * a confidential base (`confidential_scope`), only the models permitted for it are usable;
 * `not_permitted_for_confidential` lists those left out by that rule alone, for the explanation.
 * False and empty for a standard scope and for every agent without knowledge bases.
 */
export interface UsableModels {
  models: CatalogModel[]
  /** The organization's default if usable for this agent, else null. */
  default_model_id: string | null
  confidential_scope: boolean
  not_permitted_for_confidential: CatalogModel[]
}
export interface ModelRef {
  id: string
  display_name: string
  provider: ModelProvider
}

/** `app/schemas/agents.py` */
export interface AgentInfo {
  name: string
  description: string
}
/**
 * Body of `POST /api/agents/{name}/invoke` and `/stream`. Any other field (generation settings
 * included) is refused (422). `model_id`: a new conversation only, among the usable models; for an
 * existing one, omit it or give the conversation's own model (409 `conversation_model_fixed`).
 * `knowledge_base_ids` (spec 004, FR-46): the bases of a NEW conversation with the RAG agent, 1 to
 * 10 distinct readable ones (422 `knowledge_bases_required`), refused for any other agent (422
 * `knowledge_bases_not_supported`); for a next message, omit it or give the same set (409
 * `conversation_knowledge_bases_fixed`). For the RAG agent, `message` is 1 to 2 000 characters once
 * its surrounding blanks are stripped (422 of validation, like the direct search).
 * `stopped_answer_ids` (spec 025, FR-29): the `answer_id` of the answers stopped in this
 * conversation, 50 at most (422 beyond); read for `rag` and the configured agents.
 * `as_table` (spec 027, FR-14): « Répondre avec un tableau », for this question only; true or false,
 * anything else is a 422. Read for `rag` and the configured agents.
 */
export interface RunRequest {
  message: string
  thread_id?: string
  model_id?: string
  knowledge_base_ids?: string[]
  stopped_answer_ids?: string[]
  tool_server_id?: string | null
  as_table?: boolean
  /** Forge chose the model of this NEW conversation (spec 038). */
  automatic?: boolean
  /**
   * Spec 040: the message belongs to a discussion with « Forge », where each one has its own agent
   * and model, and may change the bases.
   */
  forge?: boolean
  /** Spec 049: the card of the assistant being made, tried on this question. */
  guide_revision?: string
}
/** `app/schemas/choices.py` (spec 038) */
export type ChoiceMode = 'direct' | 'question' | 'analysis' | 'mission'
/** Which line of the rule applied; `person`: the mode was chosen by the person. */
export type ChoiceRule =
  | 'person'
  | 'no_document'
  | 'one_answer'
  | 'several_documents'
  | 'several_steps'
  | 'unclear'
  | 'mission_not_offered'
  /** The message goes on with the Mission that waits (spec 040). */
  | 'mission_waiting'
  /** To do again at regular dates (spec 063). */
  | 'regular'
  | 'fallback'
export type ChosenBy = 'automatic' | 'person'
/**
 * Body of `POST /api/choices`. `mode`, `model_id`: chosen by the person; omitted, for them. `forge`
 * (spec 040): for a discussion, `thread_id` once it exists; without bases, its own.
 */
export interface ChoiceRequest {
  message: string
  knowledge_base_ids?: string[]
  forge?: boolean
  thread_id?: string
  mode?: ChoiceMode
  model_id?: string
}
/** Nothing is started: the request is then sent to `agent`, with this model. */
export interface ChoiceView {
  mode: ChoiceMode
  agent: string
  rule: ChoiceRule
  mode_by: ChosenBy
  model: ModelRef
  model_by: ChosenBy
  /** Null: a model of the platform, which costs nothing. */
  max_cost_usd: number | null
  /** What it is the maximum of; `call`: how many calls is not known in advance. */
  cost_of: 'answer' | 'call' | 'preparation'
  /** A mode that goes further, for a request that is not clear. */
  suggested: ChoiceMode | null
  /** Bases have to be chosen first. */
  needs_bases: boolean
  /** Spec 040: what may be opened instead; the mode is then the one that answers here. */
  action?: ForgeAction | null
}
/** `app/schemas/forge.py` (spec 040): what a discussion with « Forge » may open, and nothing else. */
export type ActionKind =
  | 'launch'
  | 'ask_agent'
  | 'make_workflow'
  | 'make_agent'
  | 'find'
  | 'open_screen'
export type ForgeScreen =
  | 'history'
  | 'agents'
  | 'knowledge_bases'
  | 'drive'
  | 'browsers'
  | 'spending'
  | 'members'
  | 'tool_servers'
  | 'data_sources'
  | 'audit'
  | 'models'
  | 'organization'
  /** Shown in the discussion, where they are stopped (spec 063). */
  | 'regular_tasks'
export type FoundKind = 'workflow' | 'method' | 'agent' | 'document' | 'conversation'
/** A base by its name, written by its members: plain text only (`app/schemas/agents.py`). */
export interface NamedBase {
  id: string
  name: string
}
/** Found by the words of the request; its texts are written by people: plain text only. */
export interface ActionCandidate {
  kind: FoundKind
  id: string
  name: string
  /** Its description, or the name of the base of a document. */
  detail: string
  knowledge_base_id: string | null
  /** An agent already asked in this discussion. */
  accepted: boolean
}
/** `allowed`: by the rule of the screen itself. `candidates`: three at most, none if not found. */
export interface ForgeAction {
  kind: ActionKind
  allowed: boolean
  screen: ForgeScreen | null
  candidates: ActionCandidate[]
}
/** Body of `POST /api/forge/actions`: what the person opened; nothing is launched by it. */
export interface OpenedAction {
  message: string
  kind: Exclude<ActionKind, 'ask_agent'>
  screen?: ForgeScreen
  target?: FoundKind
  target_id?: string
  thread_id?: string
  knowledge_base_ids?: string[]
}
/** Mirror of `RagOutcome` (`app/schemas/agents.py`). */
/** `unsourced` (spec 042): written from the page of a browser without any citation; shown, and said.
 * `acted` (spec 043): what was done on a page, in numbers; only in the history. */
export type RagOutcome =
  | 'answered'
  | 'not_found'
  | 'no_source'
  | 'no_documents'
  | 'unsourced'
  | 'acted'
/** FR-47: the user can still read `readable` of the `total` bases of the conversation. */
export interface PartialAccess {
  readable: number
  total: number
}
/** A number as the answer writes it, and its exact value; both null if the answer gives none. */
export interface ChartCell {
  row: number
  text: string | null
  value: string | null
}
export interface ChartColumn {
  column: number
  /** Those where a number of this column was found. */
  sources: number[]
  cells: ChartCell[]
}
export type ChartView = 'curve' | 'bars' | 'indicators'
export interface Chart {
  /** The first one by default. */
  views: ChartView[]
  columns: ChartColumn[]
}
/** The date of a row: `text` is its cell, `day` its place (`2024-01-01`). */
export interface ChartDay {
  row: number
  text: string
  day: string
}
/**
 * Mirror of `AnswerBlock` (`app/schemas/answer_blocks.py`; spec 027): what can be drawn from one
 * table of a verified answer. `line` counts from 1, `row` and `column` from 0, without the header.
 */
export interface ChartBlock {
  version: 1
  id: string
  kind: 'chart'
  state: 'ready' | 'impossible'
  /** Spec 065: `message` and `answer` for a direct answer, which has no source. */
  origin: 'sources' | 'message' | 'answer'
  line: number
  rows: number
  columns: number
  charts: Chart[]
  days: ChartDay[] | null
  /** The rows of a total. */
  left_out: number[]
  /** The columns where a number is not in its source. */
  not_found: number[]
  too_large: boolean
}
/** A block that cannot be read, kept to say so in its place. */
export interface InvalidBlock {
  state: 'invalid'
  line: number
}
/** What goes with a table of the answer. */
export type AnswerBlock = ChartBlock | InvalidBlock

/** Mirror of `PreviewRef` (`app/schemas/previews.py`; spec 028): never an address nor a name. */
export interface PreviewRef {
  id: string
  width: number
  height: number
}
/** « Voir la page » of a source; `image` exactly when `available`. */
export type SourcePreview = { page: number; label: 'page' | 'image' } & (
  | { status: 'available'; image: PreviewRef }
  | { status: 'unavailable'; image: null }
)
/** An attached image: its thumbnail, and what « Agrandir » shows. */
export interface AttachmentPreview {
  thumbnail: PreviewRef
  page: PreviewRef
}
/** Mirror of `GalleryBlock`: the images that the answer cites, with the number of a source. */
export interface GalleryBlock {
  version: 1
  id: 'gallery'
  kind: 'gallery'
  items: { n: number; image: PreviewRef }[]
  /** The images that are only among the sources. */
  more: number
}
/** Mirror of `AnswerBlocks`: the charts, then at most one gallery. */
export type GivenBlock = AnswerBlock | GalleryBlock
/** The result of a RAG run: outcome, verified citations, partial access, the answer's message. */
export interface RagResult {
  outcome: RagOutcome
  citations: CitedSource[]
  partial_access: PartialAccess | null
  message_id: string
  /** Spec 006 (FR-43): why the Drive documents were left out, whatever the question; never how
   * many, nor which ones. */
  drive_notice: DriveNotice | null
  /** Spec 008 (FR-4): the text searched for this answer; null when it is the question itself. */
  searched_question: string | null
  /** Spec 013 (FR-13): cut, its maximum length being reached. */
  truncated: boolean
  blocks: GivenBlock[]
}
export interface RunResponse {
  thread_id: string
  output: string
  /** The conversation's model, fixed for its whole life. */
  model: ModelRef
  /** The RAG agent's result; null for `assistant`. */
  rag: RagResult | null
  /** Spec 013: why the answer of `assistant` stops early; null when it is whole. */
  incomplete: 'spending_limit' | 'max_output' | null
}

/** `app/schemas/knowledge_bases.py` (spec 004) */
export type KnowledgeBaseLevel = 'standard' | 'confidential'
/** Mirror of `authz.KnowledgeBaseRole`: shown through labels, never tested to grant an action. */
export type KnowledgeBaseRole = 'owner' | 'editor' | 'reader'
export type KnowledgeBasePermission = 'kb:read' | 'kb:write' | 'kb:manage'
/** Body of `POST /api/knowledge-bases`: name 1 to 100 characters (trimmed); no default level. */
export interface KnowledgeBaseCreate {
  name: string
  level: KnowledgeBaseLevel
}
/** A base I am a member of (FR-4). */
export interface KnowledgeBaseSummary {
  id: string
  name: string
  level: KnowledgeBaseLevel
  my_role: KnowledgeBaseRole
  document_count: number
}
export interface KnowledgeBaseDetail extends KnowledgeBaseSummary {
  created_at: string
  /** Mine in this base: test these, never `my_role`. */
  permissions: KnowledgeBasePermission[]
}
export interface KnowledgeBaseMember {
  user_id: string
  name: string
  email: string
  role: KnowledgeBaseRole
  /** FR-12: set when an organization Owner or Admin added themselves; shown to every member. */
  added_as_admin_at: string | null
}
/** Administration view (FR-10): metadata only, no document name, no passage. */
export interface KnowledgeBaseAdminItem {
  id: string
  name: string
  level: KnowledgeBaseLevel
  members: KnowledgeBaseMember[]
  document_count: number
  size_bytes: number
  created_at: string
  /** FR-9: no base Owner left. */
  ownerless: boolean
  /** Spec 006 (FR-16): how many folders are mounted, in which state; never a name. */
  drive_mounts: DriveMountsSummary
}
export interface KnowledgeBaseRename {
  name: string
}
export interface KnowledgeBaseLevelUpdate {
  level: KnowledgeBaseLevel
}
export interface KnowledgeBaseMemberAdd {
  email: string
  role: KnowledgeBaseRole
}
export interface KnowledgeBaseMemberUpdate {
  role: KnowledgeBaseRole
}

/** `app/schemas/documents.py` (spec 004) */
export type MediaType =
  | 'pdf'
  | 'docx'
  | 'pptx'
  | 'xlsx'
  | 'png'
  | 'jpeg'
  | 'tiff'
  | 'txt'
  | 'md'
  | 'csv'
  | 'html'
export type DocumentStatus = 'pending' | 'processing' | 'indexed' | 'error'
/** Closed list (FR-28): the UI translates it, never a technical detail. */
export type DocumentErrorReason =
  | 'password_protected'
  | 'unreadable'
  | 'no_text'
  | 'too_long'
  | 'dangerous_content'
  | 'timeout'
  | 'internal_error'
export interface Document {
  id: string
  /** Untrusted (FR-19): shown as plain text only, never a path nor markup. */
  name: string
  media_type: MediaType
  size_bytes: number
  status: DocumentStatus
  /** Non-null exactly when `status === 'error'`. */
  error_reason: DocumentErrorReason | null
  page_count: number | null
  created_at: string
  indexed_at: string | null
  /** Spec 006 (FR-61): this list holds the uploaded documents only. */
  source: 'upload'
}
export interface DocumentPage {
  /** Newest first. */
  items: Document[]
  /** Opaque cursor for the next (older) page; null on the last page. */
  next_before: string | null
  /** Documents of the base in every status (not only on this page). */
  counts: Record<DocumentStatus, number>
}

/** `app/schemas/search.py` (spec 004) */
export type LocationKind = 'page' | 'slide' | 'sheet' | 'none'
export interface PassageAddress {
  location_kind: LocationKind
  /** Page, slide or sheet number, from 1; both or none. */
  page_start: number | null
  page_end: number | null
  /** Titles from the top; untrusted, plain text. */
  heading_path: string[]
}
/** Body of `POST /api/knowledge-bases/search`: query 1 to 2,000 characters, 1 to 10 distinct bases,
 * `limit` 1 to 20 (10 by default). Any other field is refused (422). */
export interface SearchRequest {
  query: string
  knowledge_base_ids: string[]
  limit?: number
}
export interface SearchHit {
  /** 1 = most relevant: the order of the hybrid search (sense and exact words, spec 007). */
  rank: number
  /** Proximity by the sense (cosine similarity); the list is NOT sorted by it (FR-10). */
  score: number
  chunk_id: string
  document_id: string
  /** Untrusted (FR-19): plain text only. */
  document_name: string
  knowledge_base_id: string
  address: PassageAddress
  text: string
  embedding_model: string
  /** Spec 006 (FR-52): path in the mounted Drive folder, the folder's name included; untrusted,
   * plain text only. Null for an uploaded document. */
  drive_path: string[] | null
}
export interface SearchResults {
  hits: SearchHit[]
  /** Spec 006 (FR-43): why the Drive documents were left out, whatever the query. */
  drive_notice: DriveNotice | null
}
/** A passage cited by an answer, as it comes with it: without its text (spec 026, FR-6). */
export interface CitedSource {
  /** From 1, in the order of the answer. */
  n: number
  chunk_id: string
  document_id: string
  /** Untrusted (FR-19): plain text only. */
  document_name: string
  knowledge_base_id: string | null
  attachment?: boolean
  /** Untrusted: plain text only. Null for a Guest, and when it is unknown (spec 026, FR-5). */
  knowledge_base_name: string | null
  address: PassageAddress
  /** Spec 006 (FR-52): path in the mounted Drive folder, the folder's name included; untrusted,
   * plain text only. Null for an uploaded document. */
  drive_path: string[] | null
  /** Spec 051 (FR-8): of a public file. */
  origin?: Origin | null
}
/** The same once opened, with its passage. */
export interface Citation extends CitedSource {
  text: string
}
export type CitationStatus = 'available' | 'document_deleted' | 'access_removed'
/** FR-49: `citation` (and its text) only when `available`. An Owner or Admin of the organization
 * who is not a member of the base gets the common error 403 `not_a_knowledge_base_member` instead
 * (FR-13, decision of 2026-12-09). */
export type CitationView =
  | { status: 'available'; citation: Citation; preview?: SourcePreview | null }
  | { status: 'document_deleted' | 'access_removed'; citation: null; preview?: null }

/** `app/schemas/result_exports.py` (spec 022): sending the result of a run to Google. */
export type ResultExportKind = 'document' | 'spreadsheet'
/** Every refusal of a sending, and the outcomes of Google that are not a creation (plan P3, P5). */
export type ResultExportErrorCode =
  | 'workflow_run_not_found'
  // Spec 044: of a Mission.
  | 'conversation_not_found'
  | 'result_not_recognized'
  | 'result_export_disabled'
  | 'result_has_no_table'
  | 'result_confidential'
  | 'result_access_lost'
  | 'export_not_authorized'
  | 'export_reconnect_required'
  | 'result_export_in_progress'
  | 'result_too_large'
  | 'export_refused'
  | 'export_unreachable'
  | 'export_uncertain'
/** Body of `POST /api/workflow-runs/{run_id}/exports`: a confirmed sending (FR-2). */
export interface ResultExportRequest {
  kind: ResultExportKind
  /** 1 to 200 characters, never blank (FR-3). */
  title: string
  with_sources: boolean
  /** A new one for each confirmation: one file per confirmation (FR-6). */
  confirmation_id: string
  /** The result as received, with its seal. */
  result: WorkflowFinal
}
/** The same for a Mission, whose result Forge has kept (spec 044, FR-8). */
export type MissionExportRequest = Omit<ResultExportRequest, 'result'>
/** The file created (AC-1): an address of `https://docs.google.com`, never kept by Forge. */
export interface ResultExportDone {
  url: string
  kind: ResultExportKind
}
/** Before the confirmation, without calling Google: may this result be sent, and why not. */
export interface ResultExportCheck {
  allowed: boolean
  reason: 'result_confidential' | 'result_export_disabled' | 'result_access_lost' | null
  /** My authorization to send is already given. */
  authorized: boolean
}
/** Body of `PUT /api/organization/result-export` (FR-14). */
// --- `app/schemas/result_files.py` (spec 036) ---

export type ResultFileFormat = 'word' | 'slides'
/** `title`: proposed, from the result; null for a workflow, whose result Forge does not have. */
export interface ResultFileCheck {
  confidential: boolean
  title: string | null
}
export interface ResultFileRequest {
  format: ResultFileFormat
  /** 1 to 200 characters. */
  title: string
  with_sources: boolean
}
export interface RunFileRequest {
  title: string
  with_sources: boolean
  result: WorkflowFinal
}
export interface ResultFilesSetting {
  enabled: boolean
}

export interface ResultExportSetting {
  enabled: boolean
}

/** `app/schemas/drive.py` (spec 006). Names, paths and addresses come from Google: plain text only. */
/** Pattern `^[A-Za-z0-9_-]{10,128}$`, checked by the server and again before any link is built. */
export type DriveId = string
export type DriveConnectionState = 'connected' | 'reconnect_required' | 'not_connected'
/** Value of `?drive=` after the Drive authorization: a closed list, any other value is ignored. */
export type DriveCallbackResult =
  | 'connected'
  | 'denied'
  | 'partial'
  | 'wrong_account'
  | 'blocked'
  | 'expired'
  | 'error'
/** My authorization to send a result to Google (spec 022, FR-19): apart from my connection. */
export interface DriveExportConnection {
  status: 'none' | 'active' | 'reconnect_required'
  /** `null` exactly when `status` is `none`. */
  google_email: string | null
}
/** Spec 023: the independent authorization to read one's mail. */
export type MailConnectionStatus = 'none' | 'active' | 'reconnect_required'
export type MailAccessMode = 'off' | 'standard' | 'confidential'
export interface MailConnection {
  status: MailConnectionStatus
  google_email: string | null
  can_connect: boolean
  available: boolean
}
export interface MailAccessSetting {
  mode: MailAccessMode
}
/** Spec 029: the same view, for the authorization to read one's calendar. */
export type CalendarConnection = MailConnection
export type CalendarAccessMode = MailAccessMode
/** What Forge reads of the person's own, with an authorization for each. */
export type PersonalSource = 'mail' | 'calendar'
/** Spec 041: `domain`, to the addresses of the domain of the organization only. */
export type MailSendingMode = 'off' | 'domain' | 'any'
/** `GET|PUT /organization/mail-sending`. The limits can only go down from 30, 50 and 200. */
export interface MailSendingSetting {
  mode: MailSendingMode
  domain: string | null
  batch_limit: number
  person_limit: number
  organization_limit: number
}
/** My own connection (FR-8): nobody else ever sees it. */
export interface DriveConnection {
  state: DriveConnectionState
  /** `null` exactly when `state` is `not_connected`. */
  email: string | null
  /** I hold `drive:connect` in at least one organization, whatever the active one. */
  can_connect: boolean
  /** Drive is configured on this installation (FR-6). */
  drive_available: boolean
}
export type DriveFolderLocation = 'my_drive' | 'shared_with_me' | 'shared_drives' | 'folder'
export interface DriveFolder {
  id: DriveId
  name: string
  kind: 'folder' | 'shared_drive'
}
/** My own folders, at most 1,000, sorted by name. */
export interface DriveFolderList {
  folders: DriveFolder[]
}
/** Body of `POST /api/knowledge-bases/{kb_id}/drive-mounts`. */
export interface DriveMountRequest {
  folder_id: DriveId
}
export type DriveMountStatus = 'syncing' | 'up_to_date' | 'delayed' | 'suspended'
export type DriveSuspensionReason =
  | 'holder_connection_unusable'
  | 'holder_not_editor'
  | 'holder_left_organization'
  | 'holder_lost_folder_access'
export type DriveLimit = 'files' | 'depth'
export type DriveSkipReason =
  | 'unsupported_format'
  | 'file_type_mismatch'
  | 'file_too_large'
  | 'export_failed'
export interface DriveMountHolder {
  user_id: string
  name: string
}
export interface DriveMountCounts {
  indexed: number
  pending: number
  error: number
  /** A reason without any file may be absent. */
  ignored: Partial<Record<DriveSkipReason, number>>
}
export interface DriveMount {
  id: string
  folder_name: string
  holder: DriveMountHolder
  status: DriveMountStatus
  /** Only when `suspended`. */
  suspension_reason: DriveSuspensionReason | null
  /** Only when `suspended`: the planned deletion, a date without time (`YYYY-MM-DD`). */
  purge_on: string | null
  last_success_at: string | null
  retry_at: string | null
  limit_reached: DriveLimit | null
  counts: DriveMountCounts
  created_at: string
}
/** The mounts of a base as the administrators see them (FR-16): every status is present. */
export interface DriveMountsSummary {
  count: number
  statuses: Record<DriveMountStatus, number>
}
export interface DriveMountList {
  mounts: DriveMount[]
  max_mounts: number
}
/** Answer (202) to `POST …/drive-mounts/{mount_id}/sync`. */
export interface DriveSyncRequest {
  status: 'requested' | 'already_pending'
}
/** Why Drive documents are left out for me (FR-42, FR-43): never how many, nor which ones. */
export type DriveNotice =
  | 'drive_not_connected'
  | 'drive_reconnect_required'
  | 'drive_unreachable'
  | 'drive_unavailable'
  /** My role in this organization does not open Drive documents (spec 009: a Guest). */
  | 'drive_not_permitted'
export interface DriveFile {
  item_id: string
  /** `null` for an ignored file. */
  document_id: string | null
  name: string
  path: string[]
  status: DocumentStatus | 'ignored'
  error_reason: DocumentErrorReason | null
  skip_reason: DriveSkipReason | null
}
export interface DriveFilePage {
  files: DriveFile[]
  next_offset: number | null
  drive_notice: DriveNotice | null
}
/** The interface builds « open in Drive » itself from `file_id` (ADR-0007): never an address. */
export type DriveLinkView =
  | { status: 'available'; file_id: DriveId }
  | { status: 'access_removed' | 'document_deleted'; file_id: null }

/** `app/schemas/configured_agents.py` (spec 009) */
export type ConfiguredAgentKind = 'rag'
/** Who may use an agent: its owner only, people by name, or the organization without its Guests. */
export type ConfiguredAgentScope = 'private' | 'people' | 'organization'
/**
 * Body of `POST /api/configured-agents`: name 1 to 80 characters, description 300 at most,
 * instructions 4,000 at most (trimmed), 1 to 10 distinct readable bases. Private at first. Any
 * other field is refused (422).
 */
export interface ConfiguredAgentCreate {
  kind: ConfiguredAgentKind
  name: string
  description?: string
  instructions?: string
  /** Null or absent: the organization's default. */
  default_model_id?: string | null
  knowledge_base_ids: string[]
  /** 4 at most (spec 015): one line of 1 to 150 characters each, all different. */
  suggested_questions?: string[]
}
/** Body of `PATCH /api/configured-agents/{id}`: what acts at once. The rest goes by the draft. */
export interface ConfiguredAgentUpdate {
  shared_with_organization: boolean
}
/**
 * What the screen shows when it acts (spec 015, FR-6): the published version and the draft, null
 * without one. Another state since: 409 `draft_changed`, and nothing changed.
 */
export interface ConfiguredAgentState {
  version: number
  revision: string | null
}
/** Body of `PUT /api/configured-agents/{id}/draft`: the whole draft, within the same limits. */
export interface ConfiguredAgentDraftSave extends ConfiguredAgentState {
  name: string
  description: string
  instructions: string
  default_model_id: string | null
  knowledge_base_ids: string[]
  suggested_questions: string[]
}
/** An agent I may use. */
export interface ConfiguredAgentSummary {
  id: string
  /** `name` and `description` are written by a user: plain text only. */
  name: string
  description: string
  kind: ConfiguredAgentKind
  /** Null: no owner left. */
  owner_name: string | null
  is_owner: boolean
  /** FR-11: I can read `readable` of the `total` bases; which ones is never told. */
  readable_knowledge_bases: number
  total_knowledge_bases: number
  /** Written by its owner: plain text only, never sent without the person. */
  suggested_questions: string[]
  /** Always false for an agent that is not mine. */
  has_draft: boolean
  /** Of the person who asks (spec 050). */
  is_favorite: boolean
}
export interface ConfiguredAgentKnowledgeBase {
  id: string
  /** Null: I can no longer read this base, but I may unplug it. */
  name: string | null
}
export interface ConfiguredAgentShare {
  user_id: string
  name: string
  email: string
}
/** What a version holds, for the agent's owner only (spec 015). */
export interface ConfiguredAgentContent {
  name: string
  description: string
  instructions: string
  default_model_id: string | null
  knowledge_bases: ConfiguredAgentKnowledgeBase[]
  suggested_questions: string[]
}
export interface ConfiguredAgentDraft extends ConfiguredAgentContent {
  /** Another one at each save. */
  revision: string
  updated_at: string
}
/** The whole configuration, for the agent's owner only: what is published, and the draft. */
export interface ConfiguredAgentDetail extends ConfiguredAgentContent {
  id: string
  kind: ConfiguredAgentKind
  version: number
  draft: ConfiguredAgentDraft | null
  shared_with_organization: boolean
  shares: ConfiguredAgentShare[]
}
export type ConfiguredAgentField =
  | 'name'
  | 'description'
  | 'instructions'
  | 'default_model_id'
  | 'knowledge_base_ids'
  | 'suggested_questions'
/** One of the 20 versions kept (spec 015, FR-15). */
export interface ConfiguredAgentVersionItem {
  number: number
  published_at: string
  /** Since the version before it. */
  changed_fields: ConfiguredAgentField[]
  is_published: boolean
}
export interface ConfiguredAgentVersion
  extends ConfiguredAgentVersionItem,
    Omit<ConfiguredAgentContent, 'knowledge_bases'> {
  /** `name` null: `deleted`, or no longer readable by me. */
  knowledge_bases: (ConfiguredAgentKnowledgeBase & { deleted: boolean })[]
}
/** The draft made from an old version: `left_out` bases were not taken back. */
export interface ConfiguredAgentRestored {
  agent: ConfiguredAgentDetail
  left_out: number
}
export interface ConfiguredAgentDuplicate {
  /** The copy: private, mine. */
  agent: ConfiguredAgentDetail
  /** The bases that I cannot read. */
  left_out: number
  /** No longer allowed. */
  default_model_dropped: boolean
}
/** Administration view (FR-16): metadata only, no description, instructions nor base. */
export interface ConfiguredAgentAdminItem {
  id: string
  name: string
  kind: ConfiguredAgentKind
  /** Null: no owner left. */
  owner: UserRef | null
  scope: ConfiguredAgentScope
  created_at: string
}
export interface ConfiguredAgentOwnerUpdate {
  user_id: string
}
export interface ConfiguredAgentShareAdd {
  email: string
}
/**
 * Body of `POST /api/configured-agents/{id}/stream`: message 1 to 2,000 characters (trimmed), no
 * bases (they come from the agent). `model_id`: a new conversation only. `stopped_answer_ids` and
 * `as_table`: as in `RunRequest`.
 */
export interface ConfiguredRunRequest {
  message: string
  thread_id?: string
  model_id?: string
  stopped_answer_ids?: string[]
  as_table?: boolean
}

/** `app/schemas/usage.py` (spec 038). `choice`: the calls that read what a request asks for. */
export type UsageMode = ChoiceMode | 'configured' | 'choice' | 'photo' | 'guide'
export interface ModeUse {
  mode: UsageMode
  runs: number
  /** Those whose model Forge chose. */
  automatic: number
  cost_usd: number
}
export interface ModelsUse {
  models: string[]
  runs: number
  cost_usd: number
}
export interface OrganizationUsage {
  /** The first day of the month. */
  month: string
  by_mode: ModeUse[]
  by_models: ModelsUse[]
}

/** `app/schemas/spending.py` (spec 013). Amounts are dollars, computed by Forge. */
export type SpendingLimit = 'person' | 'organization' | 'platform'
/** Why a message is refused, or a run stopped; no amount but the person's own (FR-20). */
export interface SpendingRefusal {
  /** The first limit reached. */
  limit: SpendingLimit
  /** First day of the next month (`YYYY-MM-DD`). */
  renews_on: string
  /** A free model is permitted for this agent and these bases. */
  free_model_available: boolean
  /** Approval of an analysis: the most it can still cost, its preparation already paid. */
  needed_usd: number | null
  /** Approval of an analysis, for the person's own limit only: what is left. */
  available_usd: number | null
}
/** My account of the month in the active organization. */
export interface MySpending {
  spent_usd: number
  /** Set aside for what is running. */
  reserved_usd: number
  limit_usd: number
  remaining_usd: number
  renews_on: string
}
/** The three monthly limits, and the body that replaces them: 0 to the cap, in cents. */
export interface SpendingLimits {
  organization_limit_usd: number
  member_limit_usd: number
  guest_limit_usd: number
}
/** Null removes the particular limit; the field is required. */
export interface MemberLimitUpdate {
  limit_usd: number | null
}
export interface PersonSpending {
  user_id: string
  name: string
  role: Role
  /** What is set aside included. */
  spent_usd: number
  /** The limit that applies; current month only. */
  limit: { limit_usd: number; particular: boolean } | null
}
export interface MonthSpending {
  /** First day of the month. */
  month: string
  total_usd: number
  people: PersonSpending[]
  /** The people who left, together. */
  departed_usd: number
}
export interface SpendingOverview {
  limits: SpendingLimits
  /** Set by the operator: no limit goes beyond. */
  organization_cap_usd: number
  current: MonthSpending
  previous: MonthSpending
}

/** `app/schemas/errors.py` */
export interface ExistingDocument {
  id: string
  /** Untrusted (FR-19): plain text only. */
  name: string
}
export interface ErrorBody {
  code: string
  message: string
  /** On `duplicate_content` (spec 004, AC-28): the document already in the base. For an attachment
   *  (spec 017, FR-8), also on `duplicate_name`: the file already in the conversation. */
  existing_document?: ExistingDocument
  /** Spec 006, only when set: a value of a closed list that refines `code` (the reason of a
   *  suspended Drive mount, `drive_mount_suspended`). */
  reason?: string
  /** Spec 006, only when set: whole seconds (>= 0) before the action is allowed again
   *  (`drive_sync_too_soon`). */
  retry_after_seconds?: number
  /** Spec 013, only on `spending_limit_reached`. */
  spending?: SpendingRefusal
  /** Spec 018, only on `invalid_workflow`; `step_index` is absent when no step is wrong. */
  workflow?: { rule: WorkflowRule; step_index?: number }
}

/** `code` of an SSE `error` event (spec 003). */
export type StreamErrorCode =
  | 'model_unavailable'
  | 'agent_error'
  | 'conversation_deleted'
  // Spec 030: the organization was suspended while the answer was being written.
  | 'organization_suspended'

/**
 * `data` of an SSE `step` event of the RAG agent (spec 004, FR-50). Spec 008: `contextualization`
 * comes first on a follow-up question; `rephrasing` starts a second search and a second answer.
 * `query`: the text searched, only when it is not the question as written.
 */
export type RagStep =
  | { name: 'retrieval'; status: 'start'; query?: string }
  | { name: 'retrieval'; status: 'end'; passages: number; documents: number }
  | { name: 'contextualization' | 'rephrasing' | 'calculation' | 'generation' | 'verification' }
/** Spec 026 (FR-10): the step at work came to nothing, and the answer goes on; never why. */
export interface SkippedStep {
  name: RagStep['name']
  status: 'skipped'
}

/** Mirror of `RagFinal` (`app/schemas/agents.py`): `data` of the SSE `final` event. */
export interface RagFinal {
  /** The VERIFIED answer: it always replaces the streamed text (FR-45, AC-60). */
  text: string
  outcome: RagOutcome
  citations: CitedSource[]
  /** The stored answer, to open its citations (FR-49). */
  message_id: string
  /** Spec 008 (FR-4): the text searched for this answer; null when it is the question itself. */
  searched_question: string | null
  /** Spec 013 (FR-13): cut, its maximum length being reached. */
  truncated: boolean
  blocks: GivenBlock[]
  /** Spec 040 (FR-7): another of my bases, where the answer may be; its name is plain text. */
  elsewhere?: NamedBase
  /** Spec 048: what Forge calculated on an attached sheet, cited in the text by its number. */
  calculations?: CalculationRef[]
}

/** Spec 048 (FR-6): no exact calculation could be made. `doubtful`: a number has no source. */
export interface CalculationFailed {
  cause: 'table_too_large' | 'no_table' | 'not_calculable'
  doubtful: boolean
}

/** SSE events of `POST /api/agents/{name}/stream` (docs/architecture.md). */
export type StreamEvent =
  /**
   * `model`: the conversation's model, fixed for its whole life (spec 003, FR-21). `answer_id`
   * (spec 025), for `rag` and the configured agents only: the `message_id` of the answer to come.
   */
  | {
      type: 'metadata'
      thread_id: string
      model: ModelRef
      answer_id?: string
      tool_server?: ToolServerMetadata | null
    }
  | ({ type: 'external_call' } & ExternalCallEvent)
  | ({ type: 'confirmation' } & ConfirmationEvent)
  | { type: 'notice'; code: 'external_tools_unavailable'; reason: 'removed' | 'not_allowed' | 'unreachable' | 'not_connected' }
  | { type: 'token'; text: string }
  /** Of a direct answer, once it is whole (spec 065). */
  | { type: 'blocks'; blocks: GivenBlock[] }
  /** `skipped` (spec 026): it answered with an error, and the assistant goes on. */
  | { type: 'tool'; name: string; status: 'start' | 'end' | 'skipped' }
  /** RAG agent only (spec 004): a step of its fixed run (FR-50). */
  | { type: 'step'; step: RagStep | SkippedStep }
  /** RAG agent only (FR-47): `readable` of the `total` bases of the conversation are searched. */
  | { type: 'notice'; code: 'partial_access'; readable: number; total: number }
  | { type: 'notice'; code: 'attachments_not_ready'; count: number }
  /** Spec 047: `read` of the `total` passages of the files read at once were given. */
  | { type: 'notice'; code: 'attachments_partly_read'; read: number; total: number }
  | ({ type: 'notice'; code: 'calculation_failed' } & CalculationFailed)
  /** RAG agent only (spec 006, FR-43): the Drive documents are left out, and why; at most once. */
  | { type: 'notice'; code: 'drive_excluded'; reason: DriveNotice }
  /** `assistant` only (spec 013): stopped between two calls; the text already sent stays. */
  | { type: 'notice'; code: 'spending_limit_reached'; spending: SpendingRefusal }
  /** `assistant` only (spec 013): cut, its maximum length being reached. */
  | { type: 'notice'; code: 'answer_truncated' }
  /** RAG agent only: the verified answer, its citations and the id of the stored answer. */
  | ({ type: 'final' } & RagFinal)
  /**
   * `code`: `model_unavailable` when the provider failed (FR-26), else `agent_error`; an unknown or
   * missing code is read as `agent_error`. `message` is generic, for developers: the UI shows
   * `messageFor(code)`.
   */
  | { type: 'error'; message: string; code: StreamErrorCode }
  | { type: 'done' }

/** `app/schemas/analyses.py` (spec 012, the Analyst) */
export type AnalysisLimit = 'documents' | 'volume' | 'searches' | 'duration' | 'cost'
/** How a document of the approved plan was read; never why it was not (FR-9). */
export type DocumentReading = 'full' | 'partial' | 'unread'
/** `code` of an SSE `error` event of the Analyst: those of every agent, then its own stops.
 * `spending_limit_reached` (spec 013) comes apart, with its details. */
export type AnalysisErrorCode =
  | StreamErrorCode
  | 'analysis_access_lost'
  | 'analysis_model_not_allowed'
  | 'analysis_stopped'
/** A document of a plan. `name` is untrusted; pages are an estimate (« environ »). */
export interface PlannedDocument {
  document_id: string
  name: string
  pages: number
  planned_pages: number
  /** Only a part of it would be read, announced before the approval (FR-3). */
  partial: boolean
}
/** `data` of the SSE `plan` event (FR-3): what the person approves, or refuses. */
export interface AnalysisPlan {
  analysis_id: string
  understanding: string
  documents: PlannedDocument[]
  /** The model, with the provider that will receive the texts. */
  model: ModelRef
  /** The most the whole analysis can cost, its preparation included. */
  max_cost_usd: number
  /** Limits already reached while preparing. */
  limits: AnalysisLimit[]
  /** The maximum may be reached before the last document. */
  may_stop_early: boolean
  listing_incomplete: boolean
  expires_at: string
}
/** Body of `POST /api/analyses/{id}/approve`: the documents kept, 1 to 20, all of the plan. */
export interface ApproveRequest {
  document_ids: string[]
}
/** `data` of an SSE `step` event of the Analyst (FR-14); the counts for `read` only. */
export type AnalysisProgress =
  | { step: 'understand' | 'search' | 'select' | 'write' | 'verify' }
  | { step: 'read'; documents_read: number; documents_total: number }
export interface DocumentReadingResult {
  document_id: string
  reading: DocumentReading
}
/** `data` of the SSE `final` event of the Analyst: the verified result, or no document at all. */
export interface AnalysisFinal {
  text: string
  outcome: RagOutcome
  citations: CitedSource[]
  message_id: string
  readings: DocumentReadingResult[]
  limits: AnalysisLimit[]
  /** A limit was reached, or a document was not read (FR-9, FR-12). */
  incomplete: boolean
  /** The text itself was cut. */
  truncated: boolean
  blocks: GivenBlock[]
}
type MetadataEvent = Extract<StreamEvent, { type: 'metadata' }>
type NoticeEvent = Extract<StreamEvent, { type: 'notice' }>
/**
 * SSE events of the Analyst, while preparing a plan and while reading. Apart from `StreamEvent`:
 * its `step` and `final` do not have the shape of those of `rag`, and it streams no draft.
 */
export type AnalysisEvent =
  | MetadataEvent
  | NoticeEvent
  /** A folder is mounted on a base of the conversation: fixed, whatever the request (FR-17). */
  | { type: 'notice'; code: 'drive_may_be_missing' }
  | ({ type: 'step' } & AnalysisProgress)
  | ({ type: 'plan' } & AnalysisPlan)
  | ({ type: 'final' } & AnalysisFinal)
  | { type: 'error'; message: string; code: AnalysisErrorCode }
  /** While preparing a plan (spec 013). `spending`: null when unreadable. */
  | {
      type: 'error'
      message: string
      code: 'spending_limit_reached'
      spending: SpendingRefusal | null
    }
  | { type: 'done' }

/** `app/schemas/missions.py` (spec 033). A task is designated by its position, from 0. */
export type MissionStatus =
  | 'asking'
  | 'pending'
  | 'simple'
  | 'impossible'
  | 'refused'
  | 'abandoned'
  | 'running'
  | 'completed'
  | 'interrupted'
  | 'failed'
export type MissionCapability =
  | 'search'
  | 'read'
  | 'table'
  | 'calculate'
  | 'write'
  // Spec 037: what makes something leave Forge.
  | 'web_search'
  | 'web_read'
  // Spec 044: what comes from outside Forge, with my own authorizations.
  | 'mail'
  | 'calendar'
  | 'tool'
/** `avoided`: the result was already there without it (spec 034). */
export type MissionTaskState = 'waiting' | 'running' | 'done' | 'failed' | 'skipped' | 'avoided'
export type MissionLimit = 'documents' | 'volume' | 'duration' | 'cost'
/** Spec 034: what a check found. `not_found` also stands for a right that was lost. */
export type MissionCause =
  | 'not_found'
  | 'no_source'
  | 'wrong_number'
  | 'form'
  | 'not_read'
  | 'task_failed'
  | 'limit'
  | 'language'
  | 'doubt'
  // Spec 035: why nothing was calculated.
  | 'table_too_large'
  | 'no_table'
  | 'not_calculable'
  // Spec 037: refused, not available, or no page that could be read.
  | 'no_web'
  // Spec 044: the mail, the calendar or the tool, refused or not available.
  | 'no_service'
export type MissionEnding = 'complete' | 'incomplete' | 'failed'
/** Something that the result must hold; written by a model: untrusted, plain text only. */
export interface ExpectedItem {
  text: string
  form: 'text' | 'table' | 'list'
}
/** `item`: the position of the expected item; null: the whole result. */
export interface MissionFinding {
  item: number | null
  cause: MissionCause
}
/** Tasks added while it runs, for which items and why; they come after all the others. */
export interface MissionRevision {
  items: number[]
  causes: MissionCause[]
  added: MissionCapability[]
}
/** Why a plan was refused twice: closed list. */
export type MissionProblem =
  | 'unreadable_answer'
  | 'already_asked'
  | 'too_few_tasks'
  | 'too_many_tasks'
  | 'duplicate_task'
  | 'unknown_capability'
  | 'unknown_dependency'
  | 'cycle'
  | 'wrong_input'
  | 'useless_task'
  | 'several_results'
  | 'no_result'
  | 'unknown_knowledge_base'
  | 'unknown_address'
  | 'unknown_tool'
  | 'several_servers'
  | 'wrong_call'
  | 'too_many_documents'
  | 'empty_text'
  | 'wrong_items'
  | 'too_costly'
export type MissionErrorCode =
  | StreamErrorCode
  | 'mission_not_planned'
  | 'mission_access_lost'
  | 'mission_model_not_allowed'
  | 'mission_stopped'
  | 'mission_table_too_large'
  | 'mission_no_table'
  | 'mission_not_calculable'
  | 'mission_no_web'
  | 'mission_no_service'
/** What Forge understood; written by a model: untrusted, plain text only. */
export interface MissionUnderstanding {
  goal: string
  deliverable: string
  constraints: string[]
  assumptions: string[]
  missing: string[]
}
/**
 * `after`: the positions of the tasks whose results it receives. Every text is untrusted. The
 * `instructions` of a « web_search » are the exact words that leave; `addresses`: of a « web_read »,
 * the pages that the person wrote. Of the mail and of the calendar (spec 044): the exact `words`
 * looked for, empty for everything, over `recent_days` or `period`, and how many items at most in
 * `max_documents`; of an external tool, `tool`, and how many calls.
 */
export interface MissionTask {
  name: string
  capability: MissionCapability
  instructions: string
  expected: string
  after: number[]
  knowledge_bases: string[]
  max_documents: number | null
  recent_days: 7 | 30 | 90 | null
  addresses: string[]
  words: string | null
  period: CalendarPeriod | null
  tool: MissionTool | null
  state: MissionTaskState
  /** The one that does it, when the Mission may use several (spec 038). */
  model: ModelRef | null
  /** Done once again, by a stronger model. */
  redone: boolean
}
/**
 * The external tool of a task (spec 044): one for the whole Mission. `calls`: the arguments of each
 * call, whole; empty while they are still to be written, and shown before they leave. Untrusted.
 */
export interface MissionTool {
  server: string
  host: string
  name: string
  kind: ToolKind
  calls: ExternalArgument[][]
}
/** Why a plan does without a service that the request needs (spec 044, FR-2). */
export type ServiceReason =
  | 'mail_disabled'
  | 'mail_not_authorized'
  | 'calendar_disabled'
  | 'calendar_not_authorized'
  | 'tools_unavailable'
  | 'mail_sending_disabled'
  | 'services_confidential'
/**
 * What an approval agrees to: it names `fingerprint`, and is refused once anything changed.
 * `models`: every one that may receive the texts; several when Forge chooses them (spec 038).
 */
export interface MissionOffer {
  fingerprint: string
  /** Empty: a plan on the web alone (spec 037). */
  knowledge_bases: { id: string; name: string }[]
  model: ModelRef
  models: ModelRef[]
  max_documents: number
  max_minutes: number
  max_cost_usd: number
}
/** `offer`: null unless the plan can be approved now, and always in the history. */
export interface MissionView {
  mission_id: string
  status: MissionStatus
  understanding: MissionUnderstanding | null
  questions: string[]
  tasks: MissionTask[]
  not_possible: string[]
  expected_items: ExpectedItem[]
  /** Its result is a presentation (spec 036). */
  slides: boolean
  /** The person wants it in Google Docs or Sheets: a wish, each deposit is confirmed (spec 044). */
  deposit: ResultExportKind | null
  /** It prepares emails (spec 041), at `getMissionEmails` once its result is there. */
  emails: boolean
  /** The services that the plan could not use, or can no longer use. */
  closed: ServiceReason[]
  /** The person wants an assistant: no plan, it is made elsewhere (spec 060). */
  assistant: boolean
  revisions: MissionRevision[]
  /** Where the tasks of the revisions are, in their order. */
  added: MissionTaskState[]
  /** Of a Mission that gave a result. */
  ending: MissionEnding | null
  findings: MissionFinding[]
  offer: MissionOffer | null
  expires_at: string
  /**
   * Launched from a method (spec 039), mine or shared with me: « received », the `instructions` and
   * `expected` of its tasks are empty, but for the words of a web search.
   */
  from_method: MissionOrigin | null
  /** The rhythm that the request says, when it asks for one (spec 063). */
  regular: Rhythm | null
  /** The plan may be done again without me: nothing of it leaves Forge. */
  can_be_regular: boolean
  /** A regular task comes from it, or made it. */
  is_regular: boolean
}
/** At work outside of its page (spec 059). `asks`: it waits for an agreement that no page shows. */
export interface MissionAtWork {
  mission_id: string
  conversation_id: string
  request: string
  asks: boolean
}
/** Ended without its person. `completed`: it gave a result. */
export interface MissionOver {
  mission_id: string
  conversation_id: string
  request: string
  completed: boolean
}
/** A plan to approve, or questions to answer, until `expires_at` (spec 064). */
export interface MissionWaiting {
  mission_id: string
  conversation_id: string
  request: string
  asks_questions: boolean
  expires_at: string
}
/** A run of a workflow that waits for my approval, until `deadline`. */
export interface RunWaiting {
  run_id: string
  workflow_id: string
  name: string
  deadline: string
}
/** `app/schemas/activity.py`: what Forge does, will do and waits for, for me. */
export interface Activity {
  running: MissionAtWork | null
  unseen: MissionOver[]
  waiting: MissionWaiting[]
  runs: RunWaiting[]
  regular: RegularTask[]
}
export type MissionOrigin = 'own' | 'received'
export interface ApproveMission {
  offer: string
  /** The same plan is then done again at these dates (spec 063). */
  regular?: Schedule
}
/** `app/schemas/regular_tasks.py` (spec 063). */
export type Cadence = 'daily' | 'weekdays' | 'weekly' | 'monthly'
/** `weekday`: from 0, Monday, of « weekly » only. `month_day`: of « monthly » only. `at_minute`: of
 * the day, from midnight. */
export interface Rhythm {
  cadence: Cadence
  weekday: number | null
  month_day: number | null
  at_minute: number
}
export interface Schedule extends Rhythm {
  timezone: string
}
/** Why it is paused: « person », or what Forge found before a run. */
export type PauseReason = 'person' | 'unread' | 'bases' | 'rights' | 'model' | 'changed'
/** What doing a Mission again agrees to, each time; `terms` stands for all of it. */
export interface RegularOffer {
  terms: string
  rhythm: Rhythm
  knowledge_bases: string[]
  models: ModelRef[]
  max_cost_usd: number
}
/** `request`: what the person wrote. `next_at`: null while it is paused. */
export interface RegularTask {
  id: string
  request: string
  schedule: Schedule
  status: 'active' | 'paused'
  reason: PauseReason | null
  next_at: string | null
  last_at: string | null
  /** Where its results go; null once that one is gone, until the next time. */
  conversation_id: string | null
  max_cost_usd: number
}
/** The most a preparation can cost, for each usable model. */
export interface PreparationCost {
  model_id: string
  max_cost_usd: number
  /** It prepares when Forge chooses the models (spec 038). */
  automatic: boolean
}
/** `task`: null while preparing. The counts: while a task « Lire » works. */
export interface MissionProgress {
  task: number | null
  state: MissionTaskState
  documents_read: number | null
  documents_total: number | null
  redone: boolean
}
/** `data` of the SSE `final` event of a Mission. */
export interface MissionFinal {
  text: string
  outcome: RagOutcome
  citations: CitedSource[]
  message_id: string
  /** Of each task, those of the revisions last. */
  states: MissionTaskState[]
  ending: MissionEnding
  findings: MissionFinding[]
  readings: { document_id: string; name: string; reading: DocumentReading }[]
  limits: MissionLimit[]
  incomplete: boolean
  truncated: boolean
  blocks: GivenBlock[]
  calculations: CalculationRef[]
  /** Null: the web had no part in it. */
  web: WebUse | null
  /** Null: nothing came from the mail, the calendar nor a tool. */
  outside: OutsideUse | null
  /** Of a plan that wants emails: why there is none; null when they wait (spec 041). */
  no_emails: NoEmails | null
}

/** `app/schemas/emails.py` (spec 041). All that is written in an email is untrusted. */
export type NoEmails =
  | 'confidential'
  | 'closed'
  | 'too_many'
  | 'no_recipient'
  | 'not_written'
  | 'too_soon'
export type EmailState =
  | 'ready'
  | 'removed'
  | 'sending'
  | 'sent'
  | 'refused'
  | 'uncertain'
  | 'not_sent'
export type EmailBatchStatus = 'draft' | 'sending' | 'finished' | 'stopped' | 'expired'
export type EmailBatchReason =
  | 'person'
  | 'uncertain'
  | 'day_limit'
  | 'google_limit'
  | 'not_authorized'
  | 'disabled'
  | 'access_lost'
  | 'unreachable'
  | 'abandoned'
  | 'rule_off'
  | 'rule_suspended'
/** The first two prevent the sending. */
export type EmailFlag =
  | 'forbidden'
  | 'missing'
  | 'outside'
  | 'twice'
  | 'number'
  | 'identical'
  | 'sent_recently'
  | 'odd'
export type EmailAsideReason =
  | 'no_address'
  | 'invalid_address'
  | 'unknown_address'
  | 'ambiguous'
  | 'unsafe_value'
  | 'too_soon'
/** Spec 045: why a rule stopped by itself, and why the emails of a launch all wait for a click. */
export type RuleSuspended =
  | 'numbers'
  | 'refused'
  | 'uncertain'
  | 'table'
  | 'method'
  | 'authorization'
export type RuleHold = 'other_answers' | 'over_limit' | RuleSuspended
/** `n`: its place, from 1. Once the batch is over, only `state` is left. */
export interface PreparedEmail {
  n: number
  state: EmailState
  to: string | null
  origin: 'person' | 'table' | 'document' | null
  subject: string | null
  text: string | null
  flags: EmailFlag[]
}
/**
 * `version`: what is on the screen; each change and the confirmation name it. `sender`: my address,
 * once I authorized the sending. `left`: how many may still leave today. Spec 045: `by_rule`: these
 * leave without a click; `held`: why those of a rule wait; `can_automate`: a rule can be made of
 * them; `also_by_rule`: others of the same Mission left by a rule.
 */
export interface EmailBatch {
  version: number
  status: EmailBatchStatus
  reason: EmailBatchReason | null
  emails: PreparedEmail[]
  aside: { named: string; reason: EmailAsideReason }[]
  set_aside: number
  copy_to_me: boolean
  allowed: boolean
  sender: string | null
  batch_limit: number
  left: number
  expires_at: string
  by_rule: boolean
  held: RuleHold | null
  can_automate: boolean
  also_by_rule: boolean
}
export interface CorrectedEmail {
  to: string
  subject: string
  text: string
}

/** `app/schemas/email_rules.py` (spec 045): my emails that leave without a click. */
export type PlaceKind = 'name' | 'date' | 'number' | 'reference'
export type EveryDays = 7 | 14 | 30
export type EmailRuleStatus = 'active' | 'suspended' | 'ended'
export type RuleEnded =
  | 'person'
  | 'administrator'
  | 'date'
  | 'replaced'
  | 'left'
  | 'guest'
  | 'authorization'
export interface RulePlace {
  name: string
  kind: PlaceKind
}
/** `knowledge_base`: null when I cannot read it any more. */
export interface RuleSource {
  name: string
  knowledge_base: string | null
}
/** What a rule would start from. `most`: emails at once that my organization allows. */
export interface RuleDraft {
  method: string
  subject: string
  text: string
  places: RulePlace[]
  columns: string[]
  recipients: string[]
  sources: RuleSource[]
  steps: string[]
  most: number
  replaces: boolean
}
export interface RuleTerms {
  mission_id: string
  version: number
  subject: string
  text: string
  places: RulePlace[]
  per_sending: number
  per_day: number
  every_days: EveryDays
  days: number
}
export interface RuleEmail {
  to: string
  subject: string
  text: string
}
/** What it would have sent today. `waiting`: for a click; `soon`: written to too recently. */
export interface RuleTrial {
  emails: RuleEmail[]
  waiting: RuleEmail[]
  soon: number
  set_aside: number
  digest: string
}
/** What it says is null, and its lists empty, once it is over. `left`: emails of today. */
export interface EmailRule {
  id: string
  method_id: string
  method: string
  status: EmailRuleStatus
  reason: RuleSuspended | RuleEnded | null
  per_sending: number
  per_day: number
  every_days: EveryDays
  created_at: string
  ends_at: string
  ended_at: string | null
  sent_total: number
  last_sent_at: string | null
  left: number
  subject: string | null
  text: string | null
  recipients: string[]
  sources: RuleSource[]
  steps: string[]
}
export interface EmailRules {
  allowed: boolean
  rules: EmailRule[]
}
/** For an administrator: numbers, never a text, a method nor an address. */
export interface OrganizationRule {
  id: string
  author: string
  status: EmailRuleStatus
  reason: RuleSuspended | RuleEnded | null
  created_at: string
  ends_at: string
  ended_at: string | null
  sent_total: number
  last_sent_at: string | null
}
export interface OrganizationRules {
  allowed: boolean
  rules: OrganizationRule[]
}

/**
 * `app/schemas/outside.py` (spec 044). What a result cites of my mail or of my calendar; `n`: its
 * number, with those of the documents; `item_id`: the same for all that is cited of it. `email` and `event` come with the result itself only: in the
 * history both are null, and the source is read again at Google when it is opened.
 */
export interface OutsideItem {
  n: number
  source: PersonalSource
  item_id: string
  email: ApprovalEmail | null
  event: ApprovalEvent | null
}
/** What an external tool answered; never a document of Forge (FR-12). `cut`: it went on. */
export interface ToolSource {
  n: number
  server: string
  tool: string
  called_at: string
  extract: string
  cut: boolean
}
/** `not_sent`: the calls that were held back. */
export interface OutsideUse {
  items: OutsideItem[]
  tools: ToolSource[]
  not_sent: number
}
export interface OutsideSourceView {
  status: 'available' | 'unavailable'
  email: EmailPassage | null
  event: EventPassage | null
}

/**
 * `app/schemas/web.py` (spec 037). A page cited by a result; `n`: its number between brackets, with
 * those of the documents. Every text comes from the page: untrusted, and its address only opens
 * once the person confirms.
 */
export interface WebSource {
  n: number
  site: string
  title: string
  address: string
  read_at: string
  extract: string
}
/** What left for the web, word for word. `not_sent`: what was kept from leaving. */
export interface WebUse {
  searches: string[]
  sites: string[]
  not_sent: number
  sources: WebSource[]
}
/**
 * What waits for the agreement of the person, `seconds` at most; then the Mission does without: the
 * exact texts that would leave for the web, written from private documents (spec 037), the emails or
 * the events found, before any model reads them, or the calls of an external tool, with all their
 * arguments (spec 044).
 */
export interface MissionSending {
  sending_id: string
  kind: 'search' | 'pages' | 'mail' | 'calendar' | 'calls'
  texts: string[]
  emails: ApprovalEmail[]
  events: ApprovalEvent[]
  tool: MissionTool | null
  seconds: number
}
/**
 * `words`: those that leave instead, of a search only. `kept`: the places of the lines agreed to,
 * from 0, of a list; null: all of them.
 */
export interface AnswerSending {
  sending_id: string
  agreed: boolean
  words: string | null
  kept: number[] | null
}

/**
 * `app/schemas/calculations.py` (spec 035). `n`: a number between brackets in the text, after those
 * of the citations. Every name and every cell comes from a document or a model: untrusted.
 */
export interface CalculationRef {
  n: number
  title: string
  /** Spec 048: a number of the text is in no calculation nor source. */
  doubtful?: boolean
}
/** The result that a calculation belongs to: of a Mission, or an answer of a conversation. */
export type CalculationPlace =
  | { missionId: string }
  | { conversationId: string; messageId: string }
export interface CalculatedRows {
  columns: { name: string; kind: string; unit: string | null }[]
  /** The first ones of `total`, as a person reads them. */
  rows: string[][]
  total: number
  /** Their place in the file, for the rows of a file. */
  lines: number[]
}
export interface CalculationView extends CalculationRef {
  documents: { document_id: string; name: string }[]
  rows_read: number
  steps: { sentence: string; rows: number; notes: string[] }[]
  /** The first ones of `aside_total`. `step`: null when the table was read. */
  aside: {
    step: number | null
    table: string
    line: number
    column: string | null
    written: string
    reason: string
  }[]
  aside_total: number
  /** How many rows are behind none of the result (spec 048). */
  left_out: number
  result: CalculatedRows
  rounding: string | null
}
/** The rows of the files behind one row of a result, table by table. */
export interface CalculationOrigin {
  tables: { table: string; rows: CalculatedRows }[]
}
/** SSE events of a Mission, while it is prepared and while it runs. */
export type MissionEvent =
  | MetadataEvent
  | NoticeEvent
  | { type: 'notice'; code: 'drive_may_be_missing' }
  | ({ type: 'step' } & MissionProgress)
  /** What the preparation gave: a plan, questions, or neither. */
  | { type: 'mission'; mission: MissionView }
  | ({ type: 'revision' } & MissionRevision)
  | ({ type: 'sending' } & MissionSending)
  | { type: 'sending_over'; sending_id: string }
  | ({ type: 'final' } & MissionFinal)
  | { type: 'error'; code: MissionErrorCode; problems: MissionProblem[] }
  | { type: 'error'; code: 'spending_limit_reached'; spending: SpendingRefusal | null }
  | { type: 'done' }

/** `app/schemas/workflows.py` (spec 018). A step is designated by its position, from 0. */
export type WorkflowBlock = 'ask' | 'search' | 'read' | 'write' | 'approve'
export type WorkflowRunStatus =
  | 'running'
  | 'waiting'
  | 'completed'
  | 'empty'
  | 'refused'
  | 'stopped'
  | 'expired'
  | 'failed'
  | 'interrupted'
export type WorkflowEndedReason =
  | 'model_unavailable'
  | 'agent_error'
  | 'access_lost'
  | 'model_not_allowed'
  | 'member_left'
  | 'mail_disabled'
  | 'mail_not_authorized'
  | 'mail_unreachable'
  | 'calendar_disabled'
  | 'calendar_not_authorized'
  | 'calendar_unreachable'
export type WorkflowLimit = Exclude<AnalysisLimit, 'searches'>
/** The rules of FR-5, in the order in which they are checked. */
export type WorkflowRule =
  | 'step_count'
  | 'ask_first'
  | 'search_once'
  | 'read_after_search'
  | 'approve_before_step'
  | 'write_last'
  | 'mail_alone'
  | 'mail_approval'
  | 'calendar_alone'
  | 'calendar_approval'
/** Which rule is broken, and the step to change; null: the number of steps. */
export interface WorkflowRefusal {
  rule: WorkflowRule
  step_index: number | null
}
/** 1 to 200 characters; its answer: 200 at most if `short`, 4,000 if `long`. */
export interface WorkflowQuestion {
  text: string
  kind: 'short' | 'long'
  required: boolean
}
/** The name of a step: 1 to 80 characters. Names, texts and instructions are untrusted. */
interface StepBase {
  name: string
}
export interface AskStep extends StepBase {
  block: 'ask'
  /** 1 to 5. */
  questions: WorkflowQuestion[]
}
export interface SearchStep extends StepBase {
  block: 'search'
  /** Each mode ignores the settings of the other. */
  mode: 'topic' | 'recent' | PersonalSource
  /** By topic: 1 to 300 characters, then the short answers to these questions (positions). */
  text: string
  question_indexes: number[]
  /** By date of addition to the base. */
  recent_days: 7 | 30 | 90
  /** Spec 029: in the calendar only, where it is required. */
  period?: CalendarPeriod | null
  /** 1 to 20. */
  max_documents: number
}
export interface ReadStep extends StepBase {
  block: 'read'
  /** 1 to 4,000 characters. */
  instructions: string
}
export interface WriteStep extends StepBase {
  block: 'write'
  /** 1 to 4,000 characters. */
  instructions: string
}
export interface ApproveStep extends StepBase {
  block: 'approve'
  /** 300 characters at most; empty: none. */
  message: string
}
export type WorkflowStep = AskStep | SearchStep | ReadStep | WriteStep | ApproveStep
/**
 * Body of `POST /api/workflows` and `PUT /api/workflows/{id}`: the whole workflow. Name 1 to 80
 * characters, description 300 at most (trimmed), 0 to 10 distinct bases (none in mail mode). An order of steps that
 * cannot work: 422 `invalid_workflow`. Any other field is refused (422).
 */
export interface WorkflowInput {
  name: string
  description: string
  /** Null: the organization's default. */
  default_model_id: string | null
  knowledge_base_ids: string[]
  steps: WorkflowStep[]
}
/** Spec 021: a model that can write a proposal, and the most one request can cost with it. */
export interface ProposalModel {
  /** With the provider that will receive the need. */
  model: ModelRef
  max_cost_usd: number
}
export interface ProposalOptions {
  models: ProposalModel[]
  /** Null: the organization's default cannot be used, and no other takes its place (FR-4). */
  default_model_id: string | null
}
/** Body of `POST /api/workflow-proposals`: 1 to 4,000 characters, the model and the cost shown. */
export interface ProposalRequest {
  need: string
  model_id: string
  max_cost_usd: number
}
/** The content of a workflow, without base nor model, and why. Every text is untrusted. */
export interface WorkflowProposal {
  outcome: 'proposal'
  name: string
  description: string
  steps: WorkflowStep[]
  /** One per step; null: « Faire valider » that Forge added before « Lire ». */
  why: (string | null)[]
  suited_base: string
  to_check: string[]
  not_done: string[]
}
/** `data` of the SSE `final` event: one of three outcomes. Written by a model: plain text only. */
export type ProposalFinal =
  | WorkflowProposal
  | { outcome: 'precisions'; precisions: string[] }
  | { outcome: 'impossible'; reason: string }
export type ProposalErrorCode =
  | 'proposal_rejected'
  | 'model_unavailable'
  | 'agent_error'
  | 'access_lost'
  | 'model_not_allowed'
  | 'organization_suspended'
/** SSE events of a request for a proposal: nothing is sent before Forge has checked the answer. */
export type ProposalEvent =
  | { type: 'metadata'; model: ModelRef }
  | ({ type: 'final' } & ProposalFinal)
  | { type: 'error'; message: string; code: ProposalErrorCode }
  | { type: 'done' }
/** A run that waits for my approval, until `deadline` (FR-18). */
export interface WaitingRun {
  run_id: string
  step_index: number
  deadline: string
}
/** A workflow I may launch, mine or shared with me (spec 020): never its instructions. */
export interface WorkflowSummary {
  id: string
  /** Everything here is written by users: plain text only. */
  name: string
  description: string
  is_owner: boolean
  /** Null: no owner left. */
  owner_name: string | null
  steps: WorkflowRunStep[]
  questions: WorkflowQuestion[]
  readable_knowledge_bases: number
  total_knowledge_bases: number
  /** Not `bases`: it has none, and reads that source of whoever launches it. */
  source: 'bases' | PersonalSource
  /** Mine. The first to expire first; 3 at most in the whole organization. */
  waiting_runs: WaitingRun[]
  /** Null for anyone but its owner. */
  scope: ConfiguredAgentScope | null
  /** Of a method (spec 039), whose `steps` are here and not above; null for a workflow. */
  method: MethodSummary | null
}
/** What anyone who may launch a method sees of a task: never its instructions. */
export interface MethodStep {
  name: string
  capability: MissionCapability
}
export interface MethodSummary {
  steps: MethodStep[]
  /** The launches by its owner alone, for them only. `average_cost_usd`: null before any. */
  use: { launches: number; complete: number; average_cost_usd: number | null } | null
}
export interface WorkflowKnowledgeBase {
  id: string
  /** Null: I can no longer read this base, but I may unplug it. */
  name: string | null
}
/** The whole workflow, for its owner only. */
export interface WorkflowDetail {
  id: string
  name: string
  description: string
  waiting_runs: WaitingRun[]
  default_model_id: string | null
  knowledge_bases: WorkflowKnowledgeBase[]
  steps: WorkflowStep[]
  shared_with_organization: boolean
  /** By name, in alphabetical order. */
  shares: ConfiguredAgentShare[]
}
/**
 * Body of `PUT /api/workflows/{id}/sharing` (spec 020): with the whole organization, but for its
 * Guests, or not. A person is named as for an agent (`ConfiguredAgentShareAdd`,
 * `ConfiguredAgentOwnerUpdate`).
 */
export interface WorkflowSharingUpdate {
  shared_with_organization: boolean
  /**
   * The owner read all the texts again (spec 039, FR-13): asked for a method that comes from a
   * confidential base, else 409 `method_confirmation_required`.
   */
  read_again?: boolean
}
export interface WorkflowShareAdd extends ConfiguredAgentShareAdd {
  read_again?: boolean
}
/** Administration view (spec 020, FR-14): these five facts, nothing else. */
export interface WorkflowAdminItem {
  id: string
  name: string
  /** Null: no owner left. */
  owner: UserRef | null
  scope: ConfiguredAgentScope
  created_at: string
  /** Spec 039. */
  is_method: boolean
}

// --- Methods (spec 039; `backend/app/schemas/methods.py`) ---
// A Mission that worked, to launch again: a workflow for everything but its content and its launch.
// A variable is written `{{its name}}` in the texts. Every text is untrusted, shown as text.

export type VariableKind = 'text' | 'addresses'
export type MethodRule =
  | 'duplicate_variable'
  | 'unknown_variable'
  | 'unused_variable'
  | 'address_in_text'
  | 'tasks_changed'
  | 'too_many_bases'
  | 'wrong_plan'
/** `problems`: of the rule `wrong_plan` only. */
export interface MethodRefusal {
  rule: MethodRule
  problems: MissionProblem[]
}
/** `addresses`: the pages that a task reads; its name comes from the plan. */
export interface MethodVariable {
  name: string
  question: string
  kind: VariableKind
}
export interface MethodTask {
  name: string
  capability: MissionCapability
  instructions: string
  expected: string
  after: number[]
  /** `name`: null when I can read it no longer. */
  knowledge_bases: { id: string; name: string | null }[]
  max_documents: number | null
  recent_days: 7 | 30 | 90 | null
  words: string | null
  period: CalendarPeriod | null
  /** `calls`: the arguments of each call, a JSON object whose texts alone may change. */
  tool: (Omit<MissionTool, 'calls'> & { calls: string[] }) | null
}
interface WholeMethod {
  goal: string
  deliverable: string
  constraints: string[]
  tasks: MethodTask[]
  expected_items: ExpectedItem[]
  variables: MethodVariable[]
}
/**
 * What a Mission would give. `removed`: how many private details were recognized, each now `[…]` in
 * the texts. `help`: what proposes the variables, and the most that it can cost; null: not possible.
 */
export interface MethodDraft extends WholeMethod {
  removed: number
  help: { model: ModelRef; max_cost_usd: number } | null
}
/** `value`: what it takes the place of in the texts of the draft, word for word. */
export interface ProposedVariable {
  value: string
  name: string
  question: string
}
/** Everything that its owner may change: the tasks in their order. */
export interface MethodTexts {
  name: string
  description: string
  goal: string
  deliverable: string
  constraints: string[]
  tasks: {
    name: string
    instructions: string
    expected: string
    knowledge_base_ids: string[]
    /** Of the mail and of the calendar; null for the others. */
    words: string | null
    /** Of an external tool, as `MethodTask`. */
    calls: string[]
  }[]
  expected_items: ExpectedItem[]
  variables: { name: string; question: string }[]
}
/** The whole method, for its owner only. */
export interface MethodDetail extends WholeMethod {
  id: string
  name: string
  description: string
  /** The Mission that it comes from could read a confidential base. */
  confidential: boolean
  shared_with_organization: boolean
  shares: ConfiguredAgentShare[]
}
/**
 * What stands before a launch: possible only with all the bases of the plan (those that I can read
 * are named, the others counted) and without `missing_capabilities`.
 */
export interface MethodLaunch {
  id: string
  name: string
  description: string
  steps: MethodStep[]
  questions: { text: string; kind: VariableKind }[]
  knowledge_bases: { id: string; name: string }[]
  total_knowledge_bases: number
  /** `emails`: the plan prepares some, and I may not send any (spec 041). */
  missing_capabilities: (MissionCapability | 'emails')[]
  models: UsableModels
}
/** One answer per question. `model_id`: null for the organization's. */
export interface MethodLaunchRequest {
  answers: string[]
  model_id: string | null
}
export type CalendarPeriod =
  | 'today_tomorrow'
  | 'next_7'
  | 'next_30'
  | 'last_7'
  | 'last_30'
  | 'last_90'
/** What the screens of a run show of a step. */
export interface WorkflowRunStep {
  block: WorkflowBlock
  name: string
}
/** Spec 023: the mail search that the person agrees to. */
export interface MailLaunch {
  days: 7 | 30 | 90
  words: string
  question_indexes: number[]
  max_emails: number
  level: Exclude<MailAccessMode, 'off'>
  authorization: MailConnectionStatus
}
/** Spec 029: the same for a search in the calendar. */
export interface CalendarLaunch {
  period: CalendarPeriod
  words: string
  question_indexes: number[]
  max_events: number
  level: Exclude<CalendarAccessMode, 'off'>
  authorization: MailConnectionStatus
}
/** `GET /api/workflows/{id}/launch`: what the person agrees to (FR-9). */
export interface LaunchPreview {
  workflow_id: string
  name: string
  steps: WorkflowRunStep[]
  questions: WorkflowQuestion[]
  /** Those I can read, out of `total_knowledge_bases`; the others are never named (FR-27). */
  knowledge_bases: { id: string; name: string }[]
  total_knowledge_bases: number
  mail: MailLaunch | null
  calendar: CalendarLaunch | null
  max_documents: number
  /** The model, with the provider that will receive the texts. */
  model: ModelRef
  max_cost_usd: number
  /** The documents are read without showing their list first (FR-10). */
  reads_without_approval: boolean
  drive_notice: DriveNotice | null
  /** Sent back with the agreement: 409 `launch_changed` if anything shown has changed. */
  fingerprint: string
}
/** Body of `POST /api/workflows/{id}/runs`: one answer per question, in order ("" for none). */
export interface LaunchRequest {
  model_id: string
  fingerprint: string
  answers: string[]
}
export interface ApprovalDocument {
  document_id: string
  name: string
  /** An estimate (« environ »). */
  pages: number
}
/** Headers are untrusted text; an email ID is opaque and specific to the run. */
export interface ApprovalEmail {
  email_id: string
  sender: string
  subject: string
  date: string
}
export interface EmailSource extends ApprovalEmail {
  n: number
}
export interface EmailPassage {
  sender: string
  subject: string
  date: string
  text: string
}
export interface EmailSourceView {
  status: 'available' | 'unavailable'
  source: EmailPassage | null
}
/**
 * Spec 029: when an event is, as the person's calendar shows it, in its own time zone (`2027-01-04`,
 * `10:00`). `end_date` is its last day, included; both times are null when it lasts whole days.
 */
export interface EventTime {
  start_date: string
  start_time: string | null
  end_date: string
  end_time: string | null
}
/** The title is untrusted text; an event ID is opaque and specific to the run. */
export interface ApprovalEvent extends EventTime {
  event_id: string
  title: string
  private: boolean
}
export interface EventSource extends ApprovalEvent {
  n: number
}
export interface EventPassage extends EventTime {
  title: string
  text: string
}
export interface EventSourceView {
  status: 'available' | 'unavailable'
  source: EventPassage | null
}
/** What waits for my answer, read again with my rights of the moment. */
export interface WorkflowApproval {
  kind: 'documents' | 'text' | 'emails' | 'events'
  /** Of the step, written by a user; empty if none. */
  message: string
  deadline: string
  documents: ApprovalDocument[]
  emails: ApprovalEmail[]
  events: ApprovalEvent[]
  /** Null for a list, and for a text that can no longer be shown (never why). */
  text: string | null
  citations: CitedSource[]
  spent_usd: number
  /** Set aside until the answer, or the deadline (FR-19). */
  reserved_usd: number
  /** The budget may not be enough to read everything. */
  may_stop_early: boolean
  blocks: GivenBlock[]
}
/** `GET /api/workflow-runs/{id}`, and `data` of the SSE `approval` event. */
export interface WorkflowRun {
  run_id: string
  workflow_id: string
  status: WorkflowRunStatus
  ended_reason: WorkflowEndedReason | null
  steps: WorkflowRunStep[]
  step_index: number
  model: ModelRef
  /** Exactly when `status` is `waiting`. */
  approval: WorkflowApproval | null
}
/** Body of `POST /api/workflow-runs/{id}/approve`: for a list, the documents kept, at least one. */
export interface ApprovalRequest {
  step_index: number
  document_ids?: string[]
}
/** `code` of an SSE `error` event of a workflow. */
export type WorkflowErrorCode =
  | StreamErrorCode
  | 'access_lost'
  | 'model_not_allowed'
  | 'run_stopped'
  | 'mail_disabled'
  | 'mail_not_authorized'
  | 'mail_unreachable'
  | 'calendar_disabled'
  | 'calendar_not_authorized'
  | 'calendar_unreachable'
/** `data` of an SSE `step` event of a workflow (FR-15); the counts for `read` only. */
export type WorkflowProgress =
  | { step_index: number; block: 'search' | 'write' }
  | { step_index: number; block: 'read'; documents_read: number; documents_total: number }
export interface WorkflowReading extends DocumentReadingResult {
  /** Untrusted: plain text only. Empty: an email or an event that Google no longer gives. */
  name: string
}
/** `data` of the SSE `final` event of a workflow. It cannot be read again once the page closed. */
export interface WorkflowFinal {
  text: string
  /** `no_documents`: nothing was found, no model was called (FR-25). */
  outcome: RagOutcome
  citations: CitedSource[]
  source: 'bases' | PersonalSource
  email_sources: EmailSource[]
  event_sources: EventSource[]
  readings: WorkflowReading[]
  limits: WorkflowLimit[]
  incomplete: boolean
  /** The text itself was cut. */
  truncated: boolean
  /** The step that failed twice: `text` is then that of an earlier step (FR-24). */
  failed_step: number | null
  /** Of the whole run. */
  cost_usd: number
  blocks: GivenBlock[]
  /**
   * Spec 022 (plan P1): Forge's seal of this result, sent back as is with a sending to Google;
   * `null` when sending is unavailable on this installation.
   */
  seal: string | null
}
/** SSE events of a launch and of an approval (docs/architecture.md). */
export type WorkflowEvent =
  | { type: 'metadata'; run_id: string; steps: WorkflowRunStep[]; model: ModelRef }
  | ({ type: 'step' } & WorkflowProgress)
  | NoticeEvent
  /** The run waits: the stream is over, and the page may be closed. */
  | ({ type: 'approval' } & WorkflowRun & { approval: WorkflowApproval })
  | ({ type: 'final' } & WorkflowFinal)
  | { type: 'error'; message: string; code: WorkflowErrorCode; step_index: number | null }
  | { type: 'done' }

const ANALYSIS_LIMITS: readonly AnalysisLimit[] = [
  'documents',
  'volume',
  'searches',
  'duration',
  'cost',
]
const DOCUMENT_READINGS: readonly DocumentReading[] = ['full', 'partial', 'unread']
const UNCOUNTED_STEPS = ['understand', 'search', 'select', 'write', 'verify'] as const
const STREAM_ERRORS: readonly StreamErrorCode[] = [
  'model_unavailable',
  'agent_error',
  'conversation_deleted',
  'organization_suspended',
]
const ANALYSIS_ERRORS: readonly AnalysisErrorCode[] = [
  'organization_suspended',
  'conversation_deleted',
  'model_unavailable',
  'agent_error',
  'analysis_access_lost',
  'analysis_model_not_allowed',
  'analysis_stopped',
]
const MISSION_STATUSES: readonly MissionStatus[] = [
  'asking',
  'pending',
  'simple',
  'impossible',
  'refused',
  'abandoned',
  'running',
  'completed',
  'interrupted',
  'failed',
]
const MISSION_CAPABILITIES: readonly MissionCapability[] = [
  'search',
  'read',
  'table',
  'calculate',
  'write',
  'web_search',
  'web_read',
  'mail',
  'calendar',
  'tool',
]
const MISSION_TASK_STATES: readonly MissionTaskState[] = [
  'waiting',
  'running',
  'done',
  'failed',
  'skipped',
  'avoided',
]
const MISSION_CAUSES: readonly MissionCause[] = [
  'not_found',
  'no_source',
  'wrong_number',
  'form',
  'not_read',
  'task_failed',
  'limit',
  'language',
  'doubt',
  'table_too_large',
  'no_table',
  'not_calculable',
  'no_web',
  'no_service',
]
const MISSION_ENDINGS: readonly MissionEnding[] = ['complete', 'incomplete', 'failed']
const ITEM_FORMS: readonly ExpectedItem['form'][] = ['text', 'table', 'list']
const MISSION_LIMITS: readonly MissionLimit[] = ['documents', 'volume', 'duration', 'cost']
const MISSION_PROBLEMS: readonly MissionProblem[] = [
  'unreadable_answer',
  'already_asked',
  'too_few_tasks',
  'too_many_tasks',
  'duplicate_task',
  'unknown_capability',
  'unknown_dependency',
  'cycle',
  'wrong_input',
  'useless_task',
  'several_results',
  'no_result',
  'unknown_knowledge_base',
  'unknown_address',
  'unknown_tool',
  'several_servers',
  'wrong_call',
  'too_many_documents',
  'empty_text',
  'wrong_items',
  'too_costly',
]
const MISSION_ERRORS: readonly MissionErrorCode[] = [
  ...STREAM_ERRORS,
  'mission_not_planned',
  'mission_access_lost',
  'mission_model_not_allowed',
  'mission_stopped',
  'mission_table_too_large',
  'mission_no_table',
  'mission_not_calculable',
  'mission_no_web',
  'mission_no_service',
]
const SERVICE_REASONS: readonly ServiceReason[] = [
  'mail_disabled',
  'mail_not_authorized',
  'calendar_disabled',
  'calendar_not_authorized',
  'tools_unavailable',
  'mail_sending_disabled',
  'services_confidential',
]
const NO_EMAILS: readonly NoEmails[] = [
  'confidential',
  'closed',
  'too_many',
  'no_recipient',
  'not_written',
]
const CALENDAR_PERIODS: readonly CalendarPeriod[] = [
  'today_tomorrow',
  'next_7',
  'next_30',
  'last_7',
  'last_30',
  'last_90',
]
const WORKFLOW_BLOCKS: readonly WorkflowBlock[] = ['ask', 'search', 'read', 'write', 'approve']
const WORKFLOW_LIMITS: readonly WorkflowLimit[] = ['documents', 'volume', 'duration', 'cost']
const WORKFLOW_RULES: readonly WorkflowRule[] = [
  'step_count',
  'ask_first',
  'search_once',
  'read_after_search',
  'approve_before_step',
  'write_last',
  'mail_alone',
  'mail_approval',
  'calendar_alone',
  'calendar_approval',
]
const METHOD_RULES: readonly MethodRule[] = [
  'duplicate_variable',
  'unknown_variable',
  'unused_variable',
  'address_in_text',
  'tasks_changed',
  'too_many_bases',
  'wrong_plan',
]
const WORKFLOW_ERRORS: readonly WorkflowErrorCode[] = [
  'organization_suspended',
  'model_unavailable',
  'agent_error',
  'access_lost',
  'model_not_allowed',
  'run_stopped',
  'mail_disabled',
  'mail_not_authorized',
  'mail_unreachable',
  'calendar_disabled',
  'calendar_not_authorized',
  'calendar_unreachable',
]
const PROPOSAL_ERRORS: readonly ProposalErrorCode[] = [
  'organization_suspended',
  'proposal_rejected',
  'model_unavailable',
  'agent_error',
  'access_lost',
  'model_not_allowed',
]
const MODEL_PROVIDERS: readonly ModelProvider[] = ['anthropic', 'google_genai', 'openai', 'ollama']
const RAG_OUTCOMES: readonly RagOutcome[] = [
  'answered', 'not_found', 'no_source', 'no_documents', 'unsourced', 'acted',
]
const DRIVE_NOTICES: readonly DriveNotice[] = [
  'drive_not_connected',
  'drive_reconnect_required',
  'drive_unreachable',
  'drive_unavailable',
  'drive_not_permitted',
]
const SPENDING_LIMITS: readonly SpendingLimit[] = ['person', 'organization', 'platform']
const LOCATION_KINDS: readonly LocationKind[] = ['page', 'slide', 'sheet', 'none']

// --- Errors ----------------------------------------------------------------------------------

/**
 * A refused or failed call. `code` is the backend's `ErrorBody.code`, or one of the client codes:
 * `validation_error` (FastAPI 422), `network_error` (status 0), `http_error` (unexpected body).
 * `message` is for developers only: the UI shows `messageFor(code)` (lib/errors.ts, FR-47).
 * `existingDocument`: the document a refused upload duplicates (`duplicate_content`, AC-28; also
 * `duplicate_name` for an attachment, spec 017), read from `ErrorBody.existing_document`; null for
 * any other error. `reason` (a value of a closed list)
 * and `retryAfterSeconds` refine a Drive refusal (spec 006); null when absent or malformed.
 * `spending` (spec 013): the limit reached, on `spending_limit_reached` only. `workflow` (spec
 * 018): the rule broken and the step to change, on `invalid_workflow` only. `method` (spec 039): the
 * same, on `invalid_method`.
 */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly existingDocument: ExistingDocument | null
  readonly reason: string | null
  readonly retryAfterSeconds: number | null
  readonly spending: SpendingRefusal | null
  readonly workflow: WorkflowRefusal | null
  readonly method: MethodRefusal | null
  readonly attachmentVolume: AttachmentVolume | null
  /** Spec 030, only on `organization_suspended`: when the organization is erased. */
  readonly deletionDueAt: string | null
  /** Spec 036, only on `presentation_too_long`: how many there would be. */
  readonly slides: number | null

  constructor(
    status: number,
    code: string,
    message: string,
    details: {
      existingDocument?: ExistingDocument | null
      reason?: string | null
      retryAfterSeconds?: number | null
      spending?: SpendingRefusal | null
      workflow?: WorkflowRefusal | null
      method?: MethodRefusal | null
      attachmentVolume?: AttachmentVolume | null
      deletionDueAt?: string | null
      slides?: number | null
    } = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.existingDocument = details.existingDocument ?? null
    this.reason = details.reason ?? null
    this.retryAfterSeconds = details.retryAfterSeconds ?? null
    this.spending = details.spending ?? null
    this.workflow = details.workflow ?? null
    this.method = details.method ?? null
    this.attachmentVolume = details.attachmentVolume ?? null
    this.deletionDueAt = details.deletionDueAt ?? null
    this.slides = details.slides ?? null
  }
}

// --- Request helper --------------------------------------------------------------------------

const BASE = '/api'
export const LOGIN_URL = `${BASE}/auth/login`
/** Fixed address of Forge that redirects to Google's consent page (spec 006): the interface never
 * navigates to an address given by an answer. */
export const DRIVE_AUTHORIZE_URL = `${BASE}/drive/authorize`
/** The same for the authorization to send a result to Google (spec 022), opened in a window apart. */
export const DRIVE_EXPORT_AUTHORIZE_URL = `${BASE}/drive/export-authorize`
export const MAIL_AUTHORIZE_URL = `${BASE}/drive/mail-authorize`
export const CALENDAR_AUTHORIZE_URL = `${BASE}/drive/calendar-authorize`
export const MAIL_SENDING_AUTHORIZE_URL = `${BASE}/drive/mail-sending-authorize`

let csrfToken: string | null = null
let onUnauthenticated: (() => void) | null = null
let onOrganizationSuspended: (() => void) | null = null

/** Token returned by `GET /api/auth/session`; kept in memory only. `null` clears it. */
export function setCsrfToken(token: string | null): void {
  csrfToken = token
}

/** Called on every 401 (session expired or revoked); `null` removes the handler. */
export function setOnUnauthenticated(handler: (() => void) | null): void {
  onUnauthenticated = handler
}

/** Called when any answer, or the end of a stream, says that the organization is suspended. */
export function setOnOrganizationSuspended(handler: (() => void) | null): void {
  onOrganizationSuspended = handler
}

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

interface RequestOptions {
  method?: Method
  orgId?: string
  /** A JSON body. */
  body?: unknown
  /** A raw body (an uploaded file), sent as is with `Content-Type: application/octet-stream`. */
  file?: Blob
  /** More headers (never `Content-Type`, `X-CSRF-Token` nor `X-Organization-Id`). */
  headers?: Record<string, string>
  /** An array is repeated (`?k=a&k=b`); `undefined` is left out. */
  query?: Record<string, string | number | readonly string[] | undefined>
  signal?: AbortSignal
  cache?: RequestCache
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isAbort(error: unknown): boolean {
  return isObject(error) && error.name === 'AbortError'
}

function toExistingDocument(value: unknown): ExistingDocument | null {
  if (!isObject(value)) return null
  const { id: documentId, name } = value
  return typeof documentId === 'string' && typeof name === 'string'
    ? { id: documentId, name }
    : null
}

/** A date of the contract (`YYYY-MM-DD`). */
function isDay(value: unknown): value is string {
  return (
    typeof value === 'string' &&
    /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    !Number.isNaN(Date.parse(value))
  )
}

/** An amount in dollars, null when absent; undefined when malformed. */
function toAmount(value: unknown): number | null | undefined {
  if (value === undefined || value === null) return null
  return typeof value === 'number' && value >= 0 ? value : undefined
}

/** Mirror of `SpendingRefusal` and of its rule, without any other field; null when malformed. */
function toSpendingRefusal(value: unknown): SpendingRefusal | null {
  if (!isObject(value)) return null
  const { renews_on, free_model_available } = value
  const limit = SPENDING_LIMITS.find((known) => known === value.limit)
  const needed = toAmount(value.needed_usd)
  const available = toAmount(value.available_usd)
  if (limit === undefined || !isDay(renews_on) || typeof free_model_available !== 'boolean') {
    return null
  }
  if (needed === undefined || available === undefined) return null
  if (available !== null && limit !== 'person') return null
  return { limit, renews_on, free_model_available, needed_usd: needed, available_usd: available }
}

/** Mirror of `WorkflowRefusal`, without any other field; null when malformed. */
function toWorkflowRefusal(value: unknown): WorkflowRefusal | null {
  if (!isObject(value)) return null
  const rule = WORKFLOW_RULES.find((known) => known === value.rule)
  const stepIndex = value.step_index ?? null
  if (rule === undefined || (stepIndex !== null && !isCount(stepIndex))) return null
  return { rule, step_index: stepIndex }
}

/** Mirror of `MethodRefusal`; a problem that is not known is left out. */
function toMethodRefusal(value: unknown): MethodRefusal | null {
  if (!isObject(value)) return null
  const rule = METHOD_RULES.find((known) => known === value.rule)
  if (rule === undefined) return null
  const given: readonly unknown[] = Array.isArray(value.problems) ? value.problems : []
  return { rule, problems: MISSION_PROBLEMS.filter((known) => given.includes(known)) }
}

const ORGANIZATION_SUSPENDED = 'organization_suspended'

export async function toApiError(res: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    body = await res.json()
  } catch {
    // Not JSON (proxy error page, empty body): handled below.
  }
  if (isObject(body) && typeof body.code === 'string') {
    const message = typeof body.message === 'string' ? body.message : ''
    const { reason, retry_after_seconds: retryAfter, deletion_due_at: dueAt } = body
    return new ApiError(res.status, body.code, message, {
      existingDocument:
        body.code === 'duplicate_content' || body.code === 'duplicate_name'
          ? toExistingDocument(body.existing_document)
          : null,
      reason: typeof reason === 'string' ? reason : null,
      retryAfterSeconds: isCount(retryAfter) ? retryAfter : null,
      spending: body.code === 'spending_limit_reached' ? toSpendingRefusal(body.spending) : null,
      workflow: body.code === 'invalid_workflow' ? toWorkflowRefusal(body.workflow) : null,
      method: body.code === 'invalid_method' ? toMethodRefusal(body.method) : null,
      attachmentVolume: body.code === 'attachment_quota_full' && isCount(body.used_bytes) && isCount(body.limit_bytes, 1)
        ? { used_bytes: body.used_bytes, limit_bytes: body.limit_bytes } : null,
      deletionDueAt:
        body.code === ORGANIZATION_SUSPENDED && typeof dueAt === 'string' ? dueAt : null,
      slides: body.code === 'presentation_too_long' && isCount(body.slides) ? body.slides : null,
    })
  }
  if (res.status === 422) return new ApiError(422, 'validation_error', 'Validation error.')
  return new ApiError(res.status, 'http_error', `HTTP ${res.status}`)
}

async function request(path: string, options: RequestOptions = {}): Promise<Response> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = { ...options.headers }
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (options.file !== undefined) headers['Content-Type'] = 'application/octet-stream'
  if (method !== 'GET' && csrfToken !== null) headers['X-CSRF-Token'] = csrfToken
  if (options.orgId !== undefined) headers['X-Organization-Id'] = options.orgId

  let url = `${BASE}${path}`
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value === undefined) continue
    if (typeof value === 'object') for (const item of value) query.append(key, item)
    else query.set(key, String(value))
  }
  if (query.size > 0) url += `?${query.toString()}`

  let res: Response
  try {
    res = await fetch(url, {
      method,
      headers,
      body: options.file ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
      credentials: 'same-origin',
      signal: options.signal,
      cache: options.cache,
    })
  } catch (error) {
    if (isAbort(error)) throw error
    throw new ApiError(0, 'network_error', 'Network error.')
  }
  if (res.status === 401) onUnauthenticated?.()
  if (!res.ok) {
    const error = await toApiError(res)
    if (error.code === ORGANIZATION_SUSPENDED) onOrganizationSuspended?.()
    throw error
  }
  return res
}

async function requestJson<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const res = await request(path, options)
  return (await res.json()) as T
}

async function requestVoid(path: string, options: RequestOptions = {}): Promise<void> {
  await request(path, options)
}

const id = encodeURIComponent

// --- Session ---------------------------------------------------------------------------------

export function getSession(): Promise<SessionInfo> {
  return requestJson('/auth/session')
}

export function logout(): Promise<void> {
  return requestVoid('/auth/logout', { method: 'POST' })
}

// --- My organizations and invitations (no active organization) -------------------------------

export function listMyOrganizations(): Promise<OrganizationSummary[]> {
  return requestJson('/organizations')
}

export function createOrganization(name: string): Promise<OrganizationSummary> {
  return requestJson('/organizations', { method: 'POST', body: { name } })
}

export function listMyInvitations(): Promise<MyInvitation[]> {
  return requestJson('/invitations/mine')
}

export function acceptInvitation(invitationId: string): Promise<OrganizationSummary> {
  return requestJson(`/invitations/${id(invitationId)}/accept`, { method: 'POST' })
}

export function declineInvitation(invitationId: string): Promise<void> {
  return requestVoid(`/invitations/${id(invitationId)}/decline`, { method: 'POST' })
}

// --- Active organization (X-Organization-Id) -------------------------------------------------

export function getActiveOrganization(orgId: string): Promise<ActiveOrganization> {
  return requestJson('/organization', { orgId })
}

export function renameOrganization(orgId: string, name: string): Promise<ActiveOrganization> {
  return requestJson('/organization', { method: 'PATCH', orgId, body: { name } })
}

export function leaveOrganization(orgId: string): Promise<void> {
  return requestVoid('/organization/leave', { method: 'POST', orgId })
}

/** Spec 030 (FR-2): the date and the three numbers shown before a deletion is confirmed. */
export function previewOrganizationDeletion(orgId: string): Promise<DeletionPreview> {
  return requestJson('/organization/deletion', { orgId })
}

/** `name`: as it is written, compared by the server. The organization is suspended at once. */
export function scheduleOrganizationDeletion(
  orgId: string,
  name: string,
): Promise<OrganizationDeletion> {
  return requestJson('/organization/deletion', { method: 'POST', orgId, body: { name } })
}

export function cancelOrganizationDeletion(orgId: string): Promise<void> {
  return requestVoid('/organization/deletion', { method: 'DELETE', orgId })
}

export function listMembers(orgId: string): Promise<Member[]> {
  return requestJson('/organization/members', { orgId })
}

export function changeMemberRole(orgId: string, userId: string, role: Role): Promise<Member> {
  return requestJson(`/organization/members/${id(userId)}`, {
    method: 'PATCH',
    orgId,
    body: { role },
  })
}

export function removeMember(orgId: string, userId: string): Promise<void> {
  return requestVoid(`/organization/members/${id(userId)}`, { method: 'DELETE', orgId })
}

export function listInvitations(orgId: string): Promise<Invitation[]> {
  return requestJson('/organization/invitations', { orgId })
}

export function createInvitation(orgId: string, email: string, role: Role): Promise<Invitation> {
  return requestJson('/organization/invitations', {
    method: 'POST',
    orgId,
    body: { email, role },
  })
}

export function revokeInvitation(orgId: string, invitationId: string): Promise<void> {
  return requestVoid(`/organization/invitations/${id(invitationId)}`, {
    method: 'DELETE',
    orgId,
  })
}

export function listAuditEvents(orgId: string, beforeId?: number): Promise<AuditPage> {
  return requestJson('/organization/audit', { orgId, query: { before_id: beforeId } })
}

// --- Spending of the active organization (spec 013) ------------------------------------------

/** My own account of the month (`spending:read_own`): nothing about anyone else. */
export function getMySpending(orgId: string): Promise<MySpending> {
  return requestJson('/organization/spending/me', { orgId })
}

/** The limits, the total and each person, for two months (`spending:manage`). */
export function getSpending(orgId: string): Promise<SpendingOverview> {
  return requestJson('/organization/spending', { orgId })
}

/** The month by mode and by models, without any person (spec 038, `spending:manage`). */
export function getOrganizationUsage(orgId: string): Promise<OrganizationUsage> {
  return requestJson('/organization/usage', { orgId })
}

/**
 * Replaces the three limits together (`spending:manage`). 422 `limit_above_platform_cap` when one
 * of them is above `organization_cap_usd`, even one that does not change: nothing changes then.
 */
export function updateSpendingLimits(
  orgId: string,
  limits: SpendingLimits,
): Promise<SpendingOverview> {
  return requestJson('/organization/spending/limits', { method: 'PUT', orgId, body: limits })
}

/**
 * The particular limit of a person (`spending:manage`): null takes it away, 0 leaves the free
 * models only. 404 `not_found` for anyone who is not a member, 422 `limit_above_platform_cap`.
 */
export function setMemberSpendingLimit(
  orgId: string,
  userId: string,
  limitUsd: number | null,
): Promise<void> {
  const body: MemberLimitUpdate = { limit_usd: limitUsd }
  return requestVoid(`/organization/members/${id(userId)}/spending-limit`, {
    method: 'PUT',
    orgId,
    body,
  })
}

// --- Model rules of the active organization (spec 003) ---------------------------------------

/** The whole catalog with the organization's rules and the providers' state (`models:read`). */
export function getOrganizationModels(orgId: string): Promise<OrganizationModels> {
  return requestJson('/organization/models', { orgId })
}

/**
 * Replaces the rules in ONE operation (`models:manage`): the full list of allowed models, the
 * default among them and the models permitted for confidential bases (among the allowed ones).
 * 409 `model_not_available` when an added model (or a new default) is not available; 422 when
 * the invariants are broken.
 */
export function updateOrganizationModels(
  orgId: string,
  allowedModelIds: string[],
  defaultModelId: string,
  confidentialModelIds: string[],
  ranks: ModelRanks,
): Promise<OrganizationModels> {
  const body: OrganizationModelsUpdate = {
    allowed_model_ids: allowedModelIds,
    default_model_id: defaultModelId,
    confidential_model_ids: confidentialModelIds,
    ranks,
  }
  return requestJson('/organization/models', { method: 'PUT', orgId, body })
}

// --- Agents (spec 000, in the active organization: `agents:use`) -----------------------------

/** A yes or no of a query; undefined is not sent. */
function queryFlag(value: boolean | undefined): string | undefined {
  return value === undefined ? undefined : String(value)
}

export function listAgents(orgId: string): Promise<AgentInfo[]> {
  return requestJson('/agents', { orgId })
}

/**
 * The models usable for `agent` in the active organization (allowed, available, compatible).
 * `knowledgeBaseIds` (spec 004): the bases of a new RAG conversation, repeated in the query
 * (required for `rag`: 422 `knowledge_bases_required`; refused for any other agent: 422
 * `knowledge_bases_not_supported`); the first unreadable base refuses the whole list (404, 403).
 * `confidentialAttachment` (spec 017): given when a file starts the conversation with `rag`, true
 * if it is confidential; no base is then required.
 */
export function listUsableModels(
  orgId: string,
  agent: string,
  knowledgeBaseIds?: readonly string[],
  toolServerId?: string,
  confidentialAttachment?: boolean,
): Promise<UsableModels> {
  return requestJson(`/agents/${id(agent)}/models`, {
    orgId,
    query: {
      knowledge_base_ids: knowledgeBaseIds,
      tool_server_id: toolServerId,
      confidential_attachment: queryFlag(confidentialAttachment),
    },
  })
}

function toModelRef(value: unknown): ModelRef | null {
  if (!isObject(value)) return null
  const { id: modelId, display_name: displayName, provider } = value
  if (typeof modelId !== 'string' || typeof displayName !== 'string') return null
  const known = MODEL_PROVIDERS.find((p) => p === provider)
  return known === undefined ? null : { id: modelId, display_name: displayName, provider: known }
}

/** An integer >= `min` (a count or a number of the contract). */
function isCount(value: unknown, min = 0): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= min
}

const RAG_STEPS: readonly RagStep['name'][] = [
  'contextualization',
  'retrieval',
  'calculation',
  'generation',
  'verification',
  'rephrasing',
]

/** The step of a `step` event, rebuilt without any other field; null when malformed. */
function toRagStep(payload: Record<string, unknown>): RagStep | SkippedStep | null {
  const { status, passages, documents, query } = payload
  const name = RAG_STEPS.find((known) => known === payload.name)
  if (name === undefined) return null
  if (status === 'skipped') return { name, status }
  if (name !== 'retrieval') return { name }
  if (status === 'start') {
    if (query === undefined) return { name, status }
    return typeof query === 'string' ? { name, status, query } : null
  }
  // Every document found has at least one of the passages.
  return status === 'end' && isCount(passages) && isCount(documents) && documents <= passages
    ? { name, status, passages, documents }
    : null
}

/** Mirror of `PassageAddress` and of its rule: both pages or none, from 1, in order. */
function toPassageAddress(value: unknown): PassageAddress | null {
  if (!isObject(value)) return null
  const { location_kind: kind, page_start: start, page_end: end, heading_path: path } = value
  const locationKind = LOCATION_KINDS.find((k) => k === kind)
  if (locationKind === undefined) return null
  if (!Array.isArray(path) || !path.every((title) => typeof title === 'string')) return null
  const address = { location_kind: locationKind, heading_path: path.map(String) }
  if (start === null && end === null) return { ...address, page_start: null, page_end: null }
  return isCount(start, 1) && isCount(end, start)
    ? { ...address, page_start: start, page_end: end }
    : null
}

/** Mirror of `CitedSource`, rebuilt without any other field; null when malformed. */
function toCitedSource(value: unknown): CitedSource | null {
  if (!isObject(value)) return null
  const { n, chunk_id, document_id, document_name, knowledge_base_id } = value
  const knowledge_base_name = value.knowledge_base_name ?? null
  const attachment = value.attachment ?? false
  const address = toPassageAddress(value.address)
  if (
    !isCount(n, 1) ||
    typeof chunk_id !== 'string' ||
    typeof document_id !== 'string' ||
    typeof document_name !== 'string' ||
    typeof attachment !== 'boolean' ||
    (attachment ? knowledge_base_id !== null || knowledge_base_name !== null : typeof knowledge_base_id !== 'string') ||
    (knowledge_base_name !== null && typeof knowledge_base_name !== 'string') ||
    address === null
  ) {
    return null
  }
  const drivePath = toDrivePath(value.drive_path)
  const origin = toOrigin(value.origin)
  if (drivePath === undefined || origin === undefined) return null
  return {
    n,
    chunk_id,
    document_id,
    document_name,
    knowledge_base_id: knowledge_base_id as string | null,
    // Kept as it came, `false` included: a workflow result is sent back as Forge sealed it.
    ...(value.attachment === undefined ? {} : { attachment }),
    knowledge_base_name,
    address,
    drive_path: drivePath,
    ...(value.origin === undefined ? {} : { origin }),
  }
}

/** Null for a file that somebody attached; undefined when malformed. */
function toOrigin(value: unknown): Origin | null | undefined {
  if (value === undefined || value === null) return null
  if (!isObject(value)) return undefined
  if (value.source === 'database') return toDataOrigin(value)
  return value.source === 'google_drive' ? toDriveOrigin(value) : toPublicOrigin(value)
}

function toDriveOrigin(value: Record<string, unknown>): DriveOrigin | undefined {
  const { file_id, name, version, modified_at, taken_at } = value
  if (
    typeof file_id !== 'string' ||
    typeof name !== 'string' ||
    typeof taken_at !== 'string' ||
    (version !== null && typeof version !== 'string') ||
    (modified_at !== null && typeof modified_at !== 'string')
  ) {
    return undefined
  }
  return { source: 'google_drive', file_id, name, version, modified_at, taken_at }
}

function toDataOrigin(value: Record<string, unknown>): DataOrigin | undefined {
  const { kind, source_id, name, table, request, rows, taken_at } = value
  if (
    (kind !== 'postgresql' && kind !== 'supabase') ||
    typeof source_id !== 'string' ||
    typeof name !== 'string' ||
    typeof table !== 'string' ||
    typeof taken_at !== 'string' ||
    !isCount(rows) ||
    !isObject(request) ||
    typeof request.table_id !== 'string' ||
    !Array.isArray(request.filters) ||
    (request.summary !== null && !isObject(request.summary))
  ) {
    return undefined
  }
  // Written by Forge, as its own schema has it; only sent back, never interpreted here.
  return { source: 'database', kind, source_id, name, table, request: request as unknown as DataRequest, rows, taken_at }
}

function toPublicOrigin(value: Record<string, unknown>): PublicOrigin | undefined {
  const { source, publisher, dataset, address, updated_at, license, taken_at } = value
  const { dataset_id = null, file_id = null } = value
  const isText = (one: unknown): one is string | null => one === null || typeof one === 'string'
  if (
    source !== 'data.gouv.fr' ||
    typeof dataset !== 'string' ||
    typeof taken_at !== 'string' ||
    !isText(publisher) ||
    !isText(address) ||
    !isText(updated_at) ||
    !isText(license) ||
    !isText(dataset_id) ||
    !isText(file_id) ||
    (address !== null && !address.startsWith(PUBLIC_DATA_SITE))
  ) {
    return undefined
  }
  return { source, publisher, dataset, address, updated_at, license, taken_at, dataset_id, file_id }
}

/** A Drive path, null (or absent) for an uploaded document; undefined when malformed. */
function toDrivePath(value: unknown): string[] | null | undefined {
  if (value === undefined || value === null) return null
  if (!Array.isArray(value) || !value.every((name) => typeof name === 'string')) return undefined
  return value.map(String)
}

const CHART_VIEWS: readonly ChartView[] = ['curve', 'bars', 'indicators']
/** As the server writes a value: never `1e9`. */
const EXACT_NUMBER = /^-?\d{1,15}(?:\.\d{1,15})?$/
const MAX_BLOCKS = 10

const toIndex = (value: unknown): number | null => (isCount(value) ? value : null)

function toChartCell(value: unknown): ChartCell | null {
  if (!isObject(value) || !isCount(value.row)) return null
  const { row, text, value: number } = value
  if (text === null && number === null) return { row, text, value: number }
  if (typeof text !== 'string' || typeof number !== 'string') return null
  return EXACT_NUMBER.test(number) ? { row, text, value: number } : null
}

function toChartColumn(value: unknown): ChartColumn | null {
  if (!isObject(value) || !isCount(value.column, 1)) return null
  const sources = toList(value.sources, (n) => (isCount(n, 1) ? n : null))
  const cells = toList(value.cells, toChartCell)
  return sources === null || cells === null ? null : { column: value.column, sources, cells }
}

function toChart(value: unknown): Chart | null {
  if (!isObject(value)) return null
  const views = toList(value.views, (view) => CHART_VIEWS.find((known) => known === view) ?? null)
  const columns = toList(value.columns, toChartColumn)
  return views === null || columns === null ? null : { views, columns }
}

function toChartDay(value: unknown): ChartDay | null {
  if (!isObject(value) || !isCount(value.row)) return null
  const { row, text, day } = value
  if (typeof text !== 'string' || typeof day !== 'string') return null
  return /^\d{4}-\d\d-\d\d$/.test(day) && !Number.isNaN(Date.parse(day)) ? { row, text, day } : null
}

function toChartBlock(value: Record<string, unknown>, line: number): ChartBlock | null {
  const { version, id: blockId, kind, state, rows, columns, too_large } = value
  if (version !== 1 || kind !== 'chart' || typeof blockId !== 'string') return null
  if (state !== 'ready' && state !== 'impossible') return null
  const origin = value.origin ?? 'sources'
  if (origin !== 'sources' && origin !== 'message' && origin !== 'answer') return null
  if (!isCount(rows) || !isCount(columns, 1) || typeof too_large !== 'boolean') return null
  const charts = toList(value.charts, toChart)
  const days = value.days === null ? null : toList(value.days, toChartDay)
  const left_out = toList(value.left_out, toIndex)
  const not_found = toList(value.not_found, toIndex)
  if (charts === null || left_out === null || not_found === null) return null
  if (days === null && value.days !== null) return null
  return {
    version,
    id: blockId,
    kind,
    state,
    origin,
    line,
    rows,
    columns,
    charts,
    days,
    left_out,
    not_found,
    too_large,
  }
}

const MAX_GALLERY_ITEMS = 8
const THUMBNAIL_MAX_SIDE = 320
const UUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

function toGalleryItem(value: unknown): GalleryBlock['items'][number] | null {
  if (!isObject(value) || !isCount(value.n, 1) || !isObject(value.image)) return null
  const { id: previewId, width, height } = value.image
  if (typeof previewId !== 'string' || !UUID.test(previewId)) return null
  if (!isCount(width, 1) || !isCount(height, 1)) return null
  if (Math.max(width, height) > THUMBNAIL_MAX_SIDE) return null
  return { n: value.n, image: { id: previewId, width, height } }
}

function toGallery(value: Record<string, unknown>): GalleryBlock | null {
  const items = toList(value.items, toGalleryItem)
  if (value.version !== 1 || items === null || !isCount(value.more)) return null
  if (items.length < 1 || items.length > MAX_GALLERY_ITEMS) return null
  return { version: 1, id: 'gallery', kind: 'gallery', items, more: value.more }
}

/**
 * The blocks of an answer. Never null: one that is malformed must not take the answer with it
 * (FR-21). It stays as invalid if its line is known, to say so there. Whether a block goes with its
 * table is checked by `answer/chartOf.ts`. A gallery that cannot be read is left out.
 */
function toAnswerBlocks(value: unknown): GivenBlock[] {
  if (!Array.isArray(value)) return []
  const isGallery = (block: unknown) => isObject(block) && block.kind === 'gallery'
  const last: unknown = value.at(-1)
  const gallery = isObject(last) && isGallery(last) ? toGallery(last) : null
  const charts = value.filter((block) => !isGallery(block)).slice(0, MAX_BLOCKS)
  const drawn = charts.flatMap((block: unknown): AnswerBlock[] => {
    if (!isObject(block) || !isCount(block.line, 1)) return []
    return [toChartBlock(block, block.line) ?? { state: 'invalid', line: block.line }]
  })
  return gallery === null ? drawn : [...drawn, gallery]
}

/** Mirror of `RagFinal`: a single malformed citation makes the whole event malformed. */
function toRagFinal(payload: Record<string, unknown>): RagFinal | null {
  const { text, outcome, citations, message_id: messageId } = payload
  const known = RAG_OUTCOMES.find((o) => o === outcome)
  if (typeof text !== 'string' || known === undefined || typeof messageId !== 'string') return null
  if (!Array.isArray(citations)) return null
  const searched = payload.searched_question ?? null
  if (searched !== null && typeof searched !== 'string') return null
  const truncated = payload.truncated ?? false
  if (typeof truncated !== 'boolean') return null
  const read = citations.map(toCitedSource)
  const valid = read.filter((c): c is CitedSource => c !== null)
  const { elsewhere } = payload
  const calculations = toList(payload.calculations ?? [], toCalculationRef)
  if (calculations === null) return null
  return valid.length === read.length
    ? {
        ...(isNamedBase(elsewhere) ? { elsewhere } : {}),
        ...(calculations.length > 0 ? { calculations } : {}),
        text,
        outcome: known,
        citations: valid,
        message_id: messageId,
        searched_question: searched,
        truncated,
        blocks: toAnswerBlocks(payload.blocks),
      }
    : null
}

function isNamedBase(value: unknown): value is NamedBase {
  return isObject(value) && typeof value.id === 'string' && typeof value.name === 'string'
}

/** The JSON object of an event, or null when it is anything else. */
function toPayload(data: string): Record<string, unknown> | null {
  try {
    const payload: unknown = JSON.parse(data)
    return isObject(payload) && !Array.isArray(payload) ? payload : null
  } catch {
    return null
  }
}

function toMetadata(payload: Record<string, unknown>): MetadataEvent | null {
  const model = toModelRef(payload.model)
  const { thread_id, answer_id } = payload
  if (typeof thread_id !== 'string' || model === null) return null
  const metadata: MetadataEvent = { type: 'metadata', thread_id, model }
  if (typeof answer_id === 'string') metadata.answer_id = answer_id
  const server = payload.tool_server
  if (server === null) metadata.tool_server = null
  else if (
    isObject(server) && typeof server.id === 'string' &&
    typeof server.name === 'string' && typeof server.host === 'string'
  ) {
    metadata.tool_server = { id: server.id, name: server.name, host: server.host }
  }
  return metadata
}

const CALCULATION_FAILURES: readonly CalculationFailed['cause'][] = [
  'table_too_large',
  'no_table',
  'not_calculable',
]

function toNotice(payload: Record<string, unknown>): NoticeEvent | null {
  const { code, readable, total, reason } = payload
  if (code === 'attachments_not_ready') {
    return isCount(payload.count, 1) ? { type: 'notice', code, count: payload.count } : null
  }
  if (code === 'attachments_partly_read') {
    const { read } = payload
    return isCount(read) && isCount(total, 1) && read < total
      ? { type: 'notice', code, read, total } : null
  }
  if (code === 'calculation_failed') {
    const cause = CALCULATION_FAILURES.find((known) => known === payload.cause)
    return cause === undefined
      ? null : { type: 'notice', code, cause, doubtful: payload.doubtful === true }
  }
  if (code === 'external_tools_unavailable') {
    return reason === 'removed' || reason === 'not_allowed' || reason === 'unreachable' || reason === 'not_connected'
      ? { type: 'notice', code, reason } : null
  }
  if (code === 'drive_excluded') {
    const known = DRIVE_NOTICES.find((n) => n === reason)
    return known === undefined ? null : { type: 'notice', code, reason: known }
  }
  if (code === 'spending_limit_reached') {
    const spending = toSpendingRefusal(payload.spending)
    return spending === null ? null : { type: 'notice', code, spending }
  }
  if (code === 'answer_truncated') return { type: 'notice', code }
  if (code !== 'partial_access' || !isCount(total, 1)) return null
  return isCount(readable) && readable <= total ? { type: 'notice', code, readable, total } : null
}

/** A typed event, or `null` for an unknown event or a malformed payload (ignored). */
export function toStreamEvent(event: string, data: string): StreamEvent | null {
  const payload = toPayload(data)
  if (payload === null) return null
  switch (event) {
    case 'metadata':
      return toMetadata(payload)
    case 'external_call':
      return toExternalCall(payload)
    case 'confirmation':
      return toConfirmation(payload)
    case 'token':
      return typeof payload.text === 'string' ? { type: 'token', text: payload.text } : null
    case 'blocks':
      return { type: 'blocks', blocks: toAnswerBlocks(payload.blocks) }
    case 'tool': {
      const { name, status } = payload
      return typeof name === 'string' &&
        (status === 'start' || status === 'end' || status === 'skipped')
        ? { type: 'tool', name, status }
        : null
    }
    case 'step': {
      const step = toRagStep(payload)
      return step === null ? null : { type: 'step', step }
    }
    case 'notice':
      return toNotice(payload)
    case 'final': {
      const final = toRagFinal(payload)
      return final === null ? null : { type: 'final', ...final }
    }
    case 'error':
      return {
        type: 'error',
        message: typeof payload.message === 'string' ? payload.message : '',
        code: STREAM_ERRORS.find((known) => known === payload.code) ?? 'agent_error',
      }
    case 'done':
      return { type: 'done' }
    default:
      return null
  }
}

/** Every item read by `read`, or null when the value is not a list or one item is malformed. */
function toList<T>(value: unknown, read: (item: unknown) => T | null): T[] | null {
  if (!Array.isArray(value)) return null
  const items: T[] = []
  for (const raw of value) {
    const item = read(raw)
    if (item === null) return null
    items.push(item)
  }
  return items
}

function toAnalysisLimits(value: unknown): AnalysisLimit[] | null {
  return toList(value, (item) => ANALYSIS_LIMITS.find((limit) => limit === item) ?? null)
}

function toPlannedDocument(value: unknown): PlannedDocument | null {
  if (!isObject(value)) return null
  const { document_id, name, pages, planned_pages, partial } = value
  if (typeof document_id !== 'string' || typeof name !== 'string') return null
  if (!isCount(pages, 1) || !isCount(planned_pages, 1) || planned_pages > pages) return null
  return typeof partial === 'boolean' ? { document_id, name, pages, planned_pages, partial } : null
}

/** Mirror of `AnalysisPlan`: one malformed document, and nothing can be approved. */
function toAnalysisPlan(payload: Record<string, unknown>): AnalysisPlan | null {
  const { analysis_id, understanding, max_cost_usd, may_stop_early, listing_incomplete } = payload
  const { expires_at } = payload
  const documents = toList(payload.documents, toPlannedDocument)
  const model = toModelRef(payload.model)
  const limits = toAnalysisLimits(payload.limits)
  if (documents === null || documents.length === 0 || model === null || limits === null) return null
  if (typeof analysis_id !== 'string' || typeof understanding !== 'string') return null
  if (typeof max_cost_usd !== 'number' || max_cost_usd < 0) return null
  if (typeof may_stop_early !== 'boolean' || typeof listing_incomplete !== 'boolean') return null
  if (typeof expires_at !== 'string' || Number.isNaN(Date.parse(expires_at))) return null
  return {
    analysis_id,
    understanding,
    documents,
    model,
    max_cost_usd,
    limits,
    may_stop_early,
    listing_incomplete,
    expires_at,
  }
}

function toAnalysisProgress(payload: Record<string, unknown>): AnalysisProgress | null {
  const { step, documents_read, documents_total } = payload
  if (step === 'read') {
    return isCount(documents_read) && isCount(documents_total, 1) && documents_read <= documents_total
      ? { step, documents_read, documents_total }
      : null
  }
  const known = UNCOUNTED_STEPS.find((name) => name === step)
  return known === undefined ? null : { step: known }
}

function toDocumentReading(value: unknown): DocumentReadingResult | null {
  if (!isObject(value) || typeof value.document_id !== 'string') return null
  const reading = DOCUMENT_READINGS.find((known) => known === value.reading)
  return reading === undefined ? null : { document_id: value.document_id, reading }
}

/**
 * Mirror of `AnalysisFinal`. Every field is required: a result that does not say what was read is
 * never shown as if everything had been (FR-9).
 */
function toAnalysisFinal(payload: Record<string, unknown>): AnalysisFinal | null {
  const { text, message_id, incomplete, truncated } = payload
  const outcome = RAG_OUTCOMES.find((known) => known === payload.outcome)
  const citations = toList(payload.citations, toCitedSource)
  const readings = toList(payload.readings, toDocumentReading)
  const limits = toAnalysisLimits(payload.limits)
  if (typeof text !== 'string' || typeof message_id !== 'string') return null
  if (outcome === undefined || citations === null || readings === null || limits === null) return null
  if (typeof incomplete !== 'boolean' || typeof truncated !== 'boolean') return null
  const blocks = toAnswerBlocks(payload.blocks)
  return { text, outcome, citations, message_id, readings, limits, incomplete, truncated, blocks }
}

/** A typed event of the Analyst, or `null` (unknown or malformed: ignored whole). */
export function toAnalysisEvent(event: string, data: string): AnalysisEvent | null {
  const payload = toPayload(data)
  if (payload === null) return null
  switch (event) {
    case 'metadata':
      return toMetadata(payload)
    case 'notice':
      return payload.code === 'drive_may_be_missing'
        ? { type: 'notice', code: payload.code }
        : toNotice(payload)
    case 'step': {
      const progress = toAnalysisProgress(payload)
      return progress === null ? null : { type: 'step', ...progress }
    }
    case 'plan': {
      const plan = toAnalysisPlan(payload)
      return plan === null ? null : { type: 'plan', ...plan }
    }
    case 'final': {
      const final = toAnalysisFinal(payload)
      return final === null ? null : { type: 'final', ...final }
    }
    case 'error': {
      const message = typeof payload.message === 'string' ? payload.message : ''
      if (payload.code === 'spending_limit_reached') {
        // Never ignored, unlike a malformed `notice`: the run is over.
        const spending = toSpendingRefusal(payload.spending)
        return { type: 'error', message, code: payload.code, spending }
      }
      const code = ANALYSIS_ERRORS.find((known) => known === payload.code) ?? 'agent_error'
      return { type: 'error', message, code }
    }
    case 'done':
      return { type: 'done' }
    default:
      return null
  }
}

const toSentence = (value: unknown) => (typeof value === 'string' ? value : null)

function toMissionState(value: unknown): MissionTaskState | null {
  return MISSION_TASK_STATES.find((known) => known === value) ?? null
}

function toMissionCapability(value: unknown): MissionCapability | null {
  return MISSION_CAPABILITIES.find((known) => known === value) ?? null
}

function toMissionCause(value: unknown): MissionCause | null {
  return MISSION_CAUSES.find((known) => known === value) ?? null
}

function toExpectedItem(value: unknown): ExpectedItem | null {
  if (!isObject(value) || typeof value.text !== 'string') return null
  const form = ITEM_FORMS.find((known) => known === value.form)
  return form === undefined ? null : { text: value.text, form }
}

function toMissionFinding(value: unknown): MissionFinding | null {
  if (!isObject(value)) return null
  const { item } = value
  const cause = toMissionCause(value.cause)
  return cause === null || (item !== null && !isCount(item)) ? null : { item, cause }
}

function toMissionRevision(value: unknown): MissionRevision | null {
  if (!isObject(value)) return null
  const items = toList(value.items, (item) => (isCount(item) ? item : null))
  const causes = toList(value.causes, toMissionCause)
  const added = toList(value.added, toMissionCapability)
  if (items === null || causes === null || added === null || added.length === 0) return null
  return { items, causes, added }
}

function toMissionUnderstanding(value: unknown): MissionUnderstanding | null {
  if (!isObject(value)) return null
  const { goal, deliverable } = value
  const constraints = toList(value.constraints, toSentence)
  const assumptions = toList(value.assumptions, toSentence)
  const missing = toList(value.missing, toSentence)
  if (typeof goal !== 'string' || typeof deliverable !== 'string') return null
  if (constraints === null || assumptions === null || missing === null) return null
  return { goal, deliverable, constraints, assumptions, missing }
}

/** One argument that cannot be shown, and the whole tool is not: nothing of it can be agreed to. */
function toMissionTool(value: unknown): MissionTool | null {
  if (!isObject(value)) return null
  const { server, host, name, kind } = value
  if (typeof server !== 'string' || typeof host !== 'string' || typeof name !== 'string') return null
  if (kind !== 'read' && kind !== 'action') return null
  const calls = toList(value.calls, toExternalArguments)
  return calls === null ? null : { server, host, name, kind, calls }
}

function toMissionTask(value: unknown): MissionTask | null {
  if (!isObject(value)) return null
  const { name, instructions, expected, max_documents, recent_days } = value
  const capability = toMissionCapability(value.capability)
  const state = toMissionState(value.state)
  const after = toList(value.after, (item) => (isCount(item) ? item : null))
  const knowledge_bases = toList(value.knowledge_bases, toSentence)
  const addresses = toList(value.addresses, toSentence)
  if (typeof name !== 'string' || typeof instructions !== 'string') return null
  if (typeof expected !== 'string' || capability === null || state === null) return null
  if (after === null || knowledge_bases === null || addresses === null) return null
  if (max_documents !== null && !isCount(max_documents, 1)) return null
  const model = value.model === null ? null : toModelRef(value.model)
  if (model === null && value.model !== null) return null
  if (recent_days !== null && recent_days !== 7 && recent_days !== 30 && recent_days !== 90) {
    return null
  }
  const words = value.words ?? null
  if (words !== null && typeof words !== 'string') return null
  const period = CALENDAR_PERIODS.find((known) => known === value.period) ?? null
  if (period === null && (value.period ?? null) !== null) return null
  const tool = (value.tool ?? null) === null ? null : toMissionTool(value.tool)
  // What leaves, or what is read, is always said.
  if ((tool === null) !== (capability !== 'tool')) return null
  return {
    name,
    capability,
    instructions,
    expected,
    after,
    knowledge_bases,
    max_documents,
    recent_days,
    addresses,
    words,
    period,
    tool,
    state,
    model,
    redone: value.redone === true,
  }
}

const CADENCES: readonly Cadence[] = ['daily', 'weekdays', 'weekly', 'monthly']

function toMissionOffer(value: unknown): MissionOffer | null {
  if (!isObject(value)) return null
  const { fingerprint, max_documents, max_minutes, max_cost_usd } = value
  const model = toModelRef(value.model)
  const models = toList(value.models, toModelRef)
  const knowledge_bases = toList(value.knowledge_bases, (item) =>
    isObject(item) && typeof item.id === 'string' && typeof item.name === 'string'
      ? { id: item.id, name: item.name }
      : null,
  )
  if (typeof fingerprint !== 'string' || model === null || knowledge_bases === null) return null
  if (models === null || models.length === 0) return null
  if (!isCount(max_documents, 1) || !isCount(max_minutes, 1)) return null
  if (typeof max_cost_usd !== 'number' || max_cost_usd < 0) return null
  return { fingerprint, knowledge_bases, model, models, max_documents, max_minutes, max_cost_usd }
}

/** A rhythm that cannot be read whole proposes none (spec 063). */
function toRhythm(value: unknown): Rhythm | null {
  if (!isObject(value)) return null
  const { weekday = null, month_day = null, at_minute } = value
  const cadence = CADENCES.find((known) => known === value.cadence)
  if (cadence === undefined || !isCount(at_minute) || at_minute >= 1440) return null
  const isDay = (day: unknown, least: number, most: number): day is number =>
    isCount(day, least) && day <= most
  if (cadence === 'weekly') {
    return isDay(weekday, 0, 6) ? { cadence, weekday, month_day: null, at_minute } : null
  }
  if (cadence === 'monthly') {
    return isDay(month_day, 1, 31) ? { cadence, weekday: null, month_day, at_minute } : null
  }
  return { cadence, weekday: null, month_day: null, at_minute }
}

/**
 * Mirror of `MissionView`: one malformed task or an offer that cannot be read whole, and nothing
 * can be approved. A task waits only for those before it.
 */
function toMissionView(payload: Record<string, unknown>): MissionView | null {
  const { mission_id, expires_at } = payload
  const status = MISSION_STATUSES.find((known) => known === payload.status)
  const understanding =
    payload.understanding === null ? null : toMissionUnderstanding(payload.understanding)
  const questions = toList(payload.questions, toSentence)
  const tasks = toList(payload.tasks, toMissionTask)
  const not_possible = toList(payload.not_possible, toSentence)
  const offer = payload.offer === null ? null : toMissionOffer(payload.offer)
  const expected_items = toList(payload.expected_items, toExpectedItem)
  const revisions = toList(payload.revisions, toMissionRevision)
  const added = toList(payload.added, toMissionState)
  const findings = toList(payload.findings, toMissionFinding)
  const ending = MISSION_ENDINGS.find((known) => known === payload.ending) ?? null
  if (typeof mission_id !== 'string' || status === undefined) return null
  if (understanding === null && payload.understanding !== null) return null
  if (offer === null && payload.offer !== null) return null
  if (questions === null || tasks === null || not_possible === null) return null
  if (expected_items === null || revisions === null || added === null) return null
  if (findings === null || (ending === null && payload.ending !== null)) return null
  if (typeof payload.slides !== 'boolean') return null
  const deposit = payload.deposit ?? null
  if (deposit !== null && deposit !== 'document' && deposit !== 'spreadsheet') return null
  const closed = toList(
    payload.closed ?? [],
    (item) => SERVICE_REASONS.find((known) => known === item) ?? null,
  )
  if (closed === null) return null
  if (tasks.some((task, place) => task.after.some((n) => n >= place))) return null
  if (typeof expires_at !== 'string' || Number.isNaN(Date.parse(expires_at))) return null
  const from_method = payload.from_method ?? null
  if (from_method !== null && from_method !== 'own' && from_method !== 'received') return null
  return {
    mission_id,
    status,
    understanding,
    questions,
    tasks,
    not_possible,
    expected_items,
    slides: payload.slides,
    deposit,
    emails: payload.emails === true,
    closed,
    assistant: payload.assistant === true,
    revisions,
    added,
    ending,
    findings,
    offer,
    expires_at,
    from_method,
    regular: toRhythm(payload.regular),
    can_be_regular: payload.can_be_regular === true,
    is_regular: payload.is_regular === true,
  }
}

function toMissionProgress(payload: Record<string, unknown>): MissionProgress | null {
  const { task = null, documents_read: read = null, documents_total: total = null } = payload
  const state = toMissionState(payload.state)
  if (state === null || (task !== null && !isCount(task))) return null
  const counted = isCount(read) && isCount(total, 1) && read <= total
  return {
    task,
    state,
    documents_read: counted ? read : null,
    documents_total: counted ? total : null,
    redone: payload.redone === true,
  }
}

function toCalculationRef(item: unknown): CalculationRef | null {
  if (!isObject(item) || !isCount(item.n, 1) || typeof item.title !== 'string') return null
  const { n, title } = item
  return item.doubtful === true ? { n, title, doubtful: true } : { n, title }
}

function toWebSource(item: unknown): WebSource | null {
  if (!isObject(item) || !isCount(item.n, 1)) return null
  const { n, site, title, address, read_at, extract } = item
  if (typeof site !== 'string' || typeof title !== 'string') return null
  if (typeof address !== 'string' || typeof extract !== 'string') return null
  if (typeof read_at !== 'string' || Number.isNaN(Date.parse(read_at))) return null
  return { n, site, title, address, read_at, extract }
}

function toWebUse(value: unknown): WebUse | null {
  if (!isObject(value) || !isCount(value.not_sent)) return null
  const searches = toList(value.searches, toSentence)
  const sites = toList(value.sites, toSentence)
  const sources = toList(value.sources, toWebSource)
  if (searches === null || sites === null || sources === null) return null
  return { searches, sites, not_sent: value.not_sent, sources }
}

function toOutsideItem(value: unknown): OutsideItem | null {
  if (!isObject(value) || !isCount(value.n, 1)) return null
  const { n, source, item_id } = value
  if (source !== 'mail' && source !== 'calendar') return null
  if (typeof item_id !== 'string') return null
  const email = (value.email ?? null) === null ? null : toApprovalEmail(value.email)
  const event = (value.event ?? null) === null ? null : toApprovalEvent(value.event)
  return { n, source, item_id, email, event }
}

function toToolSource(value: unknown): ToolSource | null {
  if (!isObject(value) || !isCount(value.n, 1)) return null
  const { n, server, tool, called_at, extract } = value
  if (typeof server !== 'string' || typeof tool !== 'string') return null
  if (typeof extract !== 'string') return null
  if (typeof called_at !== 'string' || Number.isNaN(Date.parse(called_at))) return null
  return { n, server, tool, called_at, extract, cut: value.cut === true }
}

function toOutsideUse(value: unknown): OutsideUse | null {
  if (!isObject(value) || !isCount(value.not_sent)) return null
  const items = toList(value.items, toOutsideItem)
  const tools = toList(value.tools, toToolSource)
  if (items === null || tools === null) return null
  return { items, tools, not_sent: value.not_sent }
}

/** One line that cannot be shown, and nothing can be agreed to: the Mission does without. */
function toMissionSending(payload: Record<string, unknown>): MissionSending | null {
  const { sending_id, kind, seconds } = payload
  if (typeof sending_id !== 'string' || !isCount(seconds, 1)) return null
  const texts = toList(payload.texts, toSentence)
  const emails = toList(payload.emails ?? [], toApprovalEmail)
  const events = toList(payload.events ?? [], toApprovalEvent)
  const tool = (payload.tool ?? null) === null ? null : toMissionTool(payload.tool)
  if (texts === null || emails === null || events === null) return null
  const sending = { sending_id, texts, emails, events, tool, seconds }
  switch (kind) {
    case 'search':
    case 'pages':
      return texts.length === 0 ? null : { ...sending, kind }
    case 'mail':
      return emails.length === 0 ? null : { ...sending, kind }
    case 'calendar':
      return events.length === 0 ? null : { ...sending, kind }
    case 'calls':
      return tool === null || tool.calls.length === 0 ? null : { ...sending, kind }
    default:
      return null
  }
}

/** Mirror of `MissionFinal`: what does not say what was done is never shown as if all had been. */
function toMissionFinal(payload: Record<string, unknown>): MissionFinal | null {
  const { text, message_id, incomplete, truncated } = payload
  const outcome = RAG_OUTCOMES.find((known) => known === payload.outcome)
  const citations = toList(payload.citations, toCitedSource)
  const states = toList(payload.states, toMissionState)
  const ending = MISSION_ENDINGS.find((known) => known === payload.ending)
  const findings = toList(payload.findings, toMissionFinding)
  const limits = toList(
    payload.limits,
    (item) => MISSION_LIMITS.find((limit) => limit === item) ?? null,
  )
  const readings = toList(payload.readings, (item) => {
    const read = toDocumentReading(item)
    return read === null || !isObject(item) || typeof item.name !== 'string'
      ? null
      : { ...read, name: item.name }
  })
  if (typeof text !== 'string' || typeof message_id !== 'string') return null
  if (outcome === undefined || citations === null || states === null) return null
  if (readings === null || limits === null) return null
  const calculations = toList(payload.calculations, toCalculationRef)
  if (ending === undefined || findings === null || calculations === null) return null
  if (typeof incomplete !== 'boolean' || typeof truncated !== 'boolean') return null
  const web = payload.web === null ? null : toWebUse(payload.web)
  if (web === null && payload.web !== null) return null
  const outside = (payload.outside ?? null) === null ? null : toOutsideUse(payload.outside)
  if (outside === null && (payload.outside ?? null) !== null) return null
  const no_emails = NO_EMAILS.find((known) => known === payload.no_emails) ?? null
  const blocks = toAnswerBlocks(payload.blocks)
  return {
    text,
    outcome,
    citations,
    message_id,
    states,
    ending,
    findings,
    readings,
    limits,
    incomplete,
    truncated,
    blocks,
    calculations,
    web,
    outside,
    no_emails,
  }
}

/** A typed event of a Mission, or `null` (unknown or malformed: ignored whole). */
export function toMissionEvent(event: string, data: string): MissionEvent | null {
  const payload = toPayload(data)
  if (payload === null) return null
  switch (event) {
    case 'metadata':
      return toMetadata(payload)
    case 'notice':
      return payload.code === 'drive_may_be_missing'
        ? { type: 'notice', code: payload.code }
        : toNotice(payload)
    case 'step': {
      const progress = toMissionProgress(payload)
      return progress === null ? null : { type: 'step', ...progress }
    }
    case 'mission': {
      const mission = toMissionView(payload)
      return mission === null ? null : { type: 'mission', mission }
    }
    case 'revision': {
      const revision = toMissionRevision(payload)
      return revision === null ? null : { type: 'revision', ...revision }
    }
    case 'sending': {
      const sending = toMissionSending(payload)
      return sending === null ? null : { type: 'sending', ...sending }
    }
    case 'sending_over':
      return typeof payload.sending_id === 'string'
        ? { type: 'sending_over', sending_id: payload.sending_id }
        : null
    case 'final': {
      const final = toMissionFinal(payload)
      return final === null ? null : { type: 'final', ...final }
    }
    case 'error': {
      if (payload.code === 'spending_limit_reached') {
        const spending = toSpendingRefusal(payload.spending)
        return { type: 'error', code: payload.code, spending }
      }
      const code = MISSION_ERRORS.find((known) => known === payload.code) ?? 'agent_error'
      const told = Array.isArray(payload.problems) ? payload.problems : []
      return { type: 'error', code, problems: MISSION_PROBLEMS.filter((p) => told.includes(p)) }
    }
    case 'done':
      return { type: 'done' }
    default:
      return null
  }
}

function toRunStep(value: unknown): WorkflowRunStep | null {
  if (!isObject(value) || typeof value.name !== 'string') return null
  const block = WORKFLOW_BLOCKS.find((known) => known === value.block)
  return block === undefined ? null : { block, name: value.name }
}

function toWorkflowProgress(payload: Record<string, unknown>): WorkflowProgress | null {
  const { step_index, block, documents_read, documents_total } = payload
  if (!isCount(step_index)) return null
  if (block === 'search' || block === 'write') return { step_index, block }
  if (block !== 'read' || !isCount(documents_read) || !isCount(documents_total, 1)) return null
  return documents_read <= documents_total
    ? { step_index, block, documents_read, documents_total }
    : null
}

function toApprovalDocument(value: unknown): ApprovalDocument | null {
  if (!isObject(value)) return null
  const { document_id, name, pages } = value
  if (typeof document_id !== 'string' || typeof name !== 'string') return null
  return isCount(pages, 1) ? { document_id, name, pages } : null
}

function toApprovalEmail(value: unknown): ApprovalEmail | null {
  if (!isObject(value)) return null
  const { email_id, sender, subject, date } = value
  if (typeof email_id !== 'string' || typeof sender !== 'string' || typeof subject !== 'string') {
    return null
  }
  if (typeof date !== 'string' || Number.isNaN(Date.parse(date))) return null
  return { email_id, sender, subject, date }
}

function toEmailSource(value: unknown): EmailSource | null {
  const email = toApprovalEmail(value)
  if (email === null || !isObject(value) || !isCount(value.n, 1)) return null
  return { ...email, n: value.n }
}

const isTime = (value: unknown): value is string =>
  typeof value === 'string' && /^\d{2}:\d{2}$/.test(value)

function toApprovalEvent(value: unknown): ApprovalEvent | null {
  if (!isObject(value)) return null
  const { event_id, title, start_date, end_date } = value
  if (typeof event_id !== 'string' || typeof title !== 'string') return null
  // Without it, a private event would be kept without a word (FR-9).
  if (typeof value.private !== 'boolean') return null
  if (!isDay(start_date) || !isDay(end_date)) return null
  const start_time = value.start_time ?? null
  const end_time = value.end_time ?? null
  if (start_time !== null && !isTime(start_time)) return null
  if (end_time !== null && !isTime(end_time)) return null
  return { event_id, title, private: value.private, start_date, start_time, end_date, end_time }
}

function toEventSource(value: unknown): EventSource | null {
  const event = toApprovalEvent(value)
  if (event === null || !isObject(value) || !isCount(value.n, 1)) return null
  return { ...event, n: value.n }
}

/** Mirror of `WorkflowApproval` and of its rules: a list, or a text with its sources. */
function toWorkflowApproval(value: unknown): WorkflowApproval | null {
  if (!isObject(value)) return null
  const { kind, message, deadline, may_stop_early } = value
  const text = value.text ?? null
  const documents = toList(value.documents, toApprovalDocument)
  const emails =
    value.emails === undefined && kind !== 'emails' ? [] : toList(value.emails, toApprovalEmail)
  const events =
    value.events === undefined && kind !== 'events' ? [] : toList(value.events, toApprovalEvent)
  const citations = toList(value.citations, toCitedSource)
  const spent = toAmount(value.spent_usd) ?? null
  const reserved = toAmount(value.reserved_usd) ?? null
  if (documents === null || citations === null || spent === null || reserved === null) return null
  if (typeof message !== 'string' || typeof may_stop_early !== 'boolean') return null
  if (typeof deadline !== 'string' || Number.isNaN(Date.parse(deadline))) return null
  if (text !== null && typeof text !== 'string') return null
  if (kind !== 'documents' && kind !== 'text' && kind !== 'emails' && kind !== 'events') return null
  if (emails === null || (kind !== 'emails' && emails.length > 0)) return null
  if (events === null || (kind !== 'events' && events.length > 0)) return null
  if (kind !== 'text' && text !== null) return null
  if (kind !== 'documents' && documents.length > 0) return null
  if (text === null && citations.length > 0) return null
  return {
    kind,
    message,
    deadline,
    documents,
    emails,
    events,
    text,
    citations,
    spent_usd: spent,
    reserved_usd: reserved,
    may_stop_early,
    blocks: text === null ? [] : toAnswerBlocks(value.blocks),
  }
}

/** A run that waits, else null: nothing malformed can be approved. */
function toWaitingRun(
  payload: Record<string, unknown>,
): (WorkflowRun & { approval: WorkflowApproval }) | null {
  const { run_id, workflow_id, status, step_index } = payload
  const steps = toList(payload.steps, toRunStep)
  const model = toModelRef(payload.model)
  const approval = toWorkflowApproval(payload.approval)
  if (typeof run_id !== 'string' || typeof workflow_id !== 'string') return null
  if (status !== 'waiting' || !isCount(step_index)) return null
  if (steps === null || model === null || approval === null) return null
  return { run_id, workflow_id, status, ended_reason: null, steps, step_index, model, approval }
}

function toWorkflowReading(value: unknown): WorkflowReading | null {
  const reading = toDocumentReading(value)
  if (reading === null || !isObject(value) || typeof value.name !== 'string') return null
  return { ...reading, name: value.name }
}

/**
 * Mirror of `WorkflowFinal`. Every field is required, and a limit or a failure makes the result
 * incomplete: a partial result is never shown as if it were whole (FR-23, FR-24).
 */
function toWorkflowFinal(payload: Record<string, unknown>): WorkflowFinal | null {
  const { text, incomplete, truncated, failed_step } = payload
  const outcome = RAG_OUTCOMES.find((known) => known === payload.outcome)
  const citations = toList(payload.citations, toCitedSource)
  const source = payload.source === undefined ? 'bases' : payload.source
  const email_sources =
    payload.email_sources === undefined && source !== 'mail'
      ? []
      : toList(payload.email_sources, toEmailSource)
  const event_sources =
    payload.event_sources === undefined && source !== 'calendar'
      ? []
      : toList(payload.event_sources, toEventSource)
  const readings = toList(payload.readings, toWorkflowReading)
  const limits = toList(payload.limits, (item) => WORKFLOW_LIMITS.find((l) => l === item) ?? null)
  const cost = toAmount(payload.cost_usd) ?? null
  if (typeof text !== 'string' || outcome === undefined || cost === null) return null
  if (citations === null || readings === null || limits === null) return null
  if (email_sources === null || event_sources === null) return null
  if (source !== 'bases' && source !== 'mail' && source !== 'calendar') return null
  // Each source has its own citations, never those of another.
  if (source !== 'bases' && citations.length > 0) return null
  if (source !== 'mail' && email_sources.length > 0) return null
  if (source !== 'calendar' && event_sources.length > 0) return null
  if (typeof incomplete !== 'boolean' || typeof truncated !== 'boolean') return null
  if (failed_step !== null && !isCount(failed_step)) return null
  if ((limits.length > 0 || failed_step !== null) && !incomplete) return null
  return {
    text,
    outcome,
    citations,
    source,
    email_sources,
    event_sources,
    readings,
    limits,
    incomplete,
    truncated,
    failed_step,
    cost_usd: cost,
    blocks: toAnswerBlocks(payload.blocks),
    seal: typeof payload.seal === 'string' ? payload.seal : null,
  }
}

/** A typed event of a workflow, or `null` (unknown or malformed: ignored whole). */
export function toWorkflowEvent(event: string, data: string): WorkflowEvent | null {
  const payload = toPayload(data)
  if (payload === null) return null
  switch (event) {
    case 'metadata': {
      const steps = toList(payload.steps, toRunStep)
      const model = toModelRef(payload.model)
      return typeof payload.run_id === 'string' && steps !== null && model !== null
        ? { type: 'metadata', run_id: payload.run_id, steps, model }
        : null
    }
    case 'step': {
      const progress = toWorkflowProgress(payload)
      return progress === null ? null : { type: 'step', ...progress }
    }
    case 'notice':
      return toNotice(payload)
    case 'approval': {
      const run = toWaitingRun(payload)
      return run === null ? null : { type: 'approval', ...run }
    }
    case 'final': {
      const final = toWorkflowFinal(payload)
      return final === null ? null : { type: 'final', ...final }
    }
    case 'error': {
      // Never ignored: the run is over.
      const { message, step_index } = payload
      return {
        type: 'error',
        message: typeof message === 'string' ? message : '',
        code: WORKFLOW_ERRORS.find((known) => known === payload.code) ?? 'agent_error',
        step_index: isCount(step_index) ? step_index : null,
      }
    }
    case 'done':
      return { type: 'done' }
    default:
      return null
  }
}

function toText(value: unknown): string | null {
  return typeof value === 'string' ? value : null
}

function toQuestion(value: unknown): WorkflowQuestion | null {
  if (!isObject(value)) return null
  const { text, kind, required } = value
  if (typeof text !== 'string' || typeof required !== 'boolean') return null
  return kind === 'short' || kind === 'long' ? { text, kind, required } : null
}

/** Mirror of `WorkflowStep`, without any other field. */
function toWorkflowStep(value: unknown): WorkflowStep | null {
  if (!isObject(value) || typeof value.name !== 'string') return null
  const { block, name } = value
  switch (block) {
    case 'ask': {
      const questions = toList(value.questions, toQuestion)
      return questions === null ? null : { block, name, questions }
    }
    case 'search': {
      const { mode, text, max_documents } = value
      const question_indexes = toList(value.question_indexes, (i) => (isCount(i) ? i : null))
      const recent_days = ([7, 30, 90] as const).find((days) => days === value.recent_days)
      // Proposals (spec 021) cannot search a personal source, even though saved workflows can.
      if (mode !== 'topic' && mode !== 'recent') return null
      if (typeof text !== 'string' || !isCount(max_documents, 1)) return null
      if (question_indexes === null || recent_days === undefined) return null
      return { block, name, mode, text, question_indexes, recent_days, max_documents }
    }
    case 'read':
    case 'write': {
      const { instructions } = value
      return typeof instructions === 'string' ? { block, name, instructions } : null
    }
    case 'approve': {
      const { message } = value
      return typeof message === 'string' ? { block, name, message } : null
    }
    default:
      return null
  }
}

/** Mirror of `ProposalFinal`: a malformed outcome is ignored whole, never shown in part (FR-14). */
function toProposalFinal(payload: Record<string, unknown>): ProposalFinal | null {
  const { outcome } = payload
  if (outcome === 'precisions') {
    const precisions = toList(payload.precisions, toText)
    return precisions === null || precisions.length === 0 ? null : { outcome, precisions }
  }
  if (outcome === 'impossible') {
    const { reason } = payload
    return typeof reason === 'string' ? { outcome, reason } : null
  }
  if (outcome !== 'proposal' || !Array.isArray(payload.why)) return null
  const { name, description, suited_base } = payload
  const steps = toList(payload.steps, toWorkflowStep)
  const to_check = toList(payload.to_check, toText)
  const not_done = toList(payload.not_done, toText)
  const why: (string | null)[] = []
  for (const reason of payload.why) {
    if (reason !== null && typeof reason !== 'string') return null
    why.push(reason)
  }
  if (typeof name !== 'string' || typeof description !== 'string') return null
  if (typeof suited_base !== 'string' || to_check === null || not_done === null) return null
  if (steps === null || steps.length === 0 || why.length !== steps.length) return null
  return { outcome, name, description, steps, why, suited_base, to_check, not_done }
}

/** A typed event of a request for a proposal, or `null` (unknown or malformed: ignored whole). */
export function toProposalEvent(event: string, data: string): ProposalEvent | null {
  const payload = toPayload(data)
  if (payload === null) return null
  switch (event) {
    case 'metadata': {
      const model = toModelRef(payload.model)
      return model === null ? null : { type: 'metadata', model }
    }
    case 'final': {
      const final = toProposalFinal(payload)
      return final === null ? null : { type: 'final', ...final }
    }
    case 'error': {
      // Never ignored: the request is over.
      const message = typeof payload.message === 'string' ? payload.message : ''
      const code = PROPOSAL_ERRORS.find((known) => known === payload.code) ?? 'agent_error'
      return { type: 'error', message, code }
    }
    case 'done':
      return { type: 'done' }
    default:
      return null
  }
}

export interface StreamOptions {
  /** Omit for a new conversation; else the id of a previous `metadata` event (server-created). */
  threadId?: string
  /** Model of a NEW conversation, among the usable models; omit for the organization's default. */
  modelId?: string
  toolServerId?: string | null
  /**
   * Spec 004: the bases of a NEW conversation with the RAG agent (1 to 10, distinct); for a next
   * message, omit them (or give the same set: 409 `conversation_knowledge_bases_fixed` otherwise).
   */
  knowledgeBaseIds?: readonly string[]
  /**
   * Spec 025 (FR-29): the `answer_id` of the answers stopped in this conversation, oldest first,
   * given again with EACH next question: the agent then never gets these exchanges back. The last
   * 50 are sent.
   */
  stoppedAnswerIds?: readonly string[]
  /** Spec 027 (FR-14): a table is asked for this question. Sent only when true. */
  asTable?: boolean
  /** Spec 038: Forge chose the model of a NEW conversation (`chooseMode`). Sent only when true. */
  automatic?: boolean
  /** Spec 040: a message of a discussion with « Forge ». Sent only when true. */
  forge?: boolean
  /** Spec 049: a trial of the card shown; its bases are those of the card. */
  guideRevision?: string
}

/** Mirror of `MAX_STOPPED_ANSWERS` (`app/schemas/agents.py`): beyond, a 422. */
const MAX_STOPPED_ANSWERS = 50

function runRequest(
  message: string,
  { threadId, modelId, knowledgeBaseIds, toolServerId, stoppedAnswerIds = [], asTable = false, automatic = false, forge = false, guideRevision }: StreamOptions,
): RunRequest {
  const body: RunRequest = { message }
  if (threadId !== undefined) body.thread_id = threadId
  if (modelId !== undefined) body.model_id = modelId
  if (toolServerId !== undefined) body.tool_server_id = toolServerId
  if (knowledgeBaseIds !== undefined) body.knowledge_base_ids = [...knowledgeBaseIds]
  if (stoppedAnswerIds.length > 0) {
    body.stopped_answer_ids = stoppedAnswerIds.slice(-MAX_STOPPED_ANSWERS)
  }
  if (asTable) body.as_table = true
  if (automatic) body.automatic = true
  if (forge) body.forge = true
  if (guideRevision !== undefined) body.guide_revision = guideRevision
  return body
}

/** What a person chose themselves; null: Forge chooses it (spec 038, FR-4). */
export interface Wanted {
  mode: ChoiceMode | null
  modelId: string | null
}

/** Where a message to « Forge » goes: `threadId` null for a new discussion, `bases` null for its own. */
export interface DiscussionPlace {
  threadId: string | null
  bases: readonly string[] | null
}

function placeFields({ threadId, bases }: DiscussionPlace) {
  return {
    ...(threadId === null ? {} : { thread_id: threadId }),
    ...(bases === null ? {} : { knowledge_base_ids: [...bases] }),
  }
}

/**
 * How Forge would treat a message of a discussion (specs 038 and 040, `agents:use`), and what may be
 * opened for it: nothing is started. Refused as the message itself would be, when the model cannot
 * be used for this mode and these bases.
 */
export function chooseMode(
  orgId: string,
  message: string,
  place: DiscussionPlace,
  { mode, modelId }: Wanted,
  signal?: AbortSignal,
): Promise<ChoiceView> {
  const body: ChoiceRequest = { message, forge: true, ...placeFields(place) }
  if (mode !== null) body.mode = mode
  if (modelId !== null) body.model_id = modelId
  return requestJson('/choices', { method: 'POST', orgId, body, signal })
}

/** The bases that a new discussion with « Forge » starts with: standard ones, still readable. */
export async function forgeStart(orgId: string): Promise<NamedBase[]> {
  return (await requestJson<{ knowledge_bases: NamedBase[] }>('/forge', { orgId })).knowledge_bases
}

/** The answers to the questions of a workflow that are already in the request; null: not in it. */
export async function prefillAnswers(
  orgId: string,
  workflowId: string,
  message: string,
  threadId: string,
): Promise<(string | null)[]> {
  const body = { workflow_id: workflowId, message, thread_id: threadId }
  const { answers } = await requestJson<{ answers: (string | null)[] }>('/forge/answers', {
    method: 'POST',
    orgId,
    body,
  })
  return answers
}

/** Keeps in the discussion that the person opened a screen; the discussion, made if needed. */
export async function openAction(
  orgId: string,
  opened: Omit<OpenedAction, 'thread_id' | 'knowledge_base_ids'>,
  place: DiscussionPlace,
): Promise<string> {
  const body: OpenedAction = { ...opened, ...placeFields(place) }
  const kept = await requestJson<{ thread_id: string }>('/forge/actions', {
    method: 'POST',
    orgId,
    body,
  })
  return kept.thread_id
}

/**
 * Runs `agent` once and returns its whole answer (`rag`: the verified answer, its citations and
 * the stored answer's id). Same body and same refusals as `streamAgent`.
 */
export function invokeAgent(
  orgId: string,
  agent: string,
  message: string,
  options: StreamOptions = {},
  signal?: AbortSignal,
): Promise<RunResponse> {
  return requestJson(`/agents/${id(agent)}/invoke`, {
    method: 'POST',
    orgId,
    body: runRequest(message, options),
    signal,
  })
}

/**
 * Runs `agent` and yields its SSE events. Refusals (401, 403 `permission_denied` /
 * `model_not_allowed`, 404 `agent_not_found` / `conversation_not_found`, 409 model refusals,
 * 422...; for `rag`, the refusals of its bases and 503 `embedding_model_unavailable` too) are JSON
 * errors thrown as `ApiError` before the stream opens; the `error` event is for failures while
 * the agent runs. The options are sent only when given. A
 * malformed event (`step`, `notice` and `final` of the RAG agent included) is ignored.
 */
export async function* streamAgent(
  orgId: string,
  agent: string,
  message: string,
  options: StreamOptions = {},
  signal?: AbortSignal,
): AsyncGenerator<StreamEvent> {
  yield* streamRun(`/agents/${id(agent)}/stream`, orgId, runRequest(message, options), signal)
}

function streamRun(
  path: string,
  orgId: string,
  body: RunRequest | ConfiguredRunRequest,
  signal: AbortSignal | undefined,
): AsyncGenerator<StreamEvent> {
  return streamEvents(path, orgId, body, toStreamEvent, signal)
}

/** The events of a stream, typed by `read`; those it does not know are ignored. */
async function* streamEvents<T>(
  path: string,
  orgId: string,
  body: unknown,
  read: (event: string, data: string) => T | null,
  signal: AbortSignal | undefined,
  method: 'GET' | 'POST' = 'POST',
): AsyncGenerator<T> {
  const res = await request(path, { method, orgId, body, signal })
  if (res.body === null) throw new ApiError(res.status, 'http_error', 'Empty stream.')
  for await (const msg of readSSE(res.body)) {
    if (msg.event === 'error' && toPayload(msg.data)?.code === ORGANIZATION_SUSPENDED) {
      onOrganizationSuspended?.()
    }
    const event = read(msg.event, msg.data)
    if (event !== null) yield event
  }
}

// --- The Analyst (spec 012, in the active organization: `agents:use`) ------------------------
//
// The analysis of anyone else, or one that does not exist: 404 `conversation_not_found`. Refusals
// are JSON errors thrown as `ApiError` before the stream opens; after it, an `error` event.

/** The agent of Forge that reads whole documents, once a plan is approved. */
export const ANALYST_AGENT = 'analyst'

/**
 * Prepares a plan: ends with a `plan` event, or with `final` (`no_documents`) when no document
 * matches. Same body and same refusals as `streamAgent` for `rag`.
 */
export function prepareAnalysis(
  orgId: string,
  message: string,
  options: StreamOptions = {},
  signal?: AbortSignal,
): AsyncGenerator<AnalysisEvent> {
  const path = `/agents/${ANALYST_AGENT}/stream`
  return streamEvents(path, orgId, runRequest(message, options), toAnalysisEvent, signal)
}

/**
 * Approves a plan for the documents kept, and yields the events of the analysis. 409
 * `plan_not_pending`: the plan can no longer be used. After 422 `documents_not_in_plan`, 409
 * `analysis_already_running` or a refusal of the bases or of the model, it still waits.
 */
export function approveAnalysis(
  orgId: string,
  analysisId: string,
  documentIds: readonly string[],
  signal?: AbortSignal,
): AsyncGenerator<AnalysisEvent> {
  const body: ApproveRequest = { document_ids: [...documentIds] }
  const path = `/analyses/${id(analysisId)}/approve`
  return streamEvents(path, orgId, body, toAnalysisEvent, signal)
}

/** Nothing of the plan is read (409 `plan_not_pending` if it no longer waits). */
export function refuseAnalysis(orgId: string, analysisId: string): Promise<void> {
  return requestVoid(`/analyses/${id(analysisId)}/refuse`, { method: 'POST', orgId })
}

/**
 * No other call to the model starts; accepted even if the analysis is over. It does not cut the
 * call in progress: the caller then closes the stream of `approveAnalysis`, which does.
 */
export function stopAnalysis(orgId: string, analysisId: string): Promise<void> {
  return requestVoid(`/analyses/${id(analysisId)}/stop`, { method: 'POST', orgId })
}

// --- The Missions (spec 033, in the active organization: `agents:use`) -----------------------
//
// Same refusals as the Analyst. Off on the platform: the agent is not in the list, and every route
// answers 404 `agent_not_found`.

/** The agent of Forge that proposes a plan of several tasks, then runs it once approved. */
export const MISSION_AGENT = 'mission'

/**
 * Prepares a Mission, or answers and corrects the one that waits in the conversation: ends with a
 * `mission` event. After an `error`, the plan that waited before still waits.
 */
export function prepareMission(
  orgId: string,
  message: string,
  options: StreamOptions = {},
  signal?: AbortSignal,
): AsyncGenerator<MissionEvent> {
  const path = `/agents/${MISSION_AGENT}/stream`
  return streamEvents(path, orgId, runRequest(message, options), toMissionEvent, signal)
}

export function listPreparationCosts(orgId: string): Promise<PreparationCost[]> {
  return requestJson('/missions/preparation-costs', { orgId })
}

/** As it is now, with what an approval would agree to. */
export function getMission(orgId: string, missionId: string): Promise<MissionView> {
  return requestJson(`/missions/${id(missionId)}`, { orgId })
}

/**
 * Approves the offer that was shown, and yields the events of the run. 409 `mission_changed`: it is
 * no longer the offer of the moment; 409 `plan_not_pending`: the plan can no longer be used.
 */
export function approveMission(
  orgId: string,
  missionId: string,
  fingerprint: string,
  signal?: AbortSignal,
  regular: Schedule | null = null,
): AsyncGenerator<MissionEvent> {
  const body: ApproveMission = { offer: fingerprint, ...(regular && { regular }) }
  return streamEvents(`/missions/${id(missionId)}/approve`, orgId, body, toMissionEvent, signal)
}

/**
 * The events of a Mission at work, from the first one, then the rest (spec 059): nothing is run nor
 * paid again. 409 `mission_not_running`: it is over, and the conversation has what it gave.
 */
export function followMission(
  orgId: string,
  missionId: string,
  signal?: AbortSignal,
): AsyncGenerator<MissionEvent> {
  const path = `/missions/${id(missionId)}/follow`
  return streamEvents(path, orgId, undefined, toMissionEvent, signal, 'GET')
}

/** What Forge does, will do and waits for, for me (spec 064). */
export function getActivity(orgId: string, signal?: AbortSignal): Promise<Activity> {
  return requestJson('/activity', { orgId, signal })
}

/** What Forge does again at regular dates for me (spec 063), the next one first. */
export function listRegularTasks(orgId: string, signal?: AbortSignal): Promise<RegularTask[]> {
  return requestJson('/regular-tasks', { orgId, signal })
}

/** What doing this Mission again would agree to. */
export function getRegularOffer(
  orgId: string,
  missionId: string,
  signal?: AbortSignal,
): Promise<RegularOffer> {
  return requestJson(`/regular-tasks/offer?mission_id=${id(missionId)}`, { orgId, signal })
}

/** 409 `mission_changed`: no longer what was shown. */
export function createRegularTask(
  orgId: string,
  missionId: string,
  terms: string,
  schedule: Schedule,
): Promise<RegularTask[]> {
  const body = { mission_id: missionId, terms, schedule }
  return requestJson('/regular-tasks', { method: 'POST', orgId, body })
}

export function changeRegularTask(
  orgId: string,
  taskId: string,
  change: { schedule?: Schedule; status?: RegularTask['status'] },
): Promise<void> {
  return requestVoid(`/regular-tasks/${id(taskId)}`, { method: 'PATCH', orgId, body: change })
}

/** What it gave stays, and a Mission at work goes on. */
export function endRegularTask(orgId: string, taskId: string): Promise<void> {
  return requestVoid(`/regular-tasks/${id(taskId)}`, { method: 'DELETE', orgId })
}

/** I know how it ended: told no more, on any device. */
export function seeMission(orgId: string, missionId: string): Promise<void> {
  return requestVoid(`/missions/${id(missionId)}/seen`, { method: 'POST', orgId })
}

export function refuseMission(orgId: string, missionId: string): Promise<void> {
  return requestVoid(`/missions/${id(missionId)}/refuse`, { method: 'POST', orgId })
}

/**
 * What a running Mission asks before something leaves for the web (spec 037), goes to an external
 * tool or is read of my mail and of my calendar (spec 044). 409
 * `sending_not_pending`: it no longer waits for this answer.
 */
export function answerSending(
  orgId: string,
  missionId: string,
  answer: AnswerSending,
): Promise<void> {
  return requestVoid(`/missions/${id(missionId)}/sending`, { method: 'POST', orgId, body: answer })
}

/**
 * The email or the event that a result cites, read again at Google now, with my authorization of the
 * moment (spec 044). « unavailable » never says why.
 */
export function openOutsideSource(
  orgId: string,
  missionId: string,
  n: number,
): Promise<OutsideSourceView> {
  return requestJson(`/missions/${id(missionId)}/sources/${n}`, { orgId })
}

/** As `stopAnalysis`: the caller then closes the stream, which cuts the call in progress. */
export function stopMission(orgId: string, missionId: string): Promise<void> {
  return requestVoid(`/missions/${id(missionId)}/stop`, { method: 'POST', orgId })
}

/**
 * A calculation of the result, made again with my rights of the moment (spec 035). 409
 * `calculation_unavailable`: a document changed or is out of reach, which one is never said.
 */
export function getCalculation(
  orgId: string,
  place: CalculationPlace,
  n: number,
): Promise<CalculationView> {
  return requestJson(calculationPath(place, n), { orgId })
}

function calculationPath(place: CalculationPlace, n: number): string {
  const result =
    'missionId' in place
      ? `/missions/${id(place.missionId)}`
      : `/conversations/${id(place.conversationId)}/messages/${id(place.messageId)}`
  return `${result}/calculations/${n}`
}

/** `row`: its place in the result, from 0. */
export function getCalculationRows(
  orgId: string,
  place: CalculationPlace,
  n: number,
  row: number,
): Promise<CalculationOrigin> {
  return requestJson(`${calculationPath(place, n)}/rows/${row}`, { orgId })
}

/** The rows of the files that the calculation did not count (spec 048). */
export function getCalculationLeftOut(
  orgId: string,
  place: CalculationPlace,
  n: number,
): Promise<CalculationOrigin> {
  return requestJson(`${calculationPath(place, n)}/left-out`, { orgId })
}

// The emails that a Mission of mine prepared (spec 041). 404 `conversation_not_found`: none.

const emailsPath = (missionId: string) => `/missions/${id(missionId)}/emails`

/** `byRule`: those that leave without a click (spec 045), a batch apart. */
const whichBatch = (byRule: boolean) => (byRule ? '?by_rule=true' : '')

export function getMissionEmails(
  orgId: string,
  missionId: string,
  byRule = false,
): Promise<EmailBatch> {
  return requestJson(`${emailsPath(missionId)}${whichBatch(byRule)}`, { orgId, cache: 'no-store' })
}

/** 409 `emails_changed` (another version), `emails_over`; 422 `email_address_invalid`, `email_empty`. */
export function correctMissionEmail(
  orgId: string,
  missionId: string,
  n: number,
  version: number,
  email: CorrectedEmail,
): Promise<EmailBatch> {
  return requestJson(`${emailsPath(missionId)}/messages/${n}`, {
    method: 'PUT',
    orgId,
    body: { version, ...email },
  })
}

export function removeMissionEmail(
  orgId: string,
  missionId: string,
  n: number,
  version: number,
): Promise<EmailBatch> {
  return requestJson(`${emailsPath(missionId)}/messages/${n}?version=${version}`, {
    method: 'DELETE',
    orgId,
  })
}

/** The confirmation of what `version` shows. Nothing leaves yet: `sendNextMissionEmail` does. */
export function confirmMissionEmails(
  orgId: string,
  missionId: string,
  version: number,
  copy_to_me: boolean,
): Promise<EmailBatch> {
  return requestJson(`${emailsPath(missionId)}/send`, {
    method: 'POST',
    orgId,
    body: { version, copy_to_me },
  })
}

/** One email leaves, at most. 409 `emails_busy`: another tab sends one; `emails_over`. */
export function sendNextMissionEmail(
  orgId: string,
  missionId: string,
  byRule = false,
): Promise<EmailBatch> {
  const path = `${emailsPath(missionId)}/next${whichBatch(byRule)}`
  return requestJson(path, { method: 'POST', orgId })
}

export function stopMissionEmails(
  orgId: string,
  missionId: string,
  byRule = false,
): Promise<EmailBatch> {
  const path = `${emailsPath(missionId)}/stop${whichBatch(byRule)}`
  return requestJson(path, { method: 'POST', orgId })
}

// The rules by which my emails leave without a click (spec 045, ADR-0035).

/** 409 `rules_disabled`, `rule_not_possible`, `rule_too_early`. */
export function getRuleDraft(orgId: string, missionId: string): Promise<RuleDraft> {
  return requestJson(`/email-rules/draft?mission_id=${id(missionId)}`, { orgId, cache: 'no-store' })
}

/** Nothing leaves and nothing is kept. 422 `rule_incomplete`, with a reason. */
export function tryRule(orgId: string, terms: RuleTerms): Promise<RuleTrial> {
  return requestJson('/email-rules/trial', { method: 'POST', orgId, body: terms })
}

/** `digest`: of the trial on the screen. 409 `rule_changed`; 403 `recent_login_required`. */
export function activateRule(orgId: string, terms: RuleTerms, digest: string): Promise<EmailRule> {
  return requestJson('/email-rules', { method: 'POST', orgId, body: { ...terms, digest } })
}

export function listRules(orgId: string): Promise<EmailRules> {
  return requestJson('/email-rules', { orgId, cache: 'no-store' })
}

export async function stopRule(orgId: string, ruleId: string): Promise<void> {
  await request(`/email-rules/${id(ruleId)}`, { method: 'DELETE', orgId })
}

export function stopRules(orgId: string): Promise<EmailRules> {
  return requestJson('/email-rules/stop-all', { method: 'POST', orgId })
}

/** Every calculation of the result in one Excel file, made for this request and not kept. */
export async function downloadWorkbook(orgId: string, missionId: string): Promise<Blob> {
  const res = await request(`/missions/${id(missionId)}/workbook`, { orgId, cache: 'no-store' })
  return res.blob()
}

// --- Configured agents (spec 009, in the active organization) --------------------------------
//
// 404 `agent_not_found` for an agent that does not exist, of another organization, or not shared
// with me (identical answers, FR-9); 403 `permission_denied` when I may use it but not manage it.

/** The agents I may use, mine included, by name (`configured_agents:use`). */
export function listConfiguredAgents(orgId: string): Promise<ConfiguredAgentSummary[]> {
  return requestJson('/configured-agents', { orgId })
}

/**
 * Creates a private agent, mine (`configured_agents:create`). Refusals: 422, those of an
 * unreadable base (404, 403), 403 `model_not_allowed`.
 */
export function createConfiguredAgent(
  orgId: string,
  agent: ConfiguredAgentCreate,
): Promise<ConfiguredAgentDetail> {
  return requestJson('/configured-agents', { method: 'POST', orgId, body: agent })
}

/** Every agent of the organization, metadata only (`configured_agents:administer`). */
export function listConfiguredAgentsForAdministration(
  orgId: string,
): Promise<ConfiguredAgentAdminItem[]> {
  return requestJson('/configured-agents/administration', { orgId })
}

/** The whole configuration, for the agent's owner. */
export function getConfiguredAgent(orgId: string, agentId: string): Promise<ConfiguredAgentDetail> {
  return requestJson(`/configured-agents/${id(agentId)}`, { orgId })
}

/** Shares it with the organization, or no longer (its owner): at once. */
export function updateConfiguredAgent(
  orgId: string,
  agentId: string,
  changes: ConfiguredAgentUpdate,
): Promise<ConfiguredAgentDetail> {
  return requestJson(`/configured-agents/${id(agentId)}`, {
    method: 'PATCH',
    orgId,
    body: changes,
  })
}

/**
 * Saves the draft of the agent (its owner, like all of the following; spec 015); same refusals as
 * the creation, except the model, checked by the publication. Its trial is deleted.
 */
export function saveConfiguredAgentDraft(
  orgId: string,
  agentId: string,
  draft: ConfiguredAgentDraftSave,
): Promise<ConfiguredAgentDetail> {
  return requestJson(`/configured-agents/${id(agentId)}/draft`, {
    method: 'PUT',
    orgId,
    body: draft,
  })
}

/** 404 `draft_not_found`. */
export function discardConfiguredAgentDraft(orgId: string, agentId: string): Promise<void> {
  return requestVoid(`/configured-agents/${id(agentId)}/draft`, { method: 'DELETE', orgId })
}

/**
 * The draft becomes the version of everyone; same refusals as the creation, and 409
 * `nothing_to_publish`.
 */
export function publishConfiguredAgent(
  orgId: string,
  agentId: string,
  state: ConfiguredAgentState,
): Promise<ConfiguredAgentDetail> {
  return requestJson(`/configured-agents/${id(agentId)}/publish`, {
    method: 'POST',
    orgId,
    body: state,
  })
}

/** 409 `no_knowledge_base_left`: I can read none of its bases. */
export function duplicateConfiguredAgent(
  orgId: string,
  agentId: string,
): Promise<ConfiguredAgentDuplicate> {
  return requestJson(`/configured-agents/${id(agentId)}/duplicate`, { method: 'POST', orgId })
}

/** The last one first. */
export function listConfiguredAgentVersions(
  orgId: string,
  agentId: string,
): Promise<ConfiguredAgentVersionItem[]> {
  return requestJson(`/configured-agents/${id(agentId)}/versions`, { orgId })
}

/** 404 `version_not_found`. */
export function getConfiguredAgentVersion(
  orgId: string,
  agentId: string,
  number: number,
): Promise<ConfiguredAgentVersion> {
  return requestJson(`/configured-agents/${id(agentId)}/versions/${number}`, { orgId })
}

/** For good; 409 `version_published`. */
export function deleteConfiguredAgentVersion(
  orgId: string,
  agentId: string,
  number: number,
): Promise<void> {
  return requestVoid(`/configured-agents/${id(agentId)}/versions/${number}`, {
    method: 'DELETE',
    orgId,
  })
}

/** Copies it into the draft, that it replaces; 409 `no_knowledge_base_left`. */
export function restoreConfiguredAgentVersion(
  orgId: string,
  agentId: string,
  number: number,
  state: ConfiguredAgentState,
): Promise<ConfiguredAgentRestored> {
  return requestJson(`/configured-agents/${id(agentId)}/versions/${number}/restore`, {
    method: 'POST',
    orgId,
    body: state,
  })
}

/** The models usable for a trial of the draft; as `listConfiguredAgentModels`. */
export function listTrialModels(orgId: string, agentId: string): Promise<UsableModels> {
  return requestJson(`/configured-agents/${id(agentId)}/draft/models`, { orgId })
}

/** « Recommencer l'essai »: its only trial is deleted for good, if there is one. */
export function deleteTrial(orgId: string, agentId: string): Promise<void> {
  return requestVoid(`/configured-agents/${id(agentId)}/draft/trial`, { method: 'DELETE', orgId })
}

/** Deletes the agent (its owner, or `configured_agents:administer`). */
export function deleteConfiguredAgent(orgId: string, agentId: string): Promise<void> {
  return requestVoid(`/configured-agents/${id(agentId)}`, { method: 'DELETE', orgId })
}

/** Keeps an agent at hand, for me only (spec 050). */
export function setFavoriteAgent(orgId: string, agentId: string, wanted: boolean): Promise<void> {
  const method = wanted ? 'PUT' : 'DELETE'
  return requestVoid(`/configured-agents/${id(agentId)}/favorite`, { method, orgId })
}

/** Designates its owner (`configured_agents:administer`); 422 `person_not_eligible`. */
export function assignConfiguredAgentOwner(
  orgId: string,
  agentId: string,
  userId: string,
): Promise<ConfiguredAgentAdminItem> {
  const body: ConfiguredAgentOwnerUpdate = { user_id: userId }
  return requestJson(`/configured-agents/${id(agentId)}/owner`, { method: 'PUT', orgId, body })
}

/** Shares by address (its owner); 422 `person_not_eligible`, 409 `agent_already_shared`. */
export function shareConfiguredAgent(
  orgId: string,
  agentId: string,
  email: string,
): Promise<ConfiguredAgentShare> {
  const body: ConfiguredAgentShareAdd = { email }
  return requestJson(`/configured-agents/${id(agentId)}/shares`, { method: 'POST', orgId, body })
}

/** Takes a share back (its owner); 404 `share_not_found`. */
export function unshareConfiguredAgent(
  orgId: string,
  agentId: string,
  userId: string,
): Promise<void> {
  return requestVoid(`/configured-agents/${id(agentId)}/shares/${id(userId)}`, {
    method: 'DELETE',
    orgId,
  })
}

/**
 * The models usable for a NEW conversation with this agent, for the bases I can read now. A null
 * `default_model_id`: the default cannot be used, and no other model takes its place (FR-13). 409
 * `no_readable_agent_knowledge_base`, or `too_many_agent_knowledge_bases` (the operator lowered the
 * limit after the agent was made). `confidentialAttachment` as for `listUsableModels` (spec 017).
 */
export function listConfiguredAgentModels(
  orgId: string,
  agentId: string,
  confidentialAttachment?: boolean,
): Promise<UsableModels> {
  return requestJson(`/configured-agents/${id(agentId)}/models`, {
    orgId,
    query: { confidential_attachment: queryFlag(confidentialAttachment) },
  })
}

/** What a run of a configured agent may say: its bases come from the agent, never from here. */
export type ConfiguredStreamOptions = Pick<
  StreamOptions,
  'threadId' | 'modelId' | 'stoppedAnswerIds' | 'asTable' | 'forge'
>

/**
 * A message to a configured agent, with the events of the RAG agent (`streamAgent`). Refused before
 * the stream opens: 404 `agent_not_found` (no longer shared, deleted...) or
 * `conversation_not_found`, 409 `no_readable_agent_knowledge_base`,
 * `too_many_agent_knowledge_bases` (a new conversation only) or `agent_default_model_unavailable`,
 * and the refusals of a model.
 */
export function streamConfiguredAgent(
  orgId: string,
  agentId: string,
  message: string,
  { threadId, modelId, stoppedAnswerIds, asTable, forge }: ConfiguredStreamOptions = {},
  signal?: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const options = { threadId, modelId, stoppedAnswerIds, asTable, forge }
  const body: ConfiguredRunRequest = runRequest(message, options)
  return streamRun(`/configured-agents/${id(agentId)}/stream`, orgId, body, signal)
}

/** A message to the draft of my agent, in its only trial (spec 015); as `streamConfiguredAgent`. */
export function streamTrial(
  orgId: string,
  agentId: string,
  message: string,
  { threadId, modelId, stoppedAnswerIds, asTable }: ConfiguredStreamOptions = {},
  signal?: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const options = { threadId, modelId, stoppedAnswerIds, asTable }
  const body: ConfiguredRunRequest = runRequest(message, options)
  return streamRun(`/configured-agents/${id(agentId)}/draft/stream`, orgId, body, signal)
}

// --- Workflows (spec 018, in the active organization: `workflows:use`) -----------------------
//
// A workflow nobody shared with me, the run of anyone else, or one that does not exist, is 404
// `not_found`. Reading, changing or sharing a workflow I only received is 403 `permission_denied`.
// A launch and an approval are refused by a JSON error thrown as `ApiError` before the stream
// opens; after it, by an `error` event.

/**
 * The name under which `listUsableModels` gives the models of a workflow (known price only) for the
 * bases chosen in its editor, perhaps not saved yet; a launch uses `listWorkflowModels`.
 */
export const WORKFLOW_AGENT = 'workflow'

const workflowPath = (workflowId: string) => `/workflows/${id(workflowId)}`
const runPath = (runId: string) => `/workflow-runs/${id(runId)}`

/** My workflows by name, with their runs that wait for me. */
export function listWorkflows(orgId: string): Promise<WorkflowSummary[]> {
  return requestJson('/workflows', { orgId })
}

/**
 * Creates a workflow, mine alone. 422 `invalid_workflow` (`ApiError.workflow`) when its steps
 * cannot follow each other, 409 `too_many_workflows`, and the refusals of a base (404, 403) or of
 * the default model (403 `model_not_allowed`).
 */
export function createWorkflow(orgId: string, workflow: WorkflowInput): Promise<WorkflowDetail> {
  return requestJson('/workflows', { method: 'POST', orgId, body: workflow })
}

/** Every workflow of the organization, private ones included (`workflows:administer`). */
export function listWorkflowsForAdministration(orgId: string): Promise<WorkflowAdminItem[]> {
  return requestJson('/workflows/administration', { orgId })
}

/** The whole workflow, for its owner. */
export function getWorkflow(orgId: string, workflowId: string): Promise<WorkflowDetail> {
  return requestJson(workflowPath(workflowId), { orgId })
}

/** Replaces the whole workflow; only a base ADDED must be readable. Same refusals as creation. */
export function updateWorkflow(
  orgId: string,
  workflowId: string,
  workflow: WorkflowInput,
): Promise<WorkflowDetail> {
  return requestJson(workflowPath(workflowId), { method: 'PUT', orgId, body: workflow })
}

/**
 * By its owner or an administrator. The runs that work or wait, whoever launched them, end with it;
 * the rest of the budget goes back to each person. Nothing tells whether there were any.
 */
export function deleteWorkflow(orgId: string, workflowId: string): Promise<void> {
  return requestVoid(workflowPath(workflowId), { method: 'DELETE', orgId })
}

/**
 * Gives the workflow to a person who may own one (`workflow:assign_owner`); 422
 * `person_not_eligible`, the same for a Guest, a person of another organization and one nobody
 * knows. They get no right on its bases. The former owner loses it unless it is shared with them.
 */
export function assignWorkflowOwner(
  orgId: string,
  workflowId: string,
  userId: string,
): Promise<WorkflowAdminItem> {
  const body: ConfiguredAgentOwnerUpdate = { user_id: userId }
  return requestJson(`${workflowPath(workflowId)}/owner`, { method: 'PUT', orgId, body })
}

/**
 * Shares a workflow of mine with the whole organization (its Guests aside), or no longer. The
 * shares by name stay. Shared or not, it gives no right on its bases.
 */
export function setWorkflowSharing(
  orgId: string,
  workflowId: string,
  sharedWithOrganization: boolean,
  readAgain = false,
): Promise<void> {
  const body: WorkflowSharingUpdate = {
    shared_with_organization: sharedWithOrganization,
    ...(readAgain && { read_again: true }),
  }
  return requestVoid(`${workflowPath(workflowId)}/sharing`, { method: 'PUT', orgId, body })
}

/**
 * Shares a workflow of mine by address. 422 `person_not_eligible`, the same for a Guest, a person
 * of another organization and one nobody knows; 409 `workflow_already_shared`, me included.
 */
export function shareWorkflow(
  orgId: string,
  workflowId: string,
  email: string,
  readAgain = false,
): Promise<ConfiguredAgentShare> {
  const body: WorkflowShareAdd = { email, ...(readAgain && { read_again: true }) }
  return requestJson(`${workflowPath(workflowId)}/shares`, { method: 'POST', orgId, body })
}

/** Takes a share by name back; 404 `share_not_found`. */
export function unshareWorkflow(orgId: string, workflowId: string, userId: string): Promise<void> {
  return requestVoid(`${workflowPath(workflowId)}/shares/${id(userId)}`, {
    method: 'DELETE',
    orgId,
  })
}

/**
 * What a launch would do and cost at most; nothing is called nor set aside. `modelId`: omit it for
 * the default of the workflow, else of the organization. 409 `no_readable_knowledge_base`, and the
 * refusals of a model.
 */
export function previewLaunch(
  orgId: string,
  workflowId: string,
  modelId?: string,
): Promise<LaunchPreview> {
  return requestJson(`${workflowPath(workflowId)}/launch`, { orgId, query: { model_id: modelId } })
}

/**
 * The models that I may choose to launch this workflow, for the bases I can read now. A null
 * `default_model_id`: the default cannot be used, and no other model takes its place (FR-13). 409
 * `no_readable_knowledge_base`.
 */
export function listWorkflowModels(orgId: string, workflowId: string): Promise<UsableModels> {
  return requestJson(`${workflowPath(workflowId)}/models`, { orgId })
}

/**
 * Launches what was shown, and yields its events up to an approval or the end. Closing the stream
 * stops the run. 409 `launch_changed`, `run_in_progress`, `too_many_waiting_runs`,
 * `spending_limit_reached`; 422 `invalid_answers`, `answers_too_long`: nothing is created then.
 */
export function launchWorkflow(
  orgId: string,
  workflowId: string,
  launch: LaunchRequest,
  signal?: AbortSignal,
): AsyncGenerator<WorkflowEvent> {
  const path = `${workflowPath(workflowId)}/runs`
  return streamEvents(path, orgId, launch, toWorkflowEvent, signal)
}

// --- Methods (spec 039) ---
// Listed, shared and deleted with the workflows. Their other routes answer 404 for a workflow.

const methodPath = (methodId: string) => `/methods/${id(methodId)}`

/**
 * What a Mission of mine would give, once over and complete: 409 `mission_not_reusable` otherwise,
 * 404 `conversation_not_found` when it is gone from my history.
 */
export function getMethodDraft(orgId: string, missionId: string): Promise<MethodDraft> {
  return requestJson('/methods/draft', { orgId, query: { mission_id: missionId } })
}

/** Asks a model for the variables of the draft: paid, and nothing is kept. */
export async function proposeVariables(
  orgId: string,
  missionId: string,
): Promise<ProposedVariable[]> {
  const { variables } = await requestJson<{ variables: ProposedVariable[] }>(
    '/methods/variables',
    { method: 'POST', orgId, body: { mission_id: missionId } },
  )
  return variables
}

/**
 * Creates a method, mine alone; the person says that they read all its texts (FR-4). 422
 * `invalid_method` (`ApiError.method`), 409 `too_many_workflows`.
 */
export function createMethod(
  orgId: string,
  missionId: string,
  texts: MethodTexts,
): Promise<MethodDetail> {
  const body = { ...texts, mission_id: missionId, confirmed: true }
  return requestJson('/methods', { method: 'POST', orgId, body })
}

/** The whole method, for its owner. */
export function getMethod(orgId: string, methodId: string): Promise<MethodDetail> {
  return requestJson(methodPath(methodId), { orgId })
}

export function updateMethod(
  orgId: string,
  methodId: string,
  texts: MethodTexts,
): Promise<MethodDetail> {
  return requestJson(methodPath(methodId), { method: 'PUT', orgId, body: texts })
}

export function previewMethodLaunch(orgId: string, methodId: string): Promise<MethodLaunch> {
  return requestJson(`${methodPath(methodId)}/launch`, { orgId })
}

/**
 * Puts the answers into the plan, which waits for its approval in a new conversation: no model is
 * called. 409 `method_bases_missing`, `method_capability_unavailable`; 422 `invalid_method_answer`,
 * `method_answer_too_long`; the refusals of a model.
 */
export function launchMethod(
  orgId: string,
  methodId: string,
  launch: MethodLaunchRequest,
): Promise<{ conversation_id: string; mission_id: string }> {
  return requestJson(`${methodPath(methodId)}/launch`, { method: 'POST', orgId, body: launch })
}

/**
 * Spec 021: the models that can write a proposal, with the most one request can cost. Nothing is
 * sent to them.
 */
export function getProposalOptions(orgId: string): Promise<ProposalOptions> {
  return requestJson('/workflow-proposals/options', { orgId })
}

/**
 * Sends a need, and yields the outcome once Forge has checked it. Closing the stream stops the
 * request. Nothing is saved. 409 `proposal_cost_changed`, `too_many_workflows`,
 * `spending_limit_reached` and the refusals of a model: nothing was asked then.
 */
export function requestProposal(
  orgId: string,
  proposal: ProposalRequest,
  signal?: AbortSignal,
): AsyncGenerator<ProposalEvent> {
  return streamEvents('/workflow-proposals', orgId, proposal, toProposalEvent, signal)
}

/** Where a run is, and what waits for my answer. */
export async function getWorkflowRun(orgId: string, runId: string): Promise<WorkflowRun> {
  const run = await requestJson<WorkflowRun>(runPath(runId), { orgId })
  if (run.approval === null) return run
  return { ...run, approval: { ...run.approval, blocks: toAnswerBlocks(run.approval.blocks) } }
}

/**
 * Approves what was shown, once, and yields the events that follow. 409 `approval_closed`,
 * `approval_expired`, `access_lost`, `model_not_allowed`: it no longer waits. After any other
 * refusal (409 `run_in_progress`, 422 `documents_not_in_list`), it still does.
 */
export function approveWorkflowRun(
  orgId: string,
  runId: string,
  approval: ApprovalRequest,
  signal?: AbortSignal,
): AsyncGenerator<WorkflowEvent> {
  return streamEvents(`${runPath(runId)}/approve`, orgId, approval, toWorkflowEvent, signal)
}

/** Ends the run that waits (409 `approval_closed` if it no longer does). */
export function refuseWorkflowRun(orgId: string, runId: string): Promise<void> {
  return requestVoid(`${runPath(runId)}/refuse`, { method: 'POST', orgId })
}

/**
 * Stops a run at work or that waits (409 `approval_closed` once it is over). It does not cut the
 * call in progress: the caller then closes the stream, which does.
 */
export function stopWorkflowRun(orgId: string, runId: string): Promise<void> {
  return requestVoid(`${runPath(runId)}/stop`, { method: 'POST', orgId })
}

/** The source `[n]` of the text that waits, or of the result, read with my rights of the moment. */
export function openWorkflowSource(orgId: string, runId: string, n: number): Promise<CitationView> {
  return requestJson(`${runPath(runId)}/sources/${id(String(n))}`, { orgId })
}

/** The passage of an email source, freshly checked using the caller's authorization. */
export function openEmailSource(orgId: string, runId: string, n: number): Promise<EmailSourceView> {
  return requestJson(`${runPath(runId)}/email-sources/${id(String(n))}`, { orgId })
}

/** The same for an event (spec 029). */
export function openEventSource(orgId: string, runId: string, n: number): Promise<EventSourceView> {
  return requestJson(`${runPath(runId)}/event-sources/${id(String(n))}`, { orgId })
}

// --- Sending a result to Google (spec 022) ------------------------------------------------------

/**
 * When the confirmation opens (`results:export`): may this result be sent, and is my authorization
 * given. Google is not called. 404 `workflow_run_not_found`.
 */
export function checkResultExport(orgId: string, runId: string): Promise<ResultExportCheck> {
  return requestJson(`${runPath(runId)}/exports/check`, { orgId })
}

/**
 * Creates one file in my Google Drive (`results:export`), once per confirmation. Refusals: the
 * codes of `ResultExportErrorCode` (403, 404, 409, 422, 503), each with its own message.
 */
export function exportResult(
  orgId: string,
  runId: string,
  sending: ResultExportRequest,
): Promise<ResultExportDone> {
  return requestJson(`${runPath(runId)}/exports`, { method: 'POST', orgId, body: sending })
}

/** The same two for the result of a Mission (spec 044): read again by Forge, never sent from here. */
export function checkMissionExport(
  orgId: string,
  conversationId: string,
  messageId: string,
): Promise<ResultExportCheck> {
  return requestJson(`${answerPath(conversationId, messageId)}/exports/check`, { orgId })
}
export function exportMission(
  orgId: string,
  conversationId: string,
  messageId: string,
  sending: MissionExportRequest,
): Promise<ResultExportDone> {
  const path = `${answerPath(conversationId, messageId)}/exports`
  return requestJson(path, { method: 'POST', orgId, body: sending })
}

/** Allows or stops the sending to Google for the organization (`results:manage_export`). */
export function setResultExport(orgId: string, enabled: boolean): Promise<ActiveOrganization> {
  const body: ResultExportSetting = { enabled }
  return requestJson('/organization/result-export', { method: 'PUT', orgId, body })
}

// --- A result as a file (spec 036, `results:download`) ------------------------------------------
//
// Made again at each request, with my rights of the moment, and kept nowhere. Refusals: the codes of
// `ResultFileErrorCode`; a result that is not mine is a 404.

export interface DownloadedFile {
  blob: Blob
  name: string
}

/** The name that the server gives (`filename*`, RFC 8187). */
async function toFile(res: Response, fallback: string): Promise<DownloadedFile> {
  const [, encoded] = /filename\*=UTF-8''([^;\s]+)/.exec(
    res.headers.get('Content-Disposition') ?? '',
  ) ?? []
  let name = fallback
  try {
    if (encoded !== undefined) name = decodeURIComponent(encoded)
  } catch {
    // Not a name: the other one.
  }
  return { blob: await res.blob(), name }
}

function answerPath(conversationId: string, messageId: string): string {
  return `/conversations/${id(conversationId)}/messages/${id(messageId)}`
}

function answerFilePath(conversationId: string, messageId: string): string {
  return `${answerPath(conversationId, messageId)}/file`
}

/** What the window shows first, for a result of the Analyst or of a Mission. */
export function checkResultFile(
  orgId: string,
  conversationId: string,
  messageId: string,
): Promise<ResultFileCheck> {
  return requestJson(answerFilePath(conversationId, messageId), { orgId, cache: 'no-store' })
}

export async function downloadResultFile(
  orgId: string,
  conversationId: string,
  messageId: string,
  asked: ResultFileRequest,
): Promise<DownloadedFile> {
  const path = answerFilePath(conversationId, messageId)
  const res = await request(path, { method: 'POST', orgId, body: asked, cache: 'no-store' })
  return toFile(res, asked.format === 'word' ? 'resultat.docx' : 'resultat.pptx')
}

/** The same for the result of a workflow, sent back as received, with its seal. */
export function checkRunFile(orgId: string, runId: string): Promise<ResultFileCheck> {
  return requestJson(`${runPath(runId)}/file`, { orgId, cache: 'no-store' })
}

export async function downloadRunFile(
  orgId: string,
  runId: string,
  asked: RunFileRequest,
): Promise<DownloadedFile> {
  const path = `${runPath(runId)}/file`
  const res = await request(path, { method: 'POST', orgId, body: asked, cache: 'no-store' })
  return toFile(res, 'resultat.docx')
}

/** Allows or stops these files for the organization (`results:manage_export`). */
export function setResultFiles(orgId: string, enabled: boolean): Promise<ActiveOrganization> {
  const body: ResultFilesSetting = { enabled }
  return requestJson('/organization/result-files', { method: 'PUT', orgId, body })
}

export function setMailAccess(orgId: string, mode: MailAccessMode): Promise<ActiveOrganization> {
  const body: MailAccessSetting = { mode }
  return requestJson('/organization/mail-access', { method: 'PUT', orgId, body })
}

export function setCalendarAccess(
  orgId: string,
  mode: CalendarAccessMode,
): Promise<ActiveOrganization> {
  return requestJson('/organization/calendar-access', { method: 'PUT', orgId, body: { mode } })
}

/** Spec 041 (FR-15, FR-18): needs `mail:manage_sending`. */
export function getMailSending(orgId: string): Promise<MailSendingSetting> {
  return requestJson('/organization/mail-sending', { orgId })
}

export function setMailSending(
  orgId: string,
  setting: MailSendingSetting,
): Promise<MailSendingSetting> {
  return requestJson('/organization/mail-sending', { method: 'PUT', orgId, body: setting })
}

/** Spec 045 (FR-11, FR-12): needs `mail:manage_sending`. */
export function getOrganizationRules(orgId: string): Promise<OrganizationRules> {
  return requestJson('/organization/mail-rules', { orgId })
}

/** Closed: every rule ends. */
export function allowRules(orgId: string, allowed: boolean): Promise<OrganizationRules> {
  return requestJson('/organization/mail-rules', { method: 'PUT', orgId, body: { allowed } })
}

export function stopOrganizationRules(orgId: string): Promise<OrganizationRules> {
  return requestJson('/organization/mail-rules/stop-all', { method: 'POST', orgId })
}

// --- The web (spec 037, ADR-0029) --------------------------------------------------------------

/** `sites`: those that are refused or, with `only_listed`, the only ones. */
export interface WebSetting {
  enabled: boolean
  only_listed: boolean
  sites: string[]
}
/** `available`: the platform has a search engine. */
export interface WebSettings extends WebSetting {
  available: boolean
}
export function getWebSettings(orgId: string): Promise<WebSettings> {
  return requestJson('/organization/web', { orgId })
}
/** The whole setting; what is typed (`https://www.x.fr/y`) comes back as the site it means. */
export function setWebSettings(orgId: string, setting: WebSetting): Promise<WebSettings> {
  return requestJson('/organization/web', { method: 'PUT', orgId, body: setting })
}

// --- Browser copilot (spec 042, ADR-0027) ------------------------------------------------------
//
// These routes are those of Forge, with the session. The routes of the extension itself, opened by
// the link of a browser, are in `src/extension/copilotApi.ts`.

export type CopilotAccess = 'off' | 'standard' | 'confidential'
/** The code that the page hands to the extension of this browser: once, within two minutes. */
export interface CopilotLinkCode {
  id: string
  code: string
  expires_at: string
}
export interface CopilotLink {
  id: string
  name: string
  created_at: string
  last_used_at: string
  /** Said once, when it was linked (spec 043). */
  may_act: boolean
}
/** Where the copilot may act (spec 043): these sites only, without their sub-domains. */
export interface CopilotActionsSetting {
  enabled: boolean
  sites: string[]
}

export function setCopilotAccess(orgId: string, access: CopilotAccess): Promise<ActiveOrganization> {
  return requestJson('/organization/copilot', { method: 'PUT', orgId, body: { access } })
}
export async function getCopilotSites(orgId: string): Promise<string[]> {
  return (await requestJson<{ sites: string[] }>('/organization/copilot/sites', { orgId })).sites
}
/** The whole list; what is typed (`https://www.x.fr/y`) comes back as the site it means (`x.fr`). */
export async function setCopilotSites(orgId: string, sites: string[]): Promise<string[]> {
  const body = { sites }
  return (
    await requestJson<{ sites: string[] }>('/organization/copilot/sites', { method: 'PUT', orgId, body })
  ).sites
}
export function getCopilotActions(orgId: string): Promise<CopilotActionsSetting> {
  return requestJson('/organization/copilot/actions', { orgId })
}
export function setCopilotActions(
  orgId: string,
  setting: CopilotActionsSetting,
): Promise<CopilotActionsSetting> {
  return requestJson('/organization/copilot/actions', { method: 'PUT', orgId, body: setting })
}
/** My linked browsers, whatever the organization. */
export function listCopilotLinks(): Promise<CopilotLink[]> {
  return requestJson('/copilot/links')
}
/** 409 `copilot_links_limit` beyond five. */
export function createCopilotLink(
  name: string,
  challenge: string,
  may_act: boolean,
): Promise<CopilotLinkCode> {
  return requestJson('/copilot/links', { method: 'POST', body: { name, challenge, may_act } })
}
export function cutCopilotLink(linkId: string): Promise<void> {
  return requestVoid('/copilot/links/' + id(linkId), { method: 'DELETE' })
}

// --- Knowledge bases (spec 004, in the active organization) ----------------------------------
//
// Refusals: 404 `knowledge_base_not_found` for a base of another organization, that does not
// exist, or that a Member of the organization does not belong to (identical answers); 403
// `not_a_knowledge_base_member` for an Owner or Admin of the organization who is not a member; 403
// `permission_denied` for a member without the base permission, and for a Guest.

/** My bases, with my role, their level and their number of documents (`knowledge_bases:use`). */
export function listKnowledgeBases(orgId: string): Promise<KnowledgeBaseSummary[]> {
  return requestJson('/knowledge-bases', { orgId })
}

/** Creates a base, of which I become the only Owner; the level has no default (FR-55). */
export function createKnowledgeBase(
  orgId: string,
  name: string,
  level: KnowledgeBaseLevel,
): Promise<KnowledgeBaseDetail> {
  const body: KnowledgeBaseCreate = { name, level }
  return requestJson('/knowledge-bases', { method: 'POST', orgId, body })
}

/** Every base of the organization, metadata only (`knowledge_bases:administer`, FR-10). */
export function listKnowledgeBasesForAdministration(
  orgId: string,
): Promise<KnowledgeBaseAdminItem[]> {
  return requestJson('/knowledge-bases/administration', { orgId })
}

export function getKnowledgeBase(orgId: string, kbId: string): Promise<KnowledgeBaseDetail> {
  return requestJson(`/knowledge-bases/${id(kbId)}`, { orgId })
}

export function renameKnowledgeBase(
  orgId: string,
  kbId: string,
  name: string,
): Promise<KnowledgeBaseDetail> {
  const body: KnowledgeBaseRename = { name }
  return requestJson(`/knowledge-bases/${id(kbId)}`, { method: 'PATCH', orgId, body })
}

/**
 * `kb:manage`, or `knowledge_bases:administer`: a member gets the base's detail, an administrator
 * who is not a member its administration view (FR-13: never « my role » nor any document).
 */
export function changeKnowledgeBaseLevel(
  orgId: string,
  kbId: string,
  level: KnowledgeBaseLevel,
): Promise<KnowledgeBaseDetail | KnowledgeBaseAdminItem> {
  const body: KnowledgeBaseLevelUpdate = { level }
  return requestJson(`/knowledge-bases/${id(kbId)}/level`, { method: 'PUT', orgId, body })
}

/** Deletes the base, its documents, their originals and passages (FR-3). */
export function deleteKnowledgeBase(orgId: string, kbId: string): Promise<void> {
  return requestVoid(`/knowledge-bases/${id(kbId)}`, { method: 'DELETE', orgId })
}

export function listKnowledgeBaseMembers(
  orgId: string,
  kbId: string,
): Promise<KnowledgeBaseMember[]> {
  return requestJson(`/knowledge-bases/${id(kbId)}/members`, { orgId })
}

/**
 * Adds a member by email: 409 `already_a_member`; 422 `member_not_eligible`, the same answer for
 * a role that a Guest may not have (they may only be a Reader, spec 009), an unknown address and a
 * person of another organization (FR-6).
 */
export function addKnowledgeBaseMember(
  orgId: string,
  kbId: string,
  email: string,
  role: KnowledgeBaseRole,
): Promise<KnowledgeBaseMember> {
  const body: KnowledgeBaseMemberAdd = { email, role }
  return requestJson(`/knowledge-bases/${id(kbId)}/members`, { method: 'POST', orgId, body })
}

/**
 * 404 `member_not_found`; 422 `member_not_eligible` (a Guest stays a Reader); 409
 * `last_knowledge_base_owner`.
 */
export function changeKnowledgeBaseMemberRole(
  orgId: string,
  kbId: string,
  userId: string,
  role: KnowledgeBaseRole,
): Promise<KnowledgeBaseMember> {
  const body: KnowledgeBaseMemberUpdate = { role }
  return requestJson(`/knowledge-bases/${id(kbId)}/members/${id(userId)}`, {
    method: 'PUT',
    orgId,
    body,
  })
}

/** 409 `last_knowledge_base_owner`. */
export function removeKnowledgeBaseMember(
  orgId: string,
  kbId: string,
  userId: string,
): Promise<void> {
  return requestVoid(`/knowledge-bases/${id(kbId)}/members/${id(userId)}`, {
    method: 'DELETE',
    orgId,
  })
}

// --- Documents (spec 004) ----------------------------------------------------------------------

export interface DocumentPageOptions {
  /** `next_before` of the previous page. */
  before?: string
  /** 1 to 100 (50 by default). */
  limit?: number
}

/** Newest first, with the counts of every status in the whole base (`kb:read`). */
export function listDocuments(
  orgId: string,
  kbId: string,
  { before, limit }: DocumentPageOptions = {},
): Promise<DocumentPage> {
  return requestJson(`/knowledge-bases/${id(kbId)}/documents`, { orgId, query: { before, limit } })
}

/**
 * Uploads ONE file (`kb:write`): the body is the file itself (`application/octet-stream`), its
 * name in `X-File-Name` (UTF-8, percent-encoded by `encodeURIComponent`), and the number of files
 * of the whole upload in `X-Upload-Batch-Size` (a folder is a series of such requests, R2). Returns
 * the document `pending`. Refusals: 409 `duplicate_name` / `duplicate_content` (with
 * `existingDocument`) / `storage_full`, 411, 413 `file_too_large`, 415 `unsupported_format`, 422
 * `file_type_mismatch` / `invalid_text_file` / `invalid_file_name` / `too_many_files`. `signal`
 * cancels the transfer (the abort is rethrown as is, never an `ApiError`).
 */
export function uploadDocument(
  orgId: string,
  kbId: string,
  file: File,
  batchSize: number,
  signal?: AbortSignal,
): Promise<Document> {
  return requestJson(`/knowledge-bases/${id(kbId)}/documents`, {
    method: 'POST',
    orgId,
    file,
    headers: {
      // `File.name` is a USVString (no lone surrogate): `encodeURIComponent` cannot throw.
      'X-File-Name': encodeURIComponent(file.name),
      'X-Upload-Batch-Size': String(batchSize),
    },
    signal,
  })
}

/** `kb:write`: 404 `document_not_found`. */
export function deleteDocument(orgId: string, kbId: string, documentId: string): Promise<void> {
  return requestVoid(`/knowledge-bases/${id(kbId)}/documents/${id(documentId)}`, {
    method: 'DELETE',
    orgId,
  })
}

/**
 * The original file, as a `Blob` (`kb:read`): the server always sends it as an attachment of type
 * `application/octet-stream`, never to be shown inline. 404 `document_not_found` when it was
 * deleted, or destroyed for a dangerous content.
 */
export async function downloadOriginal(
  orgId: string,
  kbId: string,
  documentId: string,
): Promise<Blob> {
  const res = await request(`/knowledge-bases/${id(kbId)}/documents/${id(documentId)}/original`, {
    orgId,
  })
  return res.blob()
}

// --- Search and citations (spec 004) -----------------------------------------------------------

/**
 * Direct search (FR-40, `knowledge_bases:use` and `kb:read` on each base): a POST, so that the
 * query never goes in a URL. 503 `embedding_model_unavailable` when the local models are down.
 */
export function searchKnowledgeBases(
  orgId: string,
  search: SearchRequest,
  signal?: AbortSignal,
): Promise<SearchResults> {
  return requestJson('/knowledge-bases/search', { method: 'POST', orgId, body: search, signal })
}

/**
 * Opens citation `n` of one of my answers (FR-49): rights are checked again at EVERY call (never
 * cached here). `available` (with the passage, read at this instant), `document_deleted` or
 * `access_removed` (no text). An Owner or Admin of the organization who is not a member of the
 * base gets 403 `not_a_knowledge_base_member`, thrown as an `ApiError` like any refusal (Note
 * après T054); 404 `conversation_not_found` / `citation_not_found`.
 */
export function openCitation(
  orgId: string,
  conversationId: string,
  messageId: string,
  n: number,
): Promise<CitationView> {
  return requestJson(
    `/conversations/${id(conversationId)}/messages/${id(messageId)}/citations/${id(String(n))}`,
    { orgId },
  )
}

// --- My Google Drive (spec 006): mine, whatever the active organization -------------------------

/** Always allowed: the status of my own connection (FR-8). */
export function getDriveConnection(): Promise<DriveConnection> {
  return requestJson('/drive/connection')
}

/**
 * « Connect my Drive » (FR-1, `drive:connect` somewhere): prepares the authorization; the browser
 * then navigates to `DRIVE_AUTHORIZE_URL`. 403 `permission_denied`, 503 `drive_unavailable`.
 */
export function startDriveAuthorization(): Promise<void> {
  return requestVoid('/drive/authorizations', { method: 'POST' })
}

/** Always allowed and idempotent (FR-9): my token is destroyed at once. */
export function disconnectDrive(): Promise<void> {
  return requestVoid('/drive/connection', { method: 'DELETE' })
}

/** Spec 022: my authorization to send results to Google, whatever the active organization. */
export function getDriveExportConnection(): Promise<DriveExportConnection> {
  return requestJson('/drive/export-connection')
}

/**
 * Prepares the authorization to send (FR-17); the window opened apart then goes to
 * `DRIVE_EXPORT_AUTHORIZE_URL`. 403 `permission_denied`, 503 `drive_unavailable`.
 */
export function startDriveExportAuthorization(): Promise<void> {
  return requestVoid('/drive/export-authorizations', { method: 'POST' })
}

/** Removes my authorization to send, here and at Google (FR-20); my Drive connection stays. */
export function removeDriveExportConnection(): Promise<void> {
  return requestVoid('/drive/export-connection', { method: 'DELETE' })
}

export function getMailConnection(): Promise<MailConnection> {
  return requestJson('/drive/mail-connection')
}

export function startMailAuthorization(): Promise<void> {
  return requestVoid('/drive/mail-authorizations', { method: 'POST' })
}

export function removeMailConnection(): Promise<void> {
  return requestVoid('/drive/mail-connection', { method: 'DELETE' })
}

export function getCalendarConnection(): Promise<CalendarConnection> {
  return requestJson('/drive/calendar-connection')
}

export function startCalendarAuthorization(): Promise<void> {
  return requestVoid('/drive/calendar-authorizations', { method: 'POST' })
}

export function removeCalendarConnection(): Promise<void> {
  return requestVoid('/drive/calendar-connection', { method: 'DELETE' })
}

/** Spec 041: my authorization to send from my Gmail, which reads nothing. */
export function getMailSendingConnection(): Promise<MailConnection> {
  return requestJson('/drive/mail-sending-connection')
}

export function startMailSendingAuthorization(): Promise<void> {
  return requestVoid('/drive/mail-sending-authorizations', { method: 'POST' })
}

export function removeMailSendingConnection(): Promise<void> {
  return requestVoid('/drive/mail-sending-connection', { method: 'DELETE' })
}

/**
 * The folders I can open, read with my own token (FR-60); `folderId` goes with `folder` only. 409
 * `drive_not_connected` / `drive_reconnect_required`, 404 `drive_folder_not_found`, 503
 * `drive_unavailable` / `drive_unreachable`.
 */
export function listDriveFolders(
  location: DriveFolderLocation,
  folderId?: DriveId,
  signal?: AbortSignal,
): Promise<DriveFolderList> {
  return requestJson('/drive/folders', { query: { location, id: folderId }, signal })
}

// --- A file of my Drive in a discussion (spec 053) ---

export type DriveFileLocation = 'recent' | DriveFolderLocation | 'search'
export interface DriveFileView {
  id: DriveId
  name: string
  /** What it is read as; null: Forge does not read it. */
  media_type: MediaType | null
  size_bytes: number | null
  modified_at: string | null
  problem: 'format' | 'too_large' | null
}
export interface DriveFiles {
  folders: DriveFolder[]
  files: DriveFileView[]
  /** There are others, not listed. */
  more: boolean
}
export interface DriveFileChoice {
  file_id: DriveId
  level: AttachmentLevel
}
export interface DriveOrigin {
  source: 'google_drive'
  file_id: string
  name: string
  version: string | null
  modified_at: string | null
  taken_at: string
}

export function browseDriveFiles(
  location: DriveFileLocation,
  place: { id?: DriveId; name?: string } = {},
  signal?: AbortSignal,
): Promise<DriveFiles> {
  return requestJson('/drive/files', { query: { location, ...place }, signal })
}
export function takeDriveFile(orgId: string, target: AttachmentTarget, choice: DriveFileChoice,
  signal?: AbortSignal): Promise<AttachmentAdded> {
  const { path, query } = attachmentsOf(target)
  return requestJson(`${path}/drive`, { method: 'POST', orgId, body: choice, query, signal })
}

// --- Drive folders mounted on a base (spec 006) --------------------------------------------------

const mountsPath = (kbId: string) => `/knowledge-bases/${id(kbId)}/drive-mounts`
const mountPath = (kbId: string, mountId: string) => `${mountsPath(kbId)}/${id(mountId)}`

/** `kb:read`: folder names, holders, states and counters; never the name of a file. */
export function listDriveMounts(orgId: string, kbId: string): Promise<DriveMountList> {
  return requestJson(mountsPath(kbId), { orgId })
}

/**
 * Mounts a folder that I can open (`kb:write`), of which I become the holder. 404
 * `drive_folder_not_found`, 409 `drive_not_connected` / `drive_reconnect_required` /
 * `drive_mount_overlap` / `drive_mount_limit`, 422 `drive_root_not_allowed`, 503.
 */
export function createDriveMount(
  orgId: string,
  kbId: string,
  folderId: DriveId,
): Promise<DriveMount> {
  const body: DriveMountRequest = { folder_id: folderId }
  return requestJson(mountsPath(kbId), { method: 'POST', orgId, body })
}

/** `kb:write`: its documents are deleted for good; nothing changes in Drive (FR-14). */
export function deleteDriveMount(orgId: string, kbId: string, mountId: string): Promise<void> {
  return requestVoid(mountPath(kbId, mountId), { method: 'DELETE', orgId })
}

/** `kb:write`: 409 `drive_mount_suspended` (`reason`), 429 `drive_sync_too_soon`
 * (`retryAfterSeconds`). */
export function syncDriveMount(
  orgId: string,
  kbId: string,
  mountId: string,
): Promise<DriveSyncRequest> {
  return requestJson(`${mountPath(kbId, mountId)}/sync`, { method: 'POST', orgId })
}

/** `kb:write`: I become the holder of a suspended mount whose folder I can open (FR-17). */
export function takeOverDriveMount(
  orgId: string,
  kbId: string,
  mountId: string,
): Promise<DriveMount> {
  return requestJson(`${mountPath(kbId, mountId)}/takeover`, { method: 'POST', orgId })
}

export interface DriveFilePageOptions {
  /** `next_offset` of the previous page (0 by default). */
  offset?: number
  /** 1 to 20 (20 by default). */
  limit?: number
}

/** `kb:read`: the files that I may open in Drive now, and nothing about the others (FR-61). */
export function listDriveFiles(
  orgId: string,
  kbId: string,
  mountId: string,
  { offset, limit }: DriveFilePageOptions = {},
): Promise<DriveFilePage> {
  return requestJson(`${mountPath(kbId, mountId)}/files`, { orgId, query: { offset, limit } })
}

/**
 * `kb:read`: the identifier of the file of a Drive document, if I may open it in Drive now; the
 * link itself is built by `driveOpenUrl` (lib/drive.ts). 404 `document_not_found`.
 */
export function getDriveLink(
  orgId: string,
  kbId: string,
  documentId: string,
): Promise<DriveLinkView> {
  return requestJson(`/knowledge-bases/${id(kbId)}/documents/${id(documentId)}/drive-link`, {
    orgId,
  })
}

/** External MCP server contracts (spec 024). */
export type ToolServerLevel = 'standard' | 'confidential'
export type ToolKind = 'read' | 'action'
export type ToolUnusableReason =
  | 'name_invalid'
  | 'name_reserved'
  | 'description_too_long'
  | 'schema_too_long'
  | 'schema_unsupported'
/** Spec 056: one key for everyone, or the account of each person. */
export type ToolSignIn = 'shared' | 'person'
/** Mine, at a server where each person connects. */
export type ToolConnection = 'none' | 'connected' | 'reconnect'
export interface ToolServerInput {
  name: string
  url: string
  level: ToolServerLevel
  secret?: string | null
  /** Found in the registry (spec 054): the server checks it against its entry. */
  registry_name?: string | null
  sign_in?: ToolSignIn
  /** The application declared at the publisher (spec 056), when it needs one. */
  client_id?: string | null
  client_secret?: string | null
}
export type ToolServerUpdate = Partial<Pick<ToolServerInput, 'name' | 'url' | 'level'>> & {
  disabled?: boolean
}
/** Spec 054 (FR-10): computed by the server from its last real test. */
export type ToolServerState = 'configured' | 'connected' | 'expired' | 'disabled'
export interface ToolSetting {
  open: boolean
  kind: ToolKind
  fingerprint: string
}
export interface ToolVersion {
  description: string
  input_schema_text: string
  fingerprint: string
}
export interface ToolView extends ToolVersion {
  name: string
  declares_read_only: boolean | null
  present: boolean
  unusable_reason: ToolUnusableReason | null
  open: boolean
  kind: ToolKind
  changed: boolean
  approved: ToolVersion | null
}
export interface ToolServerChoice {
  id: string
  name: string
  host: string
  level: ToolServerLevel
  tools: { name: string; description: string; kind: ToolKind }[]
  /** null: one key serves everyone. */
  connection: ToolConnection | null
}
export interface ToolServerAdmin extends Omit<ToolServerChoice, 'tools'> {
  url: string
  secret_set: boolean
  host_allowed: boolean
  tools: ToolView[]
  state: ToolServerState
  disabled: boolean
  tested_at: string | null
  test: 'connected' | 'unauthorized' | 'unreachable' | 'incompatible' | null
  /** What it also declares, that Forge does not use; null: none, or not known. */
  resource_count: number | null
  prompt_count: number | null
  registry: {
    name: string
    version_added: string | null
    version: string | null
    withdrawn: boolean
  } | null
  sign_in: ToolSignIn
  /** What each person is asked to agree to; untrusted. */
  scopes: string[]
}

// --- The official MCP registry, copied (spec 054) ---

export type RegistryServerState = 'discovered' | 'verified' | ToolServerState
/** Its texts come from whoever published it: text only. */
export interface RegistryServer {
  name: string
  title: string
  description: string
  version: string
  url: string
  host: string
  needs_secret: boolean
  deprecated: boolean
  published_at: string
  state: RegistryServerState
  server_id: string | null
  same_address: string[]
}
export interface RegistryServers {
  available: boolean
  update: {
    /** The last update that worked. */
    updated_at: string | null
    running: boolean
    problem: 'unreachable' | 'unreadable' | 'too_large' | null
    servers: number
    left_out: number
  }
  servers: RegistryServer[]
  total: number
  page: number
  has_more: boolean
}
/** The local copy: nothing that is typed leaves Forge. */
export function searchRegistry(
  orgId: string,
  q: string,
  page = 1,
  signal?: AbortSignal,
): Promise<RegistryServers> {
  return requestJson('/tool-servers/registry', { orgId, query: { q, page }, signal })
}
export function updateRegistry(orgId: string): Promise<RegistryServers> {
  return requestJson('/tool-servers/registry/update', { method: 'POST', orgId })
}
/** A tool published at Hugging Face (spec 062). Its texts come from whoever published it. */
export type DiscoveredServer = Pick<
  RegistryServer,
  'name' | 'title' | 'description' | 'url' | 'host' | 'state' | 'server_id'
>
/** The words go to Hugging Face, and nothing else. */
export function discoverToolServers(
  orgId: string,
  words: string,
  signal?: AbortSignal,
): Promise<{ servers: DiscoveredServer[] }> {
  return requestJson('/tool-servers/discovery', { method: 'POST', orgId, body: { words }, signal })
}
export interface ToolServersAdmin {
  available: boolean
  allowed_hosts: string[]
  max_servers: number
  /** To copy at a publisher that needs an application. */
  redirect_uri: string | null
  servers: ToolServerAdmin[]
}
export interface ToolServerChoices {
  available: boolean
  servers: ToolServerChoice[]
}
export function listToolServers(orgId: string): Promise<ToolServersAdmin> {
  return requestJson('/tool-servers/manage', { orgId })
}
export function listToolServerChoices(orgId: string): Promise<ToolServerChoices> {
  return requestJson('/tool-servers', { orgId })
}
export function createToolServer(orgId: string, body: ToolServerInput): Promise<ToolServerAdmin> {
  return requestJson('/tool-servers', { method: 'POST', orgId, body })
}
/** Goes to the publisher: the browser opens it once `startToolServerConnection` is done. */
export const TOOL_SERVER_AUTHORIZE_URL = '/api/tool-servers/authorize'
export function startToolServerConnection(orgId: string, serverId: string): Promise<void> {
  return requestVoid(`/tool-servers/${id(serverId)}/authorizations`, { method: 'POST', orgId })
}
export function removeToolServerConnection(orgId: string, serverId: string): Promise<void> {
  return requestVoid(`/tool-servers/${id(serverId)}/connection`, { method: 'DELETE', orgId })
}
export function updateToolServer(orgId: string, serverId: string, body: ToolServerUpdate): Promise<ToolServerAdmin> {
  return requestJson(`/tool-servers/${id(serverId)}`, { method: 'PATCH', orgId, body })
}
export function deleteToolServer(orgId: string, serverId: string): Promise<void> {
  return requestVoid(`/tool-servers/${id(serverId)}`, { method: 'DELETE', orgId })
}
export function replaceToolServerSecret(orgId: string, serverId: string, secret: string): Promise<void> {
  return requestVoid(`/tool-servers/${id(serverId)}/secret`, { method: 'PUT', orgId, body: { secret } })
}
export function clearToolServerSecret(orgId: string, serverId: string): Promise<void> {
  return requestVoid(`/tool-servers/${id(serverId)}/secret`, { method: 'DELETE', orgId })
}
export function refreshToolServer(orgId: string, serverId: string): Promise<ToolServerAdmin> {
  return requestJson(`/tool-servers/${id(serverId)}/refresh`, { method: 'POST', orgId })
}
export function setToolServerTool(orgId: string, serverId: string, toolName: string, body: ToolSetting): Promise<ToolServerAdmin> {
  return requestJson(`/tool-servers/${id(serverId)}/tools/${id(toolName)}`, { method: 'PUT', orgId, body })
}

export interface ToolServerIdentity {
  name: string
  host: string
}
export interface ToolServerMetadata extends ToolServerIdentity {
  id: string
}
export interface ExternalArgument {
  name: string
  value: string
}
const EXTERNAL_OUTCOMES = [
  'succeeded', 'truncated', 'timed_out', 'failed', 'refused_by_limit', 'refused_by_person',
  'withdrawn', 'expired', 'awaiting_confirmation',
] as const
export type ExternalCallOutcome = (typeof EXTERNAL_OUTCOMES)[number]
export type ExternalCallEvent = {
  call_id: string
  tool: string
  kind: ToolKind
  arguments: ExternalArgument[]
} & ({ status: 'sent' } | { status: 'ended'; outcome: ExternalCallOutcome })
export interface ConfirmationEvent {
  confirmation_id: string
  server: ToolServerIdentity
  tool: string
  description: string
  arguments: ExternalArgument[]
  expires_at: string
}
export type ConfirmationDecision = 'approve' | 'refuse'

function toExternalArguments(value: unknown): ExternalArgument[] | null {
  return toList(value, (item) => {
    if (!isObject(item) || typeof item.name !== 'string' || typeof item.value !== 'string') return null
    return { name: item.name, value: item.value }
  })
}
function toExternalCall(payload: Record<string, unknown>): StreamEvent | null {
  const { call_id, tool, kind, status } = payload
  const args = toExternalArguments(payload.arguments)
  if (
    typeof call_id !== 'string' || typeof tool !== 'string' ||
    (kind !== 'read' && kind !== 'action') || args === null
  ) return null
  if (status === 'sent' && (payload.outcome === undefined || payload.outcome === null)) {
    return { type: 'external_call', call_id, tool, kind, arguments: args, status }
  }
  const outcome = EXTERNAL_OUTCOMES.find((value) => value === payload.outcome)
  if (status !== 'ended' || outcome === undefined) return null
  return { type: 'external_call', call_id, tool, kind, arguments: args, status, outcome }
}
function toConfirmation(payload: Record<string, unknown>): StreamEvent | null {
  const { confirmation_id, server, tool, description, expires_at } = payload
  const args = toExternalArguments(payload.arguments)
  if (
    typeof confirmation_id !== 'string' || !isObject(server) ||
    typeof server.name !== 'string' || typeof server.host !== 'string' ||
    typeof tool !== 'string' || typeof description !== 'string' ||
    typeof expires_at !== 'string' || !Number.isFinite(Date.parse(expires_at)) || args === null
  ) return null
  return {
    type: 'confirmation', confirmation_id, server: { name: server.name, host: server.host },
    tool, description, arguments: args, expires_at,
  }
}
export function decideToolConfirmation(orgId: string, confirmationId: string, decision: ConfirmationDecision, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
  return streamEvents(`/tool-confirmations/${id(confirmationId)}`, orgId, { decision }, toStreamEvent, signal)
}

/** Personal conversation history (spec 014). */
export interface HistoryCursor {
  last_message_at: string
  id: string
}
export interface ConversationQuery {
  words: string
  after: HistoryCursor | null
}
export interface HistoryAgentRef {
  kind: 'assistant' | 'rag' | 'analyst' | 'mission' | 'configured' | 'forge'
  name: string | null
}
export interface ConversationEntry {
  id: string
  title: string
  agent: HistoryAgentRef
  last_message_at: string
}
export interface ConversationPage {
  entries: ConversationEntry[]
  next: HistoryCursor | null
  retention_days: number
  deletable_count: number
}
export interface ConversationBases {
  readable: number
  total: number
  names: string[] | null
  /** Spec 040: those that a discussion with « Forge » searches now. */
  ids?: string[] | null
}
export type ConversationContinuation =
  | { possible: true; reason: null }
  | { possible: false; reason: 'model_unavailable' | 'agent_unavailable' | 'page_only' }
export type PastAnswer =
  | { status: 'shown'; text: string; outcome: RagOutcome | null; citations: CitedSource[];
      message_id: string | null; blocks: GivenBlock[]; limits: AnalysisLimit[];
      /** Spec 042: the numbers that cite the page of a browser, which was not kept. */
      page_sources: number[]
      /** Spec 035: those of a Mission. */
      calculations: CalculationRef[]
      /** Spec 037: of a Mission, what left for the web and the pages cited. */
      web: WebUse | null
      /** Spec 044: of a Mission, what it cites from outside Forge; `items` without their titles. */
      outside: OutsideUse | null }
  | { status: 'hidden' | 'stopped' | 'none' }
/** Spec 040: how a message of a discussion with « Forge » was answered. */
export type MessageMode = ChoiceMode | 'agent' | 'action'
export interface HistoryExchange {
  position: number
  question: string
  answer: PastAnswer
  /** Spec 042: the site of the page shared with the question; untrusted, plain text only. */
  page_site: string | null
  /** Spec 033: what the message prepared, without its offer (`getMission`). */
  mission?: MissionView | null
  /** Spec 040: of a discussion with « Forge » only. */
  mode?: MessageMode | null
  model?: ModelRef | null
  /** The shared agent that answered; its name is null once I may not use it. */
  agent?: { id: string | null; name: string | null } | null
  /** The screen that was opened; what then happened there is not known. */
  action?: { kind: ActionKind; screen: ForgeScreen | null } | null
}
export interface ExchangePage {
  exchanges: HistoryExchange[]
  has_older: boolean
}
export interface ConversationView extends ConversationEntry, ExchangePage {
  configured_agent_id: string | null
  model: ModelRef
  /** Forge chose the model (spec 038). */
  automatic: boolean
  knowledge_bases: ConversationBases | null
  /** Spec 040: something confidential was read in this discussion with « Forge ». */
  confidential?: boolean
  continuation: ConversationContinuation
}
export function listConversations(orgId: string, query: ConversationQuery): Promise<ConversationPage> {
  return requestJson('/conversations/list', {method: 'POST', orgId, body: query})
}
export function readConversation(orgId: string, conversationId: string): Promise<ConversationView> {
  return requestJson('/conversations/' + id(conversationId), {orgId})
}
export function readOlderExchanges(orgId: string, conversationId: string, before: number): Promise<ExchangePage> {
  return requestJson('/conversations/' + id(conversationId) + '/exchanges', {orgId, query: {before: String(before)}})
}
export function renameConversation(orgId: string, conversationId: string, title: string): Promise<ConversationEntry> {
  return requestJson('/conversations/' + id(conversationId) + '/title', {method: 'PUT', orgId, body: {title}})
}
export function deleteConversation(orgId: string, conversationId: string): Promise<void> {
  return requestVoid('/conversations/' + id(conversationId), {method: 'DELETE', orgId})
}
export function deleteConversations(orgId: string): Promise<{deleted: number}> {
  return requestJson('/conversations', {method: 'DELETE', orgId})
}

export type HistoryEntry = ConversationEntry
export type HistoryPage = ConversationPage
export function listHistory(orgId: string, words = '', after: HistoryCursor | null = null, signal?: AbortSignal): Promise<HistoryPage> {
  return requestJson('/conversations/list', { method: 'POST', orgId, body: { words, after }, signal })
}

export type AttachmentLevel = 'standard' | 'confidential'
/** Spec 047: read during its upload and forgotten at `expires_at`, or indexed by the worker. */
export type AttachmentReading = 'immediate' | 'indexed'
export interface Attachment {
  id: string
  name: string
  media_type: MediaType
  size_bytes: number
  level: AttachmentLevel
  status: DocumentStatus
  error_reason: DocumentErrorReason | null
  page_count: number | null
  created_at: string
  reading: AttachmentReading
  /** Exactly for an immediate one. */
  expires_at: string | null
  /** Spec 028: a ready image. */
  preview?: AttachmentPreview | null
  /** Spec 051 (FR-8): a public file. */
  origin?: Origin | null
}
export interface AttachmentVolume { used_bytes: number; limit_bytes: number }
export interface AttachmentList { attachments: Attachment[]; volume: AttachmentVolume }
export interface AttachmentAdded {
  conversation: { id: string; model: ModelRef }
  attachment: Attachment
}
export interface AttachmentRefreshed {
  changed: boolean
  attachment: Attachment
}
export type AttachmentTarget =
  | { kind: 'conversation'; conversationId: string }
  /** `forge` (spec 040): a discussion with « Forge » instead of a conversation with `rag`. */
  | { kind: 'rag'; knowledgeBaseIds: string[]; modelId?: string; forge?: boolean }
  | { kind: 'configured'; agentId: string; modelId?: string }

function attachmentsOf(target: AttachmentTarget) {
  const path = target.kind === 'conversation'
    ? `/conversations/${id(target.conversationId)}/attachments`
    : target.kind === 'rag' ? '/agents/rag/attachments'
      : `/configured-agents/${id(target.agentId)}/attachments`
  const query = target.kind === 'conversation' ? undefined : {
    model_id: target.modelId,
    knowledge_base_ids: target.kind === 'rag' ? target.knowledgeBaseIds : undefined,
    forge: target.kind === 'rag' ? queryFlag(target.forge) : undefined,
  }
  return { path, query }
}

export function uploadAttachment(orgId: string, target: AttachmentTarget, file: File,
  level: AttachmentLevel, reading: AttachmentReading, signal?: AbortSignal): Promise<AttachmentAdded> {
  const { path, query } = attachmentsOf(target)
  return requestJson(path, { method: 'POST', orgId, file, query, signal,
    headers: { 'X-File-Name': encodeURIComponent(file.name), 'X-Attachment-Level': level,
      'X-Attachment-Reading': reading } })
}

// --- Public data (spec 051): `app/schemas/public_data.py` --------------------------------------
//
// Everything the service says is untrusted: React text only.

export const PUBLIC_DATA_SITE = 'https://www.data.gouv.fr/'
/** Where a public file comes from, as Forge read it when it took the file. */
export interface PublicOrigin {
  source: 'data.gouv.fr'
  publisher: string | null
  dataset: string
  /** On `PUBLIC_DATA_SITE`. */
  address: string | null
  updated_at: string | null
  license: string | null
  taken_at: string
  /** What takes it again; absent from what was taken before the spec 053. */
  dataset_id?: string | null
  file_id?: string | null
}
export interface PublicDatasetHit {
  id: string
  title: string
  publisher: string | null
}
export interface PublicDatasets {
  total: number
  page: number
  has_more: boolean
  datasets: PublicDatasetHit[]
}
/** Why Forge cannot take a file; it may still be opened on data.gouv.fr. */
export type PublicFileProblem = 'format' | 'elsewhere' | 'too_large'
export interface PublicFile {
  id: string
  title: string
  format: string | null
  /** About. */
  size_bytes: number | null
  problem: PublicFileProblem | null
}
export interface PublicDataset extends PublicDatasetHit {
  description: string
  updated_at: string | null
  license: string | null
  address: string | null
  files: PublicFile[]
}
/** No column: the service has no table for this file, which may still be taken. */
export interface PublicPreview {
  columns: string[]
  rows: string[][]
  total_rows: number | null
}
export interface PublicFileChoice {
  dataset_id: string
  file_id: string
}

export function getPublicDataStatus(orgId: string): Promise<{ answers: boolean }> {
  return requestJson('/public-data/status', { orgId })
}
/** `query` leaves Forge, and nothing else (FR-9). */
export function searchPublicData(orgId: string, query: string, page = 1): Promise<PublicDatasets> {
  return requestJson('/public-data/search', { method: 'POST', orgId, body: { query, page } })
}
export function getPublicDataset(orgId: string, datasetId: string): Promise<PublicDataset> {
  return requestJson(`/public-data/datasets/${id(datasetId)}`, { orgId })
}
export function previewPublicFile(orgId: string, fileId: string): Promise<PublicPreview> {
  return requestJson(`/public-data/files/${id(fileId)}/preview`, { orgId })
}
export function takePublicFile(orgId: string, target: AttachmentTarget, choice: PublicFileChoice,
  signal?: AbortSignal): Promise<AttachmentAdded> {
  const { path, query } = attachmentsOf(target)
  return requestJson(`${path}/public`, { method: 'POST', orgId, body: choice, query, signal })
}
export function getPublicDataSetting(orgId: string): Promise<{ enabled: boolean }> {
  return requestJson('/organization/public-data', { orgId })
}
export function setPublicData(orgId: string, enabled: boolean): Promise<{ enabled: boolean }> {
  return requestJson('/organization/public-data', { method: 'PUT', orgId, body: { enabled } })
}

// --- Databases (spec 052): `app/schemas/data_sources.py` ---------------------------------------
//
// Names, columns and values come from the database: untrusted, React text only.

export type DataSourceKind = 'postgresql' | 'supabase'
export type DataAudience = 'admins' | 'members' | 'chosen'
export type DataColumnKind = 'number' | 'date' | 'text' | 'boolean'
export type DataTest = 'equal' | 'different' | 'contains' | 'at_least' | 'at_most' | 'empty'
/** `values`: a number or a day (`2026-12-31`) is written as a text. */
export interface DataFilter {
  column: string
  test: DataTest
  values: string[]
}
export type DataEach = 'value' | 'day' | 'week' | 'month' | 'year'
export type DataMeasureKind = 'sum' | 'average' | 'min' | 'max'
export interface DataSummary {
  by: { column: string; each: DataEach }[]
  measures: { does: DataMeasureKind; column: string }[]
}
/** At most 5 filters. Without a summary: the rows themselves. */
export interface DataRequest {
  table_id: string
  filters: DataFilter[]
  summary: DataSummary | null
  timezone: string
}
export interface DataChoice extends DataRequest {
  source_id: string
}
/** `total_rows`: null beyond `max_rows`, which is the most that can be taken. */
export interface DataPreview {
  columns: string[]
  rows: string[][]
  total_rows: number | null
  max_rows: number
}
export interface DataOrigin {
  source: 'database'
  kind: DataSourceKind
  source_id: string
  name: string
  table: string
  request: DataRequest
  rows: number
  taken_at: string
}
/** Where a file that Forge took itself comes from. */
export type Origin = PublicOrigin | DataOrigin | DriveOrigin
export interface DataColumn {
  name: string
  kind: DataColumnKind
}
export interface DataTable {
  id: string
  label: string
  columns: DataColumn[]
}
export interface DataSourceView {
  id: string
  name: string
  kind: DataSourceKind
  level: AttachmentLevel
  tables: DataTable[]
}
/** The password goes with the address, always. */
export interface DataConnection {
  kind: DataSourceKind
  host: string
  port: number
  database: string
  username: string
  password: string
  certificate: string | null
}
export interface DataSourceUpdate {
  name: string
  level: AttachmentLevel
  audience: DataAudience
  /** For `chosen` only. */
  people: string[]
}
export interface DataSourceInput extends DataSourceUpdate {
  connection: DataConnection
}
export interface FoundDataTable {
  schema_name: string
  name: string
  view: boolean
  /** The database itself chooses the rows, for the person who asks. */
  filtered: boolean
  columns: DataColumn[]
}
export interface OpenedDataTable {
  schema_name: string
  name: string
  label: string
  columns: string[]
}
export interface DataTableAdmin extends DataTable {
  schema_name: string
  name: string
}
export interface DataSourceAdmin extends DataSourceUpdate {
  id: string
  kind: DataSourceKind
  host: string
  port: number
  database: string
  username: string
  host_allowed: boolean
  has_certificate: boolean
  tables: DataTableAdmin[]
}
/** `hosts`: `host:port`, as the operator allows them. */
export interface DataSourcesAdmin {
  available: boolean
  hosts: string[]
  max_sources: number
  sources: DataSourceAdmin[]
}

export async function listDataSources(orgId: string): Promise<DataSourceView[]> {
  return (await requestJson<{ sources: DataSourceView[] }>('/data-sources', { orgId })).sources
}
export function previewData(orgId: string, { source_id, ...body }: DataChoice): Promise<DataPreview> {
  return requestJson(`/data-sources/${id(source_id)}/preview`, { method: 'POST', orgId, body })
}
export function takeData(orgId: string, target: AttachmentTarget, choice: DataChoice,
  signal?: AbortSignal): Promise<AttachmentAdded> {
  const { path, query } = attachmentsOf(target)
  return requestJson(`${path}/data`, { method: 'POST', orgId, body: choice, query, signal })
}
/** Its source read again, with my rights of now: the same file, or the one that takes its place. */
export function refreshAttachment(orgId: string, conversationId: string, attachmentId: string,
  signal?: AbortSignal): Promise<AttachmentRefreshed> {
  const path = `/conversations/${id(conversationId)}/attachments/${id(attachmentId)}/refresh`
  return requestJson(path, { method: 'POST', orgId, signal })
}
export function listDataSourcesAdmin(orgId: string): Promise<DataSourcesAdmin> {
  return requestJson('/data-sources/manage', { orgId })
}
export function createDataSource(orgId: string, body: DataSourceInput): Promise<DataSourceAdmin> {
  return requestJson('/data-sources', { method: 'POST', orgId, body })
}
export function updateDataSource(orgId: string, sourceId: string, body: DataSourceUpdate): Promise<DataSourceAdmin> {
  return requestJson(`/data-sources/${id(sourceId)}`, { method: 'PATCH', orgId, body })
}
export function reconnectDataSource(orgId: string, sourceId: string, body: DataConnection): Promise<DataSourceAdmin> {
  return requestJson(`/data-sources/${id(sourceId)}/connection`, { method: 'PUT', orgId, body })
}
export function deleteDataSource(orgId: string, sourceId: string): Promise<void> {
  return requestVoid(`/data-sources/${id(sourceId)}`, { method: 'DELETE', orgId })
}
export function findDataTables(orgId: string, sourceId: string): Promise<{ tables: FoundDataTable[]; more: boolean }> {
  return requestJson(`/data-sources/${id(sourceId)}/tables`, { orgId })
}
export function openDataTables(orgId: string, sourceId: string, tables: OpenedDataTable[]): Promise<DataSourceAdmin> {
  return requestJson(`/data-sources/${id(sourceId)}/tables`, { method: 'PUT', orgId, body: { tables } })
}

// --- Applications (spec 051): `app/schemas/applications.py` ------------------------------------

export type ApplicationKey =
  | 'files'
  | 'result_files'
  | 'public_data'
  | 'web'
  | 'google_drive'
  | 'google_docs'
  | 'gmail'
  | 'google_calendar'
  | 'gmail_send'
  | 'browser'
  | 'postgresql'
  | 'supabase'
  | 'tool_server'
export type ApplicationState = 'ready' | 'to_connect' | 'reconnect' | 'ask_admin'
export type PlannedFamily =
  | 'databases'
  | 'public_data'
  | 'files'
  | 'communication'
  | 'work'
  | 'business'
export type PlannedReason = 'next' | 'account' | 'to_study'
export interface Application {
  key: ApplicationKey
  state: ApplicationState
  account: string | null
  /** Where what is missing is settled, for whoever may do it. */
  fix: 'organization' | 'operator' | 'databases' | null
  /** Of a `tool_server`; its name and its host are untrusted. */
  server_id: string | null
  server_name: string | null
  server_host: string | null
  /** I am there with my own account (spec 056). */
  own_account: boolean
  /** Of a database (spec 052): one card for each that is open to me; its name is untrusted. */
  source_id: string | null
  source_name: string | null
}
export interface PlannedApplication {
  name: string
  family: PlannedFamily
  reason: PlannedReason
}
/** An official MCP server (specs 055, 056): its address and its state, or, when each organization
 *  has its own, the shape of one. The first of `sign_ins` is proposed. `key_guide`: how to make a
 *  key; `app_guide`: how to declare an application, where Forge cannot declare itself. */
export interface PluggableApplication {
  name: string
  family: PlannedFamily
  url: string | null
  host: string | null
  example: string | null
  sign_ins: ToolSignIn[]
  key_guide: string | null
  app_guide: string | null
  state: RegistryServerState | null
}
/** `pluggable`, `planned`: null for whoever does not manage the servers of the organization. */
export interface Applications {
  applications: Application[]
  pluggable: PluggableApplication[] | null
  planned: PlannedApplication[] | null
}
export function getApplications(orgId: string): Promise<Applications> {
  return requestJson('/applications', { orgId })
}

/** `app/schemas/photos.py` (spec 048): the reading of a photo as a table. Nothing of it is kept. */
export interface PhotoOffer {
  model: ModelRef
  max_cost_usd: number
}
/** Untrusted text. `doubtful`: the person has to look at it. */
export interface PhotoCell {
  text: string
  doubtful: boolean
}
export interface PhotoTable {
  columns: string[]
  rows: PhotoCell[][]
  /** More rows or columns than are read at once: the others were left out. */
  incomplete: boolean
}

/** The model that would see the photo, and the most it can cost. No model is called. */
export function getPhotoOffer(orgId: string, level: AttachmentLevel): Promise<PhotoOffer> {
  return requestJson('/photo-readings/offer', { orgId, query: { level } })
}

/** One call to that model. */
export function readPhoto(orgId: string, file: File, level: AttachmentLevel, signal?: AbortSignal): Promise<PhotoTable> {
  return requestJson('/photo-readings', { method: 'POST', orgId, file, signal,
    headers: { 'X-File-Name': encodeURIComponent(file.name), 'X-Attachment-Level': level } })
}

/** `app/schemas/agent_guides.py` (spec 049): the assistant that I am making; nobody else sees it. */
export interface GuideQuestion {
  /** Written by a model: plain text. */
  text: string
  choices: string[]
  /** What an answer to it gives. */
  gives: 'nothing' | 'file' | 'photo'
}
export interface GuideTurn {
  /** Null: the request that I started with. */
  question: GuideQuestion | null
  answer: string | null
}
export interface AssistantDraft {
  name: string
  description: string
  instructions: string
  source: 'file' | 'knowledge_bases'
  knowledge_base_ids: string[]
  suggested_questions: string[]
}
export interface AssistantGuideView {
  id: string
  /** Sent back with each action: another one since -> 409 `guide_changed`. */
  revision: string
  turns: GuideTurn[]
  can_go_back: boolean
  draft: AssistantDraft | null
  /** The assistant made from it: the guide is over. */
  agent_id: string | null
}
/** Nothing: the first question, without any model. `message_id`: the request of that answer. */
export interface GuideStart {
  request?: string
  conversation_id?: string
  message_id?: string
  /** The Mission that asked for an assistant: its bases are kept for it (spec 060). */
  mission_id?: string
  /** Absent: 409 `guide_exists` when another one is not over. */
  replace?: boolean
  /** Chosen after a failure; absent: that of the organization. */
  model_id?: string
}

export function getAssistantGuide(orgId: string): Promise<{ guide: AssistantGuideView | null }> {
  return requestJson('/agent-guide', { orgId })
}
export function startAssistantGuide(orgId: string, start: GuideStart): Promise<AssistantGuideView> {
  return requestJson('/agent-guide', { method: 'POST', orgId, body: start })
}
/** `conversationId`: whether a file is attached there counts, never its name nor its contents. */
export function answerAssistantGuide(
  orgId: string,
  revision: string,
  answer: string,
  conversationId: string | null,
  modelId?: string,
): Promise<AssistantGuideView> {
  const place = conversationId === null ? {} : { conversation_id: conversationId }
  const body = { revision, answer, ...place, model_id: modelId }
  return requestJson('/agent-guide/answers', { method: 'POST', orgId, body })
}
/** The question before; no model. */
export function goBackInAssistantGuide(orgId: string, revision: string): Promise<AssistantGuideView> {
  return requestJson('/agent-guide/back', { method: 'POST', orgId, body: { revision } })
}
export function saveAssistantDraft(
  orgId: string,
  revision: string,
  draft: AssistantDraft,
): Promise<AssistantGuideView> {
  return requestJson('/agent-guide/draft', { method: 'PUT', orgId, body: { revision, draft } })
}
/** Private, and made once, however many times it is asked. */
export function makeAssistant(orgId: string, revision: string): Promise<AssistantGuideView> {
  return requestJson('/agent-guide/agent', { method: 'POST', orgId, body: { revision } })
}
export function cancelAssistantGuide(orgId: string): Promise<void> {
  return requestVoid('/agent-guide', { orgId, method: 'DELETE' })
}

/** `kb:write` on the base: the copy of a file of my own conversation, then indexed (spec 047). */
export function keepAttachment(orgId: string, kbId: string, conversationId: string, attachmentId: string): Promise<Document> {
  return requestJson(`/knowledge-bases/${id(kbId)}/documents/from-attachment`, {
    method: 'POST', orgId, body: { conversation_id: conversationId, attachment_id: attachmentId } })
}

export function listAttachments(orgId: string, conversationId: string): Promise<AttachmentList> {
  return requestJson(`/conversations/${id(conversationId)}/attachments`, { orgId })
}
export function deleteAttachment(orgId: string, conversationId: string, attachmentId: string): Promise<void> {
  return requestVoid(`/conversations/${id(conversationId)}/attachments/${id(attachmentId)}`, { orgId, method: 'DELETE' })
}
export async function downloadAttachment(orgId: string, conversationId: string, attachmentId: string): Promise<Blob> {
  const response = await request(`/conversations/${id(conversationId)}/attachments/${id(attachmentId)}/original`, { orgId })
  return response.blob()
}

// --- Previews (spec 028) ---------------------------------------------------------------------

/**
 * An image made by Forge, as a `Blob`. Its address is built here from the id alone, never taken
 * from an answer; nothing is kept, so the rights are read again each time (FR-20, FR-22).
 */
export async function fetchPreview(
  orgId: string,
  previewId: string,
  signal?: AbortSignal,
): Promise<Blob> {
  const refused = (status: number) => new ApiError(status, 'preview_not_found', 'No such preview.')
  if (!UUID.test(previewId)) throw refused(404)
  const res = await request(`/previews/${id(previewId)}`, { orgId, signal, cache: 'no-store' })
  if (res.headers.get('Content-Type') !== 'image/jpeg') throw refused(res.status)
  return res.blob()
}

// --- Support access (spec 031, ADR-0028) -------------------------------------------------------

export type SupportHours = 1 | 24 | 72
export type SupportStatus = 'pending' | 'open' | 'refused' | 'ended'
export type SupportEndReason =
  | 'stopped'
  | 'expired'
  | 'unanswered'
  | 'became_member'
  | 'organization_suspended'
  | 'operator_removed'
/** `app/schemas/support.py`. `reason` is untrusted text. `expires_at`: of the wait, then of the
 * access. */
export interface SupportRequest {
  id: string
  reason: string
  hours: SupportHours
  status: SupportStatus
  created_at: string
  expires_at: string
  end_reason: SupportEndReason | null
}
export interface ReceivedSupportRequest extends SupportRequest {
  operator_email: string
  decided_at: string | null
  ended_at: string | null
}
/** Newest first, fifty at most. */
export interface SupportRequests {
  code: string
  requests: ReceivedSupportRequest[]
}
export interface OpenSupportAccess {
  id: string
  expires_at: string
}
export type SupportDecision = 'accept' | 'refuse' | 'stop'

/** What an operator sees: a closed list, without any content nor name but the organization's. */
export type SupportSheet =
  | {
      part: 'organization'
      name: string
      created_at: string
      members: Partial<Record<Role, number>>
    }
  | {
      part: 'settings'
      allowed_model_ids: string[]
      default_model_id: string
      confidential_model_ids: string[]
      organization_limit_micros: number | null
      member_limit_micros: number | null
      guest_limit_micros: number | null
      result_export_enabled: boolean
      result_files_enabled: boolean
      mail_access: MailAccessMode
      calendar_access: CalendarAccessMode
      mail_sending: MailSendingMode
      copilot_access: CopilotAccess
      copilot_acts: boolean
      web_enabled: boolean
    }
  | { part: 'documents'; bases: SupportSheetBase[] }
  | { part: 'drive'; folders: SupportSheetFolder[] }
  | { part: 'errors'; errors: SupportSheetError[] }
  | { part: 'spending'; month: string; used_micros: number }
export type SupportSheetPart = SupportSheet['part']
export interface SupportSheetBase {
  number: number
  statuses: Record<string, number>
  reasons: Record<string, number>
}
export interface SupportSheetFolder {
  number: number
  state: string
  last_success_at: string | null
  reason: string | null
}
export interface SupportSheetError {
  occurred_at: string
  agent:
    | 'assistant'
    | 'rag'
    | 'analyst'
    | 'mission'
    | 'configured'
    | 'workflow'
    | 'workflow_proposal'
  model_id: string | null
  reason: string | null
}

export async function listOpenSupport(orgId: string): Promise<OpenSupportAccess[]> {
  return (await requestJson<{ open: OpenSupportAccess[] }>('/organization/support', { orgId })).open
}
/** The code is made at the first reading. */
export function listReceivedSupport(orgId: string): Promise<SupportRequests> {
  return requestJson('/organization/support/requests', { orgId })
}
/** The old code leads nowhere from now on. */
export async function replaceSupportCode(orgId: string): Promise<string> {
  const path = '/organization/support/code'
  return (await requestJson<{ code: string }>(path, { method: 'PUT', orgId })).code
}
/** 409 `support_request_closed` when somebody, or time, was faster. */
export function decideSupport(
  orgId: string,
  requestId: string,
  decision: SupportDecision,
): Promise<void> {
  const path = `/organization/support/requests/${id(requestId)}/${decision}`
  return requestVoid(path, { method: 'POST', orgId })
}
export function listMySupportRequests(): Promise<SupportRequest[]> {
  return requestJson('/support/requests')
}
/** The same answer whether the code leads somewhere or not. */
export function askForSupport(code: string, reason: string, hours: SupportHours): Promise<void> {
  return requestVoid('/support/requests', { method: 'POST', body: { code, reason, hours } })
}
/** Each call is written in the log of the organization. 410 `support_access_ended`: it is over. */
export function readSupportSheet(
  requestId: string,
  part: SupportSheetPart,
): Promise<SupportSheet> {
  return requestJson(`/support/requests/${id(requestId)}/sheet/${part}`)
}
