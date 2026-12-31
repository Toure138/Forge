import type { Attachment, AttachmentAdded, AttachmentList } from '../lib/api'
import { PLAN, THREAD } from './analysis'

/** Files attached to a conversation (spec 017), for the tests of the screens. */
export const LIST = `GET /api/conversations/${THREAD}/attachments`
export const ADD = `POST /api/conversations/${THREAD}/attachments`
export const ADD_RAG = 'POST /api/agents/rag/attachments'
export const VOLUME = { used_bytes: 3 * 1024 * 1024, limit_bytes: 1024 * 1024 * 1024 }

export const attachment = (changes: Partial<Attachment> = {}): Attachment => ({
  id: 'file-offre',
  name: 'Offre.pdf',
  media_type: 'pdf',
  size_bytes: 2048,
  level: 'standard',
  status: 'indexed',
  error_reason: null,
  page_count: 3,
  created_at: '2026-12-29T10:00:00Z',
  reading: 'indexed',
  expires_at: null,
  ...changes,
})

export const listed = (...attachments: Attachment[]): AttachmentList => ({
  attachments,
  volume: VOLUME,
})

export const added = (changes: Partial<Attachment> = {}): AttachmentAdded => ({
  conversation: { id: THREAD, model: PLAN.model },
  attachment: attachment({ status: 'pending', ...changes }),
})

export const pdf = (name = 'Offre.pdf') => new File(['%PDF-1.7'], name, { type: 'application/pdf' })
