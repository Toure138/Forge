/**
 * Draws the formulas of an answer (spec 025, plan P5). Loaded on demand, with its style and its
 * fonts, all served by Forge: only `Formula` imports this file, and never at the start.
 *
 * A formula is written by a model, and a trapped document can dictate it. Whatever is refused,
 * invalid or too costly gives `undefined`: the formula is then shown as it is written.
 */
import katex from 'katex'
import 'katex/dist/katex.min.css'
import './formula.css'

/** The opening sign, the closing one, and if the formula stands on its own line. */
const SIGNS = [
  ['$$', '$$', true],
  ['\\[', '\\]', true],
  ['\\(', '\\)', false],
  ['$', '$', false],
] as const

const MAX_LENGTH = 2_000
/** In times the size of the text. */
const MAX_SIZE = 10
const MAX_EXPANSIONS = 500
/** What the definitions of a formula may add to it. */
const MAX_ADDED_SIGNS = 10_000

/**
 * `maxExpand` counts the uses of a definition, not what they add: 300 uses of a definition of 900
 * letters block the page for a minute. So a definition may be used less when the formula is long,
 * and those whose result can grow from one use to the next (an argument repeated, `\edef`) are
 * refused.
 */
const DEFINES = /\\(?:[gex]?def|let|futurelet|(?:new|renew|provide)command)(?![A-Za-z@])/
const GROWS = /#|\\[ex]def(?![A-Za-z@])/

/** These write in the console, where no text of an answer may go. */
const WRITES_IN_CONSOLE = /\\(?:message|errmessage|show)(?![A-Za-z@])/

/** The colour that KaTeX gives to a command it refuses, which no formula has a reason to use. */
const REFUSED_COLOR = '#cc0001'

export function drawFormula(text: string): HTMLElement | undefined {
  const signs = SIGNS.find(
    ([open, close]) =>
      text.length > open.length + close.length && text.startsWith(open) && text.endsWith(close),
  )
  if (signs === undefined) return undefined
  const [open, close, displayMode] = signs
  const formula = text.slice(open.length, -close.length)
  const defines = DEFINES.test(formula)
  if (
    formula.trim() === '' ||
    formula.length > MAX_LENGTH ||
    WRITES_IN_CONSOLE.test(formula) ||
    (defines && GROWS.test(formula))
  ) {
    return undefined
  }

  let refused = false
  const drawn = document.createElement('span')
  drawn.className = displayMode ? 'formula-block' : 'formula-line'
  try {
    katex.render(formula, drawn, {
      displayMode,
      output: 'htmlAndMathml',
      throwOnError: true,
      // An address, an image, a class, a style: refused, and the whole formula with it.
      trust: () => {
        refused = true
        return false
      },
      errorColor: REFUSED_COLOR,
      // Nothing in the console. After a lone `%`, KaTeX would drop the end of the formula.
      strict: (code) => {
        if (code === 'commentAtEnd') refused = true
        return 'ignore'
      },
      maxSize: MAX_SIZE,
      maxExpand: defines
        ? Math.min(MAX_EXPANSIONS, Math.floor(MAX_ADDED_SIGNS / formula.length))
        : MAX_EXPANSIONS,
      // New at each formula: a definition ends with the formula that holds it.
      macros: {},
      globalGroup: false,
    })
  } catch {
    // Its message quotes the formula: neither shown nor logged.
    return undefined
  }
  // An address with a disguised protocol is refused before `trust` is asked.
  if (refused || drawn.querySelector(`[mathcolor="${REFUSED_COLOR}"]`) !== null) return undefined
  return drawn
}
