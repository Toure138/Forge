import { Profiler, type ReactNode } from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import { longAnswer, manyFormulas } from './samples'

/** The measure of the spec 025 (plan, P9), the same before and after: never a test that blocks. */
export interface MeasurePlan {
  passes: number
  /** Characters that arrive at once. */
  chunk: number
  /** Characters of the answer that arrives little by little. */
  streamed: number
  /** Characters of the answers shown at once. */
  whole: readonly number[]
  /** Small formulas of an answer shown at once: they are all drawn together. */
  formulas: number
  /** Milliseconds left to the browser after each text, to tell what blocked it. */
  settle: number
}

/** Four hundred chunks, one per image, twice three times: about one minute. */
export const FULL_PLAN: MeasurePlan = {
  passes: 3,
  chunk: 50,
  streamed: 20_000,
  whole: [20_000, 60_000],
  formulas: 500,
  settle: 500,
}

export interface Rendering {
  label: string
  render: (text: string, inProgress: boolean) => ReactNode
}

interface Timing {
  rendering: string
  pass: number
  /** For each chunk, how long the page was blocked: React, then the layout. */
  chunks: number[]
  /** The part of React alone, as `Profiler` tells it. */
  react: number[]
  /** Tasks of more than 50 ms while the text arrived, or `undefined` if the browser cannot tell. */
  longTasks: number[] | undefined
  /** Cumulative layout shift, or `undefined` if the browser cannot tell. */
  shift: number | undefined
  /** Once the last chunk is there: the whole answer read again, its numbers and buttons. */
  end: number
  whole: number[]
}

/** Shows the same texts with each rendering inside `host`, and tells the times as a table. */
export async function measure(
  host: HTMLElement,
  renderings: readonly Rendering[],
  plan: MeasurePlan,
): Promise<string> {
  const timings: Timing[] = []
  for (let pass = 1; pass <= plan.passes; pass++) {
    for (const rendering of renderings) {
      const streamed = await stream(host, rendering, plan)
      const whole: number[] = []
      for (const size of plan.whole) {
        whole.push(await showWhole(host, rendering, longAnswer(size), plan))
      }
      // The first one loads what draws them, which is not measured here.
      await showWhole(host, rendering, manyFormulas(1), plan)
      whole.push(await showWhole(host, rendering, manyFormulas(plan.formulas), plan))
      timings.push({ rendering: rendering.label, pass, ...streamed, whole })
    }
  }
  return asTable(timings, plan)
}

type Streamed = Pick<Timing, 'chunks' | 'react' | 'longTasks' | 'shift' | 'end'>

async function stream(host: HTMLElement, { render }: Rendering, plan: MeasurePlan): Promise<Streamed> {
  const text = longAnswer(plan.streamed)
  const longTasks = watch('longtask')
  const shifts = watch('layout-shift')
  const chunks: number[] = []
  const react: number[] = []
  let spent = 0
  const root = createRoot(host)
  for (let end = plan.chunk; end < text.length + plan.chunk; end += plan.chunk) {
    await nextImage()
    spent = 0
    const start = performance.now()
    flushSync(() =>
      root.render(
        <Profiler id="answer" onRender={(_id, _phase, duration) => (spent += duration)}>
          {render(text.slice(0, end), true)}
        </Profiler>,
      ),
    )
    // As in the Discussion, the end of the text is followed: the browser works out the layout.
    host.scrollTop = host.scrollHeight
    chunks.push(performance.now() - start)
    react.push(spent)
  }
  await nextImage()
  const start = performance.now()
  flushSync(() => root.render(<Profiler id="answer" onRender={() => {}}>{render(text, false)}</Profiler>))
  host.scrollTop = host.scrollHeight
  const end = performance.now() - start
  await pause(plan.settle)
  root.unmount()
  return {
    chunks,
    react,
    end,
    longTasks: longTasks()?.map((entry) => entry.duration),
    shift: shifts()?.reduce((total, entry) => total + ('value' in entry ? Number(entry.value) : 0), 0),
  }
}

async function showWhole(
  host: HTMLElement,
  { render }: Rendering,
  text: string,
  plan: MeasurePlan,
): Promise<number> {
  const root = createRoot(host)
  await nextImage()
  const start = performance.now()
  flushSync(() => root.render(render(text, false)))
  host.scrollTop = host.scrollHeight
  const duration = performance.now() - start
  await pause(plan.settle)
  root.unmount()
  return duration
}

/** Collects what the browser reports of `type`, until the function returned is called. */
function watch(type: 'longtask' | 'layout-shift'): () => PerformanceEntry[] | undefined {
  if (!PerformanceObserver.supportedEntryTypes.includes(type)) return () => undefined
  const entries: PerformanceEntry[] = []
  const observer = new PerformanceObserver((list) => entries.push(...list.getEntries()))
  observer.observe({ type })
  return () => {
    entries.push(...observer.takeRecords())
    observer.disconnect()
    return entries
  }
}

const nextImage = () => new Promise((resolve) => requestAnimationFrame(resolve))
const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/** The value under which a `share` of the values are. */
function quantile(values: readonly number[], share: number): number {
  const sorted = values.toSorted((a, b) => a - b)
  return sorted[Math.max(0, Math.ceil(sorted.length * share) - 1)] ?? 0
}

const ms = (value: number) => value.toFixed(1)

/** A Markdown table, ready for the Journal of the task. */
function asTable(timings: readonly Timing[], plan: MeasurePlan): string {
  const header = [
    'Affichage',
    'Passage',
    'Morceau, médiane',
    'Morceau, 95 %',
    'Morceau, maximum',
    'React seul, médiane',
    'Tâches > 50 ms',
    'La plus longue',
    'Déplacement',
    'Fin de la réponse',
    ...plan.whole.map((size) => `${size} signes d’un coup`),
    `${plan.formulas} formules d’un coup`,
  ]
  const rows = timings.map(({ rendering, pass, chunks, react, longTasks, shift, end, whole }) => [
    rendering,
    pass,
    ms(quantile(chunks, 0.5)),
    ms(quantile(chunks, 0.95)),
    ms(quantile(chunks, 1)),
    ms(quantile(react, 0.5)),
    longTasks?.length ?? 'inconnu',
    longTasks === undefined ? 'inconnu' : ms(quantile(longTasks, 1)),
    shift?.toFixed(4) ?? 'inconnu',
    ms(end),
    ...whole.map(ms),
  ])
  return [
    `Durées en millisecondes. ${plan.streamed} signes, par morceaux de ${plan.chunk}. ${navigator.userAgent}, ${navigator.hardwareConcurrency} cœurs.`,
    '',
    ...[header, header.map(() => '---'), ...rows].map((cells) => `| ${cells.join(' | ')} |`),
  ].join('\n')
}
