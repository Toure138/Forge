/** Test data of the Analyst (spec 012): Carole's contracts, with a Gemini model. */
import type {
  AnalysisFinal,
  AnalysisPlan,
  Citation,
  CitedSource,
  PlannedDocument,
} from '../lib/api'
import { type Handler, sse } from './fetch'
import { KB_CONTRATS } from './fixtures'

export const THREAD = '6f1c1a52-8a52-4f55-9a3e-7f1f6b1d2c11'
export const ANALYSIS = '99999999-9999-4999-8999-999999999999'
export const MESSAGE = '0b9d2f5e-3c1a-4d7e-9f00-1a2b3c4d5e6f'

export const PREPARE = 'POST /api/agents/analyst/stream'
export const APPROVE = `POST /api/analyses/${ANALYSIS}/approve`
export const REFUSE = `POST /api/analyses/${ANALYSIS}/refuse`
export const STOP = `POST /api/analyses/${ANALYSIS}/stop`

const document = (id: string, name: string, pages: number): PlannedDocument => ({
  document_id: id,
  name,
  pages,
  planned_pages: pages,
  partial: false,
})
export const NORD = document('doc-nord', 'Contrat Nord.pdf', 12)
export const SUD = document('doc-sud', 'Contrat Sud.pdf', 1)
export const EST: PlannedDocument = {
  ...document('doc-est', 'Contrat Est.pdf', 400),
  planned_pages: 210,
  partial: true,
}
export const OUEST = document('doc-ouest', 'Ancien contrat Ouest.pdf', 30)

export const PLAN: AnalysisPlan = {
  analysis_id: ANALYSIS,
  understanding: 'Comparer le préavis et les pénalités des contrats de nettoyage.',
  documents: [NORD, SUD, EST, OUEST],
  model: {
    id: 'google_genai:gemini-3.8-flash',
    display_name: 'Gemini 3.8 Flash',
    provider: 'google_genai',
  },
  max_cost_usd: 1.871234,
  limits: ['volume'],
  may_stop_early: false,
  listing_incomplete: false,
  expires_at: '2026-12-23T13:00:00Z',
}

/** Two contracts, read whole: no limit, no warning. */
export const SMALL_PLAN: AnalysisPlan = { ...PLAN, documents: [NORD, SUD], limits: [] }

export const SOURCE: CitedSource = {
  n: 1,
  chunk_id: 'a1b2c3d4-0000-4000-8000-000000000001',
  document_id: NORD.document_id,
  document_name: NORD.name,
  knowledge_base_id: KB_CONTRATS.id,
  knowledge_base_name: KB_CONTRATS.name,
  address: { location_kind: 'page', page_start: 4, page_end: 4, heading_path: ['Article 9'] },
  drive_path: null,
}

/** The same, once opened. */
export const CITATION: Citation = { ...SOURCE, text: 'Le préavis est de trois mois.' }

/** Five sources of one document. */
export const FIVE_SOURCES: CitedSource[] = [1, 2, 3, 4, 5].map((n) => ({ ...SOURCE, n }))

/** The result of `SMALL_PLAN`. */
export const RESULT: AnalysisFinal = {
  text: '# Préavis\n\n| Contrat | Préavis |\n|---|---|\n| Nord | **Trois mois** [1] |\n| Sud | Non précisé |',
  outcome: 'answered',
  citations: [SOURCE],
  message_id: MESSAGE,
  readings: [
    { document_id: NORD.document_id, reading: 'full' },
    { document_id: SUD.document_id, reading: 'full' },
  ],
  limits: [],
  incomplete: false,
  truncated: false,
  blocks: [],
}
/** FR-6: neither a plan nor a reading, and no text from the server. */
export const NO_DOCUMENTS: AnalysisFinal = {
  ...RESULT,
  text: '',
  outcome: 'no_documents',
  citations: [],
  readings: [],
}

export const ev = (event: string, data: unknown = {}) =>
  `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`
export const METADATA = ev('metadata', { thread_id: THREAD, model: PLAN.model })
export const read = (documents_read: number, documents_total: number) =>
  ev('step', { step: 'read', documents_read, documents_total })

const PREPARATION = METADATA + ['understand', 'search', 'select'].map((step) => ev('step', { step })).join('')
export const planned = (plan: AnalysisPlan = PLAN): Handler =>
  sse(PREPARATION + ev('plan', plan) + ev('done'))
export const analyzed = (final: AnalysisFinal = RESULT): Handler =>
  sse(
    METADATA +
      read(0, 2) +
      read(1, 2) +
      ev('step', { step: 'write' }) +
      ev('step', { step: 'verify' }) +
      ev('final', final) +
      ev('done'),
  )
/** A run that ends without what it was for. */
export const endedBy = (code: string): Handler =>
  sse(METADATA + read(0, 2) + ev('error', { code, message: 'Raw server message.' }) + ev('done'))
export const withoutDocuments = (final: AnalysisFinal = NO_DOCUMENTS): Handler =>
  sse(PREPARATION + ev('final', final) + ev('done'))

/** A stream answered piece by piece by the test; like the real one, an abort cuts it. */
export function controlledStream() {
  const encoder = new TextEncoder()
  let controller: ReadableStreamDefaultController<Uint8Array> | undefined
  const body = new ReadableStream<Uint8Array>({ start: (c) => void (controller = c) })
  const handler: Handler = ({ signal }) => {
    signal?.addEventListener('abort', () =>
      controller?.error(new DOMException('Aborted.', 'AbortError')),
    )
    return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
  }
  return {
    handler,
    push: (text: string) => controller?.enqueue(encoder.encode(text)),
    end: () => controller?.close(),
    /** The connection is lost: not an answer of the server. */
    cut: () => controller?.error(new TypeError('network error')),
  }
}
