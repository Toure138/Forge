import { afterEach, describe, expect, it, vi } from 'vitest'
import { type Colored, highlight } from './highlight'
import type { Grammar } from './languages'

/** For each language of FR-11, a code and one of its words with the colour it takes. */
const CODES: [string, Grammar, string, string, string][] = [
  ['Python', 'python', '@cache\ndef total(prix):\n    return sum(prix)  # tout\n', 'def', 'keyword'],
  ['JavaScript', 'javascript', 'const total = `Total : ${a + 1}`\n', 'const', 'keyword'],
  ['TypeScript', 'typescript', 'interface Client { nom: string }', 'interface', 'keyword'],
  ['SQL', 'sql', "SELECT nom FROM clients WHERE ville = 'Oran';", "'Oran'", 'string'],
  ['HTML', 'xml', '<p class="a">x</p><style>a { top: 0 }</style>', '"a"', 'string'],
  ['CSS', 'css', '.prix { color: #fff; margin: 0 2px }', '.prix', 'name'],
  ['Java', 'java', 'public class Prix { int n = 12; }', '12', 'number'],
  ['Bash', 'bash', 'for f in *.txt; do\n  echo "$f"\ndone', 'for', 'keyword'],
  ['JSON', 'json', '{"prix": 12.5, "payé": true}', '"prix"', 'name'],
  ['YAML', 'yaml', 'prix: 12\n# la liste\nnoms:\n  - "Sara"\n', '# la liste', 'comment'],
  ['XML', 'xml', '<?xml version="1.0"?>\n<!-- vide --><prix n="1"/>', '<!-- vide -->', 'comment'],
  ['Go', 'go', 'func main() {\n\tfmt.Println("a")\n}', 'func', 'keyword'],
  ['Rust', 'rust', 'fn main() {\r\n    println!("a");\r\n}', 'fn', 'keyword'],
  ['C++', 'cpp', '#include <vector>\nint main() { return 0; }', 'return', 'keyword'],
]

const SIZE = 20_000
const filled = (text: string) => text.repeat(Math.ceil(SIZE / text.length)).slice(0, SIZE)

/** Codes that a grammar, or its version 11.11, reads in a time out of proportion with their length. */
const HOSTILE: [string, Grammar, string][] = [
  ['bash, mot sans fin', 'bash', filled('a')],
  ['rust, commentaires ouverts', 'rust', filled('/* ')],
  ['rust, chaînes ouvertes', 'rust', filled('r#"')],
  ['yaml, ligne sans clé', 'yaml', filled('a ')],
  ['javascript, lignes vides', 'javascript', filled('\n')],
  ['javascript, mot sans fin', 'javascript', filled('_')],
  ['typescript, étiquettes', 'typescript', filled(' a:')],
  ['c++, longs mots', 'cpp', filled(`${'a'.repeat(200)} `)],
  ['java, mot sans fin', 'java', filled('$')],
  ['xml, balises ouvertes', 'xml', filled('<a ')],
  ['xml, scripts et styles', 'xml', filled('<script><style>')],
]

const textOf = (parts: readonly Colored[] | undefined) => parts?.map((part) => part.text).join('')

afterEach(() => {
  vi.doUnmock('highlight.js/lib/languages/sql')
  vi.resetModules()
})

describe('highlight', () => {
  it.each(CODES)('chaque langage a sa couleur, texte identique : %s', (_, grammar, code, word, color) => {
    const parts = highlight(code, grammar)

    expect(textOf(parts)).toBe(code)
    expect(parts).toContainEqual({ text: word, color })
  })

  it('un code dans un autre garde ses couleurs', () => {
    const parts = highlight('<script>let a = 1</script>', 'xml')

    expect(parts).toContainEqual({ text: 'let', color: 'keyword' })
  })

  it('balises, emoji et signes de Markdown : le même texte', () => {
    const code = '  "<b>&amp;</b>" 👩🏽‍💻 **2** prix[1] \u202e\t\n\n'

    for (const [, grammar] of CODES) expect(textOf(highlight(code, grammar))).toBe(code)
  })

  it('code trop long : sans couleur', () => {
    const code = filled('SELECT 1;\n')

    expect(textOf(highlight(code, 'sql'))).toBe(code)
    expect(highlight(`${code};`, 'sql')).toBeUndefined()
  })

  it.each(HOSTILE)('code hostile, pas de blocage : %s', (_, grammar, code) => {
    const start = performance.now()
    const parts = highlight(code, grammar)

    // A very wide bound: these take less than a second, against a time that explodes.
    expect(performance.now() - start).toBeLessThan(4_000)
    expect(textOf(parts) ?? code).toBe(code)
  })

  it('grammaire en échec : sans couleur, et rien dans la console', async () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    vi.resetModules()
    vi.doMock('highlight.js/lib/languages/sql', () => ({
      default: () => ({
        name: 'SQL',
        contains: [
          {
            begin: /SELECT/,
            'on:begin': () => {
              throw new Error('broken')
            },
          },
        ],
      }),
    }))
    const { highlight: broken } = await import('./highlight')

    expect(broken('SELECT 1', 'sql')).toBeUndefined()
    expect(textOf(broken('{}', 'json'))).toBe('{}')
    expect(error).not.toHaveBeenCalled()
  })
})
