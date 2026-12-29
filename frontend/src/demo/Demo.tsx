import { memo, useEffect, useId, useRef, useState } from 'react'
import { BUTTON, TOGGLE } from '../features/agents/styles'
import { Answer } from '../features/answer/Answer'
import { AnswerText, type CitationMarkers } from '../features/chat/AnswerText'
import type { AnswerBlock } from '../lib/api'
import { CHART_SAMPLES } from './charts'
import { Discussion } from './Discussion'
import { FULL_PLAN, type MeasurePlan, measure } from './measure'
import { Previews } from './Previews'
import { SAMPLES, SORTED_ANSWER, type Sample, type SampleKind, VERIFIED_SOURCES } from './samples'

type RenderingId = 'formatted' | 'plain'

/** What the page compares: the answers as they are shown, and as they were written. */
const RENDERINGS: readonly { id: RenderingId; label: string }[] = [
  { id: 'formatted', label: 'Mise en forme' },
  { id: 'plain', label: 'Texte brut' },
]

const KINDS: Record<SampleKind, string> = {
  chart: 'Graphiques',
  refusal: 'Graphiques refusés',
  form: 'Formes',
  limit: 'Cas limites',
  invalid: 'Contenus invalides',
  attack: 'Attaques',
}

/** Little by little: every text at the same pace, a few characters at a time. */
const STEP = 4
const EVERY_MS = 30
const ALL = [...CHART_SAMPLES, ...SAMPLES]
const LONGEST = Math.max(SORTED_ANSWER.length, ...ALL.map(({ text }) => text.length))

/**
 * The demonstration page (spec 025, FR-32, then specs 026 and 027): made-up answers, without a
 * model, a server nor a request. It exists in development only.
 */
export function Demo({ plan = FULL_PLAN }: { plan?: MeasurePlan }) {
  const [rendering, setRendering] = useState<RenderingId>('formatted')
  const [arrived, setArrived] = useState(LONGEST)
  const [measuring, setMeasuring] = useState(false)
  const [report, setReport] = useState<string>()
  const host = useRef<HTMLDivElement>(null)
  const arriving = arrived < LONGEST

  useEffect(() => {
    if (!arriving) return
    const timer = setInterval(() => setArrived((n) => Math.min(n + STEP, LONGEST)), EVERY_MS)
    return () => clearInterval(timer)
  }, [arriving])

  // The samples leave the page first: only the measured text is worked out.
  useEffect(() => {
    if (!measuring || host.current === null) return
    const renderings = RENDERINGS.map(({ id, label }) => ({
      label,
      render: (text: string, inProgress: boolean) => (
        <Rendered rendering={id} text={text} inProgress={inProgress} />
      ),
    }))
    void measure(host.current, renderings, plan)
      .then(setReport, () => setReport('La mesure a échoué.'))
      .finally(() => setMeasuring(false))
  }, [measuring, plan])

  return (
    <main className="mx-auto max-w-4xl space-y-8 px-4 py-6 wide:px-8">
      <header className="space-y-4">
        <h1 className="text-2xl font-bold">Affichage des réponses</h1>
        <p className="text-muted">
          Page de démonstration, en développement seulement. Les textes sont fictifs, et rien n’est
          demandé à un serveur ni à un modèle.
        </p>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
          <div role="group" aria-label="Affichage" className="flex gap-4">
            {RENDERINGS.map(({ id, label }) => (
              <button
                key={id}
                type="button"
                aria-pressed={rendering === id}
                onClick={() => setRendering(id)}
                className={TOGGLE}
              >
                {label}
              </button>
            ))}
          </div>
          <div role="group" aria-label="Arrivée du texte" className="flex flex-wrap gap-2">
            <button type="button" onClick={() => setArrived(LONGEST)} className={BUTTON}>
              D’un coup
            </button>
            <button type="button" onClick={() => setArrived(0)} className={BUTTON}>
              Petit à petit
            </button>
          </div>
          <button
            type="button"
            data-measure
            disabled={measuring}
            onClick={() => {
              setReport(undefined)
              setArrived(LONGEST)
              setMeasuring(true)
            }}
            className={BUTTON}
          >
            Mesurer (une minute)
          </button>
        </div>
        <p role="status" className="text-sm text-muted">
          {measuring
            ? 'Mesure en cours. Gardez cette page visible, et n’utilisez pas l’ordinateur.'
            : arriving
              ? 'Texte en cours d’arrivée'
              : 'Texte entier'}
        </p>
      </header>

      {report !== undefined && (
        <pre
          role="region"
          aria-label="Mesures"
          tabIndex={0}
          data-report
          className="overflow-x-auto rounded-lg border border-line p-3 text-sm"
        >
          {report}
        </pre>
      )}

      {measuring ? (
        <div
          ref={host}
          className="h-144 overflow-y-auto [scrollbar-gutter:stable] text-[1.0625rem] leading-[1.75]"
        />
      ) : (
        <>
          <Discussion
            inProgress={arrived < SORTED_ANSWER.length}
            renderAnswer={(markers) => (
              <Rendered
                rendering={rendering}
                text={beginning(SORTED_ANSWER, arrived)}
                inProgress={arrived < SORTED_ANSWER.length}
                {...markers}
              />
            )}
          />
          <Previews />
          {ALL.map((sample) => (
            <SampleView
              key={sample.title}
              sample={sample}
              shown={beginning(sample.text, arrived)}
              inProgress={arrived < sample.text.length}
              rendering={rendering}
            />
          ))}
        </>
      )}
    </main>
  )
}

interface SampleProps {
  sample: Sample
  /** The part of its text that has arrived. */
  shown: string
  inProgress: boolean
  rendering: RenderingId
}

/** Kept as it is once its text is whole, while the others still arrive. */
const SampleView = memo(function SampleView({
  sample,
  shown,
  inProgress,
  rendering,
}: SampleProps) {
  const titleId = useId()
  const [opened, setOpened] = useState<number>()
  return (
    <section aria-labelledby={titleId} className="space-y-3 border-t border-line pt-4">
      <p className="text-sm text-muted">{KINDS[sample.kind]}</p>
      <h2 id={titleId} className="text-lg font-semibold">
        {sample.title}
      </h2>
      <div data-testid="answer" className="text-[1.0625rem] leading-[1.75]">
        <Rendered
          rendering={rendering}
          text={shown}
          blocks={sample.blocks}
          inProgress={inProgress}
          openNumber={opened}
          onCite={setOpened}
        />
      </div>
      {opened !== undefined && <p className="text-sm text-muted">Source {opened} ouverte</p>}
    </section>
  )
})

const openNothing = () => {}

function Rendered({
  rendering,
  inProgress = false,
  citationNumbers = VERIFIED_SOURCES,
  onCite = openNothing,
  blocks,
  ...answer
}: Partial<CitationMarkers> & {
  rendering: RenderingId
  text: string
  blocks?: readonly AnswerBlock[]
  inProgress?: boolean
}) {
  const markers = { citationNumbers, onCite }
  return rendering === 'formatted' ? (
    <Answer {...answer} {...markers} blocks={blocks} inProgress={inProgress} />
  ) : (
    <AnswerText {...answer} {...markers} />
  )
}

/** The first characters of a text, never half of an emoji: the server sends whole characters. */
function beginning(text: string, length: number): string {
  const cut = /[\ud800-\udbff]/.test(text.charAt(length - 1)) ? length - 1 : length
  return text.slice(0, cut)
}
