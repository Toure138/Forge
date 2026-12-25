import { hiddenMadeVisible } from './invisible'

/** The names of the grammars that colour a code (`highlight.ts`). HTML is read as XML. */
export type Grammar =
  | 'python'
  | 'javascript'
  | 'typescript'
  | 'sql'
  | 'xml'
  | 'css'
  | 'java'
  | 'bash'
  | 'json'
  | 'yaml'
  | 'go'
  | 'rust'
  | 'cpp'

export interface Language {
  name: string
  /** The end of the name of a downloaded file. */
  extension: string
  /** Absent for an unknown language: its code has no colour (FR-11). */
  grammar?: Grammar
}

/**
 * The languages of FR-11. A code that a computer may run on a double click is saved as a text
 * (H4): a trapped document can dictate it.
 */
const LANGUAGES: readonly (Language & { written: readonly string[] })[] = [
  { name: 'Python', extension: 'py.txt', grammar: 'python', written: ['python', 'py', 'python3'] },
  {
    name: 'JavaScript',
    extension: 'js.txt',
    grammar: 'javascript',
    written: ['javascript', 'js', 'mjs', 'cjs', 'jsx'],
  },
  {
    name: 'TypeScript',
    extension: 'ts',
    grammar: 'typescript',
    written: ['typescript', 'ts', 'mts', 'cts', 'tsx'],
  },
  {
    name: 'SQL',
    extension: 'sql',
    grammar: 'sql',
    written: ['sql', 'postgresql', 'postgres', 'mysql', 'sqlite'],
  },
  { name: 'HTML', extension: 'html.txt', grammar: 'xml', written: ['html', 'htm', 'xhtml'] },
  { name: 'CSS', extension: 'css', grammar: 'css', written: ['css'] },
  { name: 'Java', extension: 'java', grammar: 'java', written: ['java'] },
  { name: 'Bash', extension: 'sh.txt', grammar: 'bash', written: ['bash', 'sh', 'zsh'] },
  { name: 'JSON', extension: 'json', grammar: 'json', written: ['json'] },
  { name: 'YAML', extension: 'yaml', grammar: 'yaml', written: ['yaml', 'yml'] },
  { name: 'XML', extension: 'xml.txt', grammar: 'xml', written: ['xml'] },
  { name: 'Go', extension: 'go', grammar: 'go', written: ['go', 'golang'] },
  { name: 'Rust', extension: 'rs', grammar: 'rust', written: ['rust', 'rs'] },
  { name: 'C++', extension: 'cpp', grammar: 'cpp', written: ['c++', 'cpp', 'cc', 'cxx', 'hpp'] },
]

// A map, not an object: `constructor` is not a language.
const BY_WRITTEN_NAME = new Map(
  LANGUAGES.flatMap((language) => language.written.map((name) => [name, language] as const)),
)

const LONGEST_NAME = 30

/**
 * The language that a model wrote above a code, or `undefined` if it wrote none: never a guess
 * (H3). An unknown one keeps its written name, short and without hidden characters, and is saved
 * as a text: nothing of the answer goes into the name of a file (FR-13).
 */
export function languageOf(written: string | null | undefined): Language | undefined {
  const name = written?.trim() ?? ''
  if (name === '') return undefined
  const known = BY_WRITTEN_NAME.get(name.toLowerCase())
  if (known !== undefined) return known
  const chars = [...name.slice(0, 2 * LONGEST_NAME)]
  const short = chars.slice(0, LONGEST_NAME).join('')
  const shown = hiddenMadeVisible(short).map((piece) => piece.text).join('')
  return { name: short.length < name.length ? `${shown}…` : shown, extension: 'txt' }
}
