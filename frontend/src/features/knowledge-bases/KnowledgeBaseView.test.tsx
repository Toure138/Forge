import { act, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Document, DocumentPage, KnowledgeBaseDetail } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { KnowledgeBaseView } from './KnowledgeBaseView'

const CONTRATS: KnowledgeBaseDetail = {
  id: 'kb-contrats',
  name: 'Contrats',
  level: 'standard',
  my_role: 'owner',
  document_count: 2,
  created_at: '2026-12-01T09:00:00Z',
  permissions: ['kb:manage', 'kb:read', 'kb:write'],
}

const doc = (id: string, name: string, status: Document['status']): Document => ({
  id,
  name,
  media_type: 'pdf',
  size_bytes: 10_000,
  status,
  error_reason: null,
  page_count: null,
  created_at: '2026-12-09T10:00:00Z',
  indexed_at: status === 'indexed' ? '2026-12-09T10:01:00Z' : null,
})

const page = (statuses: [Document['status'], Document['status']]): DocumentPage => {
  const items = [doc('doc-a', 'Contrat-A.pdf', statuses[0]), doc('doc-b', 'Contrat-B.pdf', statuses[1])]
  const counts = { pending: 0, processing: 0, indexed: 0, error: 0 }
  for (const item of items) counts[item.status] += 1
  return { items, next_before: null, counts }
}

const LIST = 'GET /api/knowledge-bases/kb-contrats/documents'

/** Lets the pending fetches and React updates settle, `ms` of fake time later. */
async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

const statusOf = (name: string) =>
  within(screen.getByRole('row', { name: new RegExp(name) })).getAllByRole('cell')[3].textContent

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('KnowledgeBaseView', () => {
  it('statuts mis à jour sans recharger', async () => {
    vi.useFakeTimers()
    const spy = mockFetch({
      'GET /api/knowledge-bases/kb-contrats': json(CONTRATS),
      [LIST]: [
        json(page(['pending', 'pending'])),
        json(page(['processing', 'pending'])),
        json(page(['indexed', 'processing'])),
        json(page(['indexed', 'indexed'])),
      ],
    })
    render(<KnowledgeBaseView orgId="org-acme" kbId="kb-contrats" />)
    await advance(0)

    expect(screen.getByRole('heading', { name: 'Contrats' })).toBeInTheDocument()
    expect(statusOf('Contrat-A')).toBe('En attente')
    expect(callsTo(spy, LIST)).toHaveLength(1)

    // Every 3 s while a document is `pending` or `processing`, without any action.
    await advance(2_999)
    expect(callsTo(spy, LIST)).toHaveLength(1)
    await advance(1)
    expect(callsTo(spy, LIST)).toHaveLength(2)
    expect(statusOf('Contrat-A')).toBe('En cours')
    expect(statusOf('Contrat-B')).toBe('En attente')

    await advance(3_000)
    expect(callsTo(spy, LIST)).toHaveLength(3)
    expect(statusOf('Contrat-A')).toBe('Indexé')
    expect(statusOf('Contrat-B')).toBe('En cours')

    await advance(3_000)
    expect(callsTo(spy, LIST)).toHaveLength(4)
    expect(statusOf('Contrat-B')).toBe('Indexé')
    expect(screen.getByRole('status', { name: 'Statuts des documents' })).toHaveTextContent(
      'Indexé : 2',
    )

    // Everything is indexed: no more requests.
    await advance(30_000)
    expect(callsTo(spy, LIST)).toHaveLength(4)
    expect(callsTo(spy, 'GET /api/knowledge-bases/kb-contrats')).toHaveLength(1)
  })

  it('rafraîchissement arrêté en quittant la base', async () => {
    vi.useFakeTimers()
    const spy = mockFetch({
      'GET /api/knowledge-bases/kb-contrats': json(CONTRATS),
      [LIST]: json(page(['pending', 'indexed'])),
    })
    const { unmount } = render(<KnowledgeBaseView orgId="org-acme" kbId="kb-contrats" />)
    await advance(0)
    await advance(3_000)
    expect(callsTo(spy, LIST)).toHaveLength(2)

    unmount()
    await advance(30_000)
    expect(callsTo(spy, LIST)).toHaveLength(2)
  })

  it('une erreur passagère ne coupe pas le rafraîchissement', async () => {
    vi.useFakeTimers()
    const spy = mockFetch({
      'GET /api/knowledge-bases/kb-contrats': json(CONTRATS),
      [LIST]: [
        json(page(['pending', 'indexed'])),
        apiError(503, 'http_error'),
        json(page(['indexed', 'indexed'])),
      ],
    })
    render(<KnowledgeBaseView orgId="org-acme" kbId="kb-contrats" />)
    await advance(0)
    await advance(3_000)

    // The last statuses stay shown, with a notice; the next refresh comes 3 s later.
    expect(statusOf('Contrat-A')).toBe('En attente')
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Les statuts ne peuvent pas être mis à jour pour le moment.',
    )
    await advance(3_000)
    expect(callsTo(spy, LIST)).toHaveLength(3)
    expect(statusOf('Contrat-A')).toBe('Indexé')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await advance(30_000)
    expect(callsTo(spy, LIST)).toHaveLength(3)
  })

  it('base introuvable : message propre au code', async () => {
    vi.useFakeTimers()
    mockFetch({ 'GET /api/knowledge-bases/kb-contrats': apiError(404, 'knowledge_base_not_found') })
    render(<KnowledgeBaseView orgId="org-acme" kbId="kb-contrats" />)
    await advance(0)

    expect(screen.getByRole('alert')).toHaveTextContent(messageFor('knowledge_base_not_found'))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'Documents' })).not.toBeInTheDocument()
  })
})
