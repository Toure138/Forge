/** In the order of the columns: a colour, and a pattern that does without it (FR-24). */
const BARS = [
  'text-series-1 bg-current',
  'text-series-2 border border-current bg-[repeating-linear-gradient(135deg,currentColor_0_3px,transparent_3px_7px)]',
  'text-series-3 border border-current bg-[radial-gradient(currentColor_1.4px,transparent_1.8px)] bg-size-[6px_6px]',
  'text-series-4 border-2 border-current',
]

export const barStyle = (series: number): string => BARS[series % BARS.length]

/** The same for a curve: a colour, and a shape around its point (0, 0). */
const POINTS = [
  { colour: 'text-series-1', shape: 'M-4.5 0a4.5 4.5 0 109 0 4.5 4.5 0 10-9 0z' },
  { colour: 'text-series-2', shape: 'M-4 -4h8v8h-8z' },
  { colour: 'text-series-3', shape: 'M0 -5.5L5.5 4h-11z' },
  { colour: 'text-series-4', shape: 'M0 -6L6 0 0 6 -6 0z' },
]

export const pointStyle = (series: number): { colour: string; shape: string } =>
  POINTS[series % POINTS.length]
