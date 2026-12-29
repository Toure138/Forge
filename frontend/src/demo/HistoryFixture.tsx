/** Browser-only fixture for spec 014. It never calls a backend or a model. */
import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import type { ConversationEntry, ConversationView, HistoryExchange } from '../lib/api'
import { HistoryConversation } from '../features/chat/HistoryConversation'
import { HistoryPanel } from '../features/history/HistoryPanel'
import '../index.css'

const entries: ConversationEntry[] = Array.from({ length: 1_000 }, (_, i) => ({
  id: `00000000-0000-4000-8000-${String(i + 1).padStart(12, '0')}`,
  title: i === 0 ? 'Contrat de demonstration' : `Conversation ${i + 1}`,
  agent: { kind: (['assistant', 'rag', 'analyst', 'configured'] as const)[i % 4],
    name: i % 4 === 3 ? 'Agent documentaire' : null },
  last_message_at: new Date(Date.UTC(2026, 11, 29, 12) - i * 60_000).toISOString(),
}))

const exchanges: HistoryExchange[] = [
  { position: 1, question: 'Que contient le contrat ?', answer: {
    status: 'shown', text: 'Le contrat contient les conditions de service.',
    outcome: null, citations: [], message_id: null, blocks: [], limits: [],
  } },
  { position: 2, question: 'Quel est le detail confidentiel ?', answer: { status: 'hidden' } },
  { position: 3, question: 'Question interrompue', answer: { status: 'stopped' } },
  { position: 4, question: 'Sans reponse', answer: { status: 'none' } },
]

const json = (value: unknown) => Response.json(value)
const originalFetch = window.fetch.bind(window)
window.fetch = async (input, init) => {
  const url = new URL(input instanceof Request ? input.url : String(input), location.href)
  if (!url.pathname.startsWith('/api/conversations')) return originalFetch(input, init)
  const method = init?.method ?? 'GET'
  const parts = url.pathname.split('/').filter(Boolean)
  const id = parts[2]

  if (parts[2] === 'list' && method === 'POST') {
    const body = JSON.parse(String(init?.body)) as {
      words: string; after: { id: string } | null
    }
    const matching = entries.filter((entry) => entry.title.toLocaleLowerCase('fr')
      .includes(body.words.toLocaleLowerCase('fr')))
    const first = body.after ? matching.findIndex((entry) => entry.id === body.after?.id) + 1 : 0
    const page = matching.slice(first, first + 50)
    return json({ entries: page, next: first + 50 < matching.length
      ? { id: page.at(-1)?.id, last_message_at: page.at(-1)?.last_message_at } : null,
    retention_days: 365, deletable_count: entries.length })
  }
  if (parts.length === 2 && method === 'DELETE') {
    const deleted = entries.length
    entries.length = 0
    return json({ deleted })
  }
  const index = entries.findIndex((entry) => entry.id === id)
  if (index < 0) return Response.json({ code: 'conversation_not_found' }, { status: 404 })
  const entry = entries[index]
  if (parts.length === 3 && method === 'DELETE') {
    entries.splice(index, 1)
    return new Response(null, { status: 204 })
  }
  if (parts[3] === 'title' && method === 'PUT') {
    entry.title = (JSON.parse(String(init?.body)) as { title: string }).title
    return json(entry)
  }
  if (parts[3] === 'exchanges') {
    return json({ exchanges: Array.from({ length: 20 }, (_, n) => ({
      position: 20 - n, question: `Question ancienne ${20 - n}`,
      answer: { status: 'stopped' },
    })), has_older: false })
  }
  const view: ConversationView = {
    ...entry, configured_agent_id: null,
    model: { id: 'anthropic:fixture', display_name: 'Modele fictif', provider: 'anthropic' },
    knowledge_bases: null,
    continuation: { possible: false, reason: 'model_unavailable' },
    exchanges, has_older: true,
  }
  return json(view)
}

export function Fixture() {
  const [opened, setOpened] = useState<string | null>(null)
  return <main className="theme-light h-dvh bg-page text-ink">
    <header className="flex items-center gap-4 border-b border-line px-4 py-2">
      <button type="button" className="min-h-11 underline" onClick={() => setOpened(null)}>
        Historique
      </button>
      <span>Parcours fictif - 1 000 conversations</span>
    </header>
    <div className="h-[calc(100dvh-61px)]">
      {opened
        ? <HistoryConversation orgId="fixture" conversationId={opened} canDownload={false}
            onNew={() => setOpened(null)} />
        : <HistoryPanel orgId="fixture" onOpen={setOpened} />}
    </div>
  </main>
}

createRoot(document.getElementById('root')!).render(<Fixture />)
