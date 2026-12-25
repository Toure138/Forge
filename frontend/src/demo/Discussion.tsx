import { type ReactNode, useId } from 'react'
import type { CitationMarkers } from '../features/chat/AnswerText'
import { AnswerSteps } from '../features/chat/AnswerSteps'
import { ChatFrame } from '../features/chat/ChatFrame'
import { Sources } from '../features/chat/Sources'
import type { Step } from '../features/chat/steps'
import { useSourceViewer } from '../features/chat/useCitationViewer'
import type { CitationView } from '../lib/api'
import { DEMO_PASSAGES, DEMO_SOURCES } from './samples'

const NUMBERS = DEMO_SOURCES.map(({ n }) => n)
/** Long enough to see « Ouverture de la source… ». */
const OPENING_MS = 300

/** The server, played by the page: the access to a document without a passage was removed. */
async function readSource(n: number): Promise<CitationView> {
  await new Promise((resolve) => setTimeout(resolve, OPENING_MS))
  const source = DEMO_SOURCES.find((one) => one.n === n)
  const text = DEMO_PASSAGES.get(n)
  return source === undefined || text === undefined
    ? { status: 'access_removed', citation: null }
    : { status: 'available', citation: { ...source, text } }
}

const SEARCH: readonly Step[] = [
  { kind: 'rag', name: 'contextualization', state: 'done' },
  {
    kind: 'rag',
    name: 'retrieval',
    state: 'done',
    query: 'préavis et durée du bail',
    found: { passages: 6, documents: 4 },
  },
]
const WRITING: readonly Step[] = [...SEARCH, { kind: 'rag', name: 'generation', state: 'running' }]
const WRITTEN: readonly Step[] = [
  ...SEARCH,
  { kind: 'rag', name: 'generation', state: 'done' },
  { kind: 'rag', name: 'verification', state: 'done' },
]

/** The states that a whole answer does not show. */
const OTHERS: readonly { title: string; steps: readonly Step[]; answer: 'running' | 'broken' }[] = [
  {
    title: 'Assistant au travail',
    answer: 'running',
    steps: [
      { kind: 'tool', name: 'get_current_time', state: 'done', times: 2, atWork: 0 },
      // A name that the interface does not know: never shown as it is.
      { kind: 'tool', name: 'outil_inconnu', state: 'skipped', times: 1, atWork: 0 },
      { kind: 'tool', name: 'task', state: 'running', times: 1, atWork: 1 },
    ],
  },
  {
    title: 'Réponse en échec',
    answer: 'broken',
    steps: [
      { kind: 'rag', name: 'contextualization', state: 'skipped' },
      { kind: 'rag', name: 'retrieval', state: 'failed' },
    ],
  },
  {
    title: 'Réponse arrêtée',
    answer: 'broken',
    steps: [...SEARCH, { kind: 'rag', name: 'generation', state: 'stopped' }],
  },
]

interface Props {
  /** The answer still arrives: its steps are open, and its sources not there yet. */
  inProgress: boolean
  renderAnswer: (markers: CitationMarkers) => ReactNode
}

/** Spec 026: the sources, the steps and a table to sort, in the frame of the Discussion. */
export function Discussion({ inProgress, renderAnswer }: Props) {
  const titleId = useId()
  const viewer = useSourceViewer('answer-demo', readSource, DEMO_SOURCES)
  return (
    <section aria-labelledby={titleId} className="space-y-3 border-t border-line pt-4">
      <h2 id={titleId} className="text-lg font-semibold">
        Sources, étapes et tri
      </h2>
      <div className="h-176 overflow-hidden rounded-lg border border-line">
        <ChatFrame title="Discussion fictive">
          <div className="mr-(--source) min-h-0 flex-1 space-y-6 overflow-y-auto px-4 py-6 split:px-7">
            <div>
              <AnswerSteps
                steps={inProgress ? WRITING : WRITTEN}
                answer={inProgress ? 'running' : 'done'}
              />
              <div className="mt-2 text-[1.0625rem] leading-[1.75]">
                {renderAnswer({
                  citationNumbers: NUMBERS,
                  openNumber: viewer.opened?.n,
                  onCite: (n, returnTo) => viewer.open(n, { returnTo, moveFocus: true }),
                })}
              </div>
              {!inProgress && (
                // The original would be asked to a server.
                <Sources orgId="org-demo" sources={DEMO_SOURCES} viewer={viewer} canDownload={false} />
              )}
            </div>
            {OTHERS.map(({ title, steps, answer }) => (
              <div key={title}>
                <p className="mb-2 text-sm text-muted">{title}</p>
                <AnswerSteps steps={steps} answer={answer} />
              </div>
            ))}
          </div>
        </ChatFrame>
      </div>
    </section>
  )
}
