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
}

/** `app/schemas/organizations.py` */
export interface OrganizationSummary {
  id: string
  name: string
  role: Role
}
export interface ActiveOrganization extends OrganizationSummary {
  /** Sorted alphabetically by the server. */
  permissions: Permission[]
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
export type AuditTargetType =
  | 'organization'
  | 'member'
  | 'invitation'
  | 'agent'
  | 'knowledge_base'
  | 'document'
export type AuditOutcome = 'success' | 'denied' | 'error'
export type AuditDetailValue = string | number | boolean | null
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
}
export interface AuditPage {
  /** Newest first. */
  items: AuditEvent[]
  /** Pass it as `before_id` for the next (older) page; null on the last page. */
  next_before_id: number | null
}

/** `app/schemas/models.py` */
export type ModelProvider = 'anthropic' | 'google_genai' | 'openai' | 'ollama'
export type ModelCapability = 'tools' | 'streaming' | 'reasoning'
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
}
/**
 * Body of `PUT /api/organization/models`: 1 to 50 distinct ids, the default among them, and the
 * models permitted for confidential bases, always sent, distinct, among the allowed ones (spec
 * 004, RP8: the body is the authority).
 */
export interface OrganizationModelsUpdate {
  allowed_model_ids: string[]
  default_model_id: string
  confidential_model_ids: string[]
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
 */
export interface RunRequest {
  message: string
  thread_id?: string
  model_id?: string
  knowledge_base_ids?: string[]
}
/** Mirror of `RagOutcome` (`app/schemas/agents.py`). */
export type RagOutcome = 'answered' | 'not_found' | 'no_source' | 'no_documents'
/** FR-47: the user can still read `readable` of the `total` bases of the conversation. */
export interface PartialAccess {
  readable: number
  total: number
}
/** The result of a RAG run: outcome, verified citations, partial access, the answer's message. */
export interface RagResult {
  outcome: RagOutcome
  citations: Citation[]
  partial_access: PartialAccess | null
  message_id: string
}
export interface RunResponse {
  thread_id: string
  output: string
  /** The conversation's model, fixed for its whole life. */
  model: ModelRef
  /** The RAG agent's result; null for `assistant`. */
  rag: RagResult | null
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
  /** 1 = nearest. */
  rank: number
  /** Cosine similarity. */
  score: number
  chunk_id: string
  document_id: string
  /** Untrusted (FR-19): plain text only. */
  document_name: string
  knowledge_base_id: string
  address: PassageAddress
  text: string
  embedding_model: string
}
export interface SearchResults {
  hits: SearchHit[]
}
export interface Citation {
  /** From 1, in the order of the answer. */
  n: number
  chunk_id: string
  document_id: string
  /** Untrusted (FR-19): plain text only. */
  document_name: string
  knowledge_base_id: string
  address: PassageAddress
  text: string
}
export type CitationStatus = 'available' | 'document_deleted' | 'access_removed'
/** FR-49: `citation` (and its text) only when `available`. An Owner or Admin of the organization
 * who is not a member of the base gets the common error 403 `not_a_knowledge_base_member` instead
 * (FR-13, decision of 2026-12-09). */
export type CitationView =
  | { status: 'available'; citation: Citation }
  | { status: 'document_deleted' | 'access_removed'; citation: null }

/** `app/schemas/errors.py` */
export interface ExistingDocument {
  id: string
  /** Untrusted (FR-19): plain text only. */
  name: string
}
export interface ErrorBody {
  code: string
  message: string
  /** Only on `duplicate_content` (spec 004, AC-28): the document already in the base. */
  existing_document?: ExistingDocument
}

/** `code` of an SSE `error` event (spec 003). */
export type StreamErrorCode = 'model_unavailable' | 'agent_error'

/** `data` of an SSE `step` event of the RAG agent (spec 004, FR-50): its steps, in this order. */
export type RagStep =
  | { name: 'retrieval'; status: 'start' }
  | { name: 'retrieval'; status: 'end'; passages: number; documents: number }
  | { name: 'generation' }
  | { name: 'verification' }

/** Mirror of `RagFinal` (`app/schemas/agents.py`): `data` of the SSE `final` event. */
export interface RagFinal {
  /** The VERIFIED answer: it always replaces the streamed text (FR-45, AC-60). */
  text: string
  outcome: RagOutcome
  citations: Citation[]
  /** The stored answer, to open its citations (FR-49). */
  message_id: string
}

/** SSE events of `POST /api/agents/{name}/stream` (docs/architecture.md). */
export type StreamEvent =
  /** `model`: the conversation's model, fixed for its whole life (spec 003, FR-21). */
  | { type: 'metadata'; thread_id: string; model: ModelRef }
  | { type: 'token'; text: string }
  | { type: 'tool'; name: string; status: 'start' | 'end' }
  /** RAG agent only (spec 004): a step of its fixed run (FR-50). */
  | { type: 'step'; step: RagStep }
  /** RAG agent only (FR-47): `readable` of the `total` bases of the conversation are searched. */
  | { type: 'notice'; code: 'partial_access'; readable: number; total: number }
  /** RAG agent only: the verified answer, its citations and the id of the stored answer. */
  | ({ type: 'final' } & RagFinal)
  /**
   * `code`: `model_unavailable` when the provider failed (FR-26), else `agent_error`; an unknown or
   * missing code is read as `agent_error`. `message` is generic, for developers: the UI shows
   * `messageFor(code)`.
   */
  | { type: 'error'; message: string; code: StreamErrorCode }
  | { type: 'done' }

const MODEL_PROVIDERS: readonly ModelProvider[] = ['anthropic', 'google_genai', 'openai', 'ollama']

// --- Errors ----------------------------------------------------------------------------------

/**
 * A refused or failed call. `code` is the backend's `ErrorBody.code`, or one of the client codes:
 * `validation_error` (FastAPI 422), `network_error` (status 0), `http_error` (unexpected body).
 * `message` is for developers only: the UI shows `messageFor(code)` (lib/errors.ts, FR-47).
 */
export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

// --- Request helper --------------------------------------------------------------------------

const BASE = '/api'
export const LOGIN_URL = `${BASE}/auth/login`

let csrfToken: string | null = null
let onUnauthenticated: (() => void) | null = null

/** Token returned by `GET /api/auth/session`; kept in memory only. `null` clears it. */
export function setCsrfToken(token: string | null): void {
  csrfToken = token
}

/** Called on every 401 (session expired or revoked); `null` removes the handler. */
export function setOnUnauthenticated(handler: (() => void) | null): void {
  onUnauthenticated = handler
}

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

interface RequestOptions {
  method?: Method
  orgId?: string
  body?: unknown
  query?: Record<string, string | number | undefined>
  signal?: AbortSignal
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isAbort(error: unknown): boolean {
  return isObject(error) && error.name === 'AbortError'
}

async function toApiError(res: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    body = await res.json()
  } catch {
    // Not JSON (proxy error page, empty body): handled below.
  }
  if (isObject(body) && typeof body.code === 'string') {
    const message = typeof body.message === 'string' ? body.message : ''
    return new ApiError(res.status, body.code, message)
  }
  if (res.status === 422) return new ApiError(422, 'validation_error', 'Validation error.')
  return new ApiError(res.status, 'http_error', `HTTP ${res.status}`)
}

async function request(path: string, options: RequestOptions = {}): Promise<Response> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = {}
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET' && csrfToken !== null) headers['X-CSRF-Token'] = csrfToken
  if (options.orgId !== undefined) headers['X-Organization-Id'] = options.orgId

  let url = `${BASE}${path}`
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value !== undefined) query.set(key, String(value))
  }
  if (query.size > 0) url += `?${query.toString()}`

  let res: Response
  try {
    res = await fetch(url, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      credentials: 'same-origin',
      signal: options.signal,
    })
  } catch (error) {
    if (isAbort(error)) throw error
    throw new ApiError(0, 'network_error', 'Network error.')
  }
  if (res.status === 401) onUnauthenticated?.()
  if (!res.ok) throw await toApiError(res)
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
): Promise<OrganizationModels> {
  const body: OrganizationModelsUpdate = {
    allowed_model_ids: allowedModelIds,
    default_model_id: defaultModelId,
    confidential_model_ids: confidentialModelIds,
  }
  return requestJson('/organization/models', { method: 'PUT', orgId, body })
}

// --- Agents (spec 000, in the active organization: `agents:use`) -----------------------------

export function listAgents(orgId: string): Promise<AgentInfo[]> {
  return requestJson('/agents', { orgId })
}

/** The models usable for `agent` in the active organization (allowed, available, compatible). */
export function listUsableModels(orgId: string, agent: string): Promise<UsableModels> {
  return requestJson(`/agents/${id(agent)}/models`, { orgId })
}

function toModelRef(value: unknown): ModelRef | null {
  if (!isObject(value)) return null
  const { id: modelId, display_name: displayName, provider } = value
  if (typeof modelId !== 'string' || typeof displayName !== 'string') return null
  const known = MODEL_PROVIDERS.find((p) => p === provider)
  return known === undefined ? null : { id: modelId, display_name: displayName, provider: known }
}

/** A typed event, or `null` for an unknown event or a malformed payload (ignored). */
function toStreamEvent(event: string, data: string): StreamEvent | null {
  let payload: unknown
  try {
    payload = JSON.parse(data)
  } catch {
    return null
  }
  if (!isObject(payload)) return null
  switch (event) {
    case 'metadata': {
      const model = toModelRef(payload.model)
      return typeof payload.thread_id === 'string' && model !== null
        ? { type: 'metadata', thread_id: payload.thread_id, model }
        : null
    }
    case 'token':
      return typeof payload.text === 'string' ? { type: 'token', text: payload.text } : null
    case 'tool': {
      const { name, status } = payload
      return typeof name === 'string' && (status === 'start' || status === 'end')
        ? { type: 'tool', name, status }
        : null
    }
    case 'error':
      return {
        type: 'error',
        message: typeof payload.message === 'string' ? payload.message : '',
        code: payload.code === 'model_unavailable' ? 'model_unavailable' : 'agent_error',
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
}

/**
 * Runs `agent` and yields its SSE events. Refusals (401, 403 `permission_denied` /
 * `model_not_allowed`, 404 `agent_not_found` / `conversation_not_found`, 409 model refusals,
 * 422...) are JSON errors thrown as `ApiError` before the stream opens; the `error` event is for
 * failures while the agent runs. `model_id` / `thread_id` are sent only when given.
 */
export async function* streamAgent(
  orgId: string,
  agent: string,
  message: string,
  { threadId, modelId }: StreamOptions = {},
  signal?: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const body: RunRequest = { message }
  if (threadId !== undefined) body.thread_id = threadId
  if (modelId !== undefined) body.model_id = modelId
  const res = await request(`/agents/${id(agent)}/stream`, {
    method: 'POST',
    orgId,
    body,
    signal,
  })
  if (res.body === null) throw new ApiError(res.status, 'http_error', 'Empty stream.')
  for await (const msg of readSSE(res.body)) {
    const event = toStreamEvent(msg.event, msg.data)
    if (event !== null) yield event
  }
}
