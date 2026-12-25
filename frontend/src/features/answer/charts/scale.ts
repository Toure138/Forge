/** Where a value is, in % of the length of a drawing. */
export type Scale = (value: number) => number

/** From one value to another, both included. Without any length, everything is at `alone`. */
function linear(from: number, to: number, alone: number): Scale {
  if (from === to) return () => alone
  return (value) => ((value - from) / (to - from)) * 100
}

/** For bars: the zero is always in it, or their lengths would not compare (FR-12). */
export function barScale(values: readonly number[]): Scale {
  return linear(Math.min(0, ...values), Math.max(0, ...values), 0)
}

/**
 * For a curve: from the zero if the smallest value is at most half of the greatest. Otherwise its
 * changes would be crushed: `fromZero` is false, and the screen says so (FR-12).
 */
export function curveScale(values: readonly number[]): { at: Scale; fromZero: boolean } {
  const least = Math.min(...values)
  const greatest = Math.max(...values)
  const fromZero = least > 0 ? least <= greatest / 2 : greatest >= 0 || greatest >= least / 2
  const [from, to] = fromZero ? [Math.min(0, least), Math.max(0, greatest)] : [least, greatest]
  return { at: linear(from, to, 50), fromZero }
}

/** Dates at their true distance from each other. */
export function dayScale(days: readonly number[]): Scale {
  return linear(Math.min(...days), Math.max(...days), 50)
}
