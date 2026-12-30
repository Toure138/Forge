/**
 * The calls of the extension to Forge (spec 042, ADR-0027), mirror of `app/schemas/copilot.py`.
 * They carry the link of this browser and never a cookie; no other route takes it. The tokens of an
 * answer are those of the RAG agent (`lib/api.ts`), its last event has the extracts of the page.
 */
import {
  ApiError,
  type ActionKind,
  type CitationView,
  type CopilotAccess,
  type ModelRef,
  type RagFinal,
  type StreamEvent,
  type UsableModels,
  toApiError,
  toStreamEvent,
} from '../lib/api'
import { readSSE } from '../lib/sse'
import type { ElementKind } from './hands'
import { FORGE_ORIGIN } from './origin'
import { LINK } from './storageKeys'

export type PageLevel = 'standard' | 'confidential'

export interface CopilotOrganization {
  id: string
  name: string
}
export interface CopilotBase {
  id: string
  name: string
  confidential: boolean
}
export interface CopilotSetup {
  access: CopilotAccess
  forbidden_sites: string[]
  knowledge_bases: CopilotBase[]
  /** Spec 043: this browser may act on the pages of `action_sites`, exactly; or it could, once
   * linked again for that. */
  may_act: boolean
  needs_new_link: boolean
  action_sites: string[]
}
/** An element of the page, without what is already typed in it (spec 043). */
export interface PageElement {
  n: number
  kind: ElementKind
  label: string
  options: string[]
  filled: boolean
  blocked: boolean
}
export interface CopilotActionsRequest {
  question: string
  page: PageInput
  elements: PageElement[]
  knowledge_base_ids: string[]
  model_id?: string
}
export type Origin = 'person' | 'page' | 'document' | 'written'
export type PageAction = 'fill' | 'choose' | 'check' | 'uncheck' | 'click' | 'scroll'
export interface ProposedAction {
  element: number
  kind: PageAction
  /** Untrusted, like the source: plain text only. */
  value: string
  /** Null: a click or a scroll. */
  origin: Origin | null
  source: { document_name: string; text: string } | null
  flagged: boolean
}
export interface CopilotActionsProposal {
  actions: ProposedAction[]
  by_hand: number[]
  model: ModelRef
}
/** What was done, in numbers only (FR-20). */
export interface CopilotActed {
  filled: number
  chosen: number
  checked: number
  clicked: number
  confirmed: number
  refused: number
  uncertain: number
  undone: boolean
  ending: 'done' | 'stopped' | 'changed' | 'declined'
  model_id: string
}
/** All that leaves of a page: never its address (FR-5). */
export interface PageInput {
  site: string
  title: string
  text: string
  level: PageLevel
}
export interface CopilotAsk {
  question: string
  page: PageInput | null
  /** A new conversation only, like `model_id`. */
  knowledge_base_ids?: string[]
  model_id?: string
  thread_id?: string
}
/** Asked before a question: nothing of the page but whether it goes with it. */
export interface CopilotChoice {
  question: string
  with_page: boolean
  confidential_page: boolean
  knowledge_base_ids: string[]
  thread_id?: string
}
/** What the question asks for, when it is done in Forge and not here (spec 040). */
export type InForge = ActionKind | 'mission'
export interface PageExcerpt {
  n: number
  /** Untrusted: plain text only. */
  text: string
}
export type CopilotFinal = RagFinal & { page_excerpts: PageExcerpt[] }
export type CopilotEvent =
  | Extract<StreamEvent, { type: 'metadata' | 'token' | 'step' | 'notice' | 'done' }>
  | ({ type: 'final' } & CopilotFinal)
  | { type: 'error'; code: string }

interface Options {
  method?: string
  orgId?: string
  body?: unknown
  signal?: AbortSignal
}

async function call(path: string, headers: Record<string, string>, options: Options) {
  const { method = 'GET', orgId, body, signal } = options
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (orgId !== undefined) headers['X-Organization-Id'] = orgId
  let res: Response
  try {
    res = await fetch(`${FORGE_ORIGIN}/api/copilot${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'omit',
      cache: 'no-store',
      redirect: 'error',
      referrerPolicy: 'no-referrer',
      signal,
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError(0, 'network_error', 'Network error.')
  }
  if (!res.ok) throw await toApiError(res)
  return res
}

/** With the link of this browser. Refused as a whole (401), it is good for nothing: forgotten. */
async function request(path: string, options: Options = {}): Promise<Response> {
  const { [LINK]: token } = await chrome.storage.local.get(LINK)
  if (typeof token !== 'string') throw new ApiError(401, 'copilot_link_invalid', 'Not linked.')
  try {
    return await call(path, { Authorization: `Bearer ${token}` }, options)
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) await chrome.storage.local.remove(LINK)
    throw error
  }
}

async function read<T>(path: string, options: Options = {}): Promise<T> {
  return (await (await request(path, options)).json()) as T
}

/** The token of a new link, for its code and its secret (`background.ts`). */
export async function claimLink(code: string, verifier: string): Promise<string> {
  const res = await call('/claim', {}, { method: 'POST', body: { code, verifier } })
  const { token } = (await res.json()) as { token: string }
  return token
}

/** Cut here even if Forge does not answer: it then dies by itself after 30 days without use. */
export async function cutLink(): Promise<void> {
  try {
    await request('/link', { method: 'DELETE' })
  } finally {
    await chrome.storage.local.remove(LINK)
  }
}

export const listOrganizations = () => read<CopilotOrganization[]>('/organizations')

export const getSetup = (orgId: string) => read<CopilotSetup>('/setup', { orgId })

export function listModels(
  orgId: string,
  knowledge_base_ids: readonly string[],
  confidential_page: boolean,
): Promise<UsableModels> {
  const body = { knowledge_base_ids, confidential_page }
  return read('/models', { method: 'POST', orgId, body })
}

/** Null: the question is answered here. */
export async function whereToAsk(
  orgId: string,
  body: CopilotChoice,
  signal: AbortSignal,
): Promise<InForge | null> {
  const found = await read<{ forge: InForge | null }>('/choice', {
    method: 'POST',
    orgId,
    body,
    signal,
  })
  return found.forge
}

/** What a model proposes to do on the page (spec 043); `rules.ts` judges it before it is shown. */
export function proposeActions(
  orgId: string,
  body: CopilotActionsRequest,
  signal: AbortSignal,
): Promise<CopilotActionsProposal> {
  return read('/actions', { method: 'POST', orgId, body, signal })
}

export async function endActions(orgId: string, body: CopilotActed): Promise<void> {
  await request('/actions/done', { method: 'POST', orgId, body })
}

/** A passage of a base; the extract of a page came with its answer. */
export function openCitation(
  orgId: string,
  thread_id: string,
  message_id: string,
  n: number,
): Promise<CitationView> {
  return read('/citation', { method: 'POST', orgId, body: { thread_id, message_id, n } })
}

function toExcerpts(data: string): PageExcerpt[] | null {
  const { page_excerpts: given } = JSON.parse(data) as { page_excerpts?: unknown }
  const isExcerpt = (item: unknown): item is PageExcerpt =>
    typeof item === 'object' &&
    item !== null &&
    'n' in item &&
    typeof item.n === 'number' &&
    'text' in item &&
    typeof item.text === 'string'
  return Array.isArray(given) && given.every(isExcerpt) ? given : null
}

/** Null: unknown or malformed, ignored whole. */
export function toCopilotEvent(event: string, data: string): CopilotEvent | null {
  const read = toStreamEvent(event, data)
  switch (read?.type) {
    case 'final': {
      const page_excerpts = toExcerpts(data)
      return page_excerpts === null ? null : { ...read, page_excerpts }
    }
    case 'error': {
      const { code } = JSON.parse(data) as { code?: unknown }
      return { type: 'error', code: typeof code === 'string' ? code : read.code }
    }
    case 'metadata':
    case 'token':
    case 'step':
    case 'notice':
    case 'done':
      return read
    default:
      return null
  }
}

/** A refusal is thrown before anything is created; after, it is an `error` event. */
export async function* ask(
  orgId: string,
  body: CopilotAsk,
  signal: AbortSignal,
): AsyncGenerator<CopilotEvent> {
  const res = await request('/ask', { method: 'POST', orgId, body, signal })
  if (res.body === null) throw new ApiError(res.status, 'http_error', 'Empty stream.')
  for await (const message of readSSE(res.body)) {
    const event = toCopilotEvent(message.event, message.data)
    if (event !== null) yield event
  }
}
