import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CodeBlock } from './CodeBlock'

const { createObjectURL: savedCreate, revokeObjectURL: savedRevoke } = URL

afterEach(() => {
  vi.restoreAllMocks()
  URL.createObjectURL = savedCreate
  URL.revokeObjectURL = savedRevoke
})

/** Every language of FR-11, as a model may write it, with its name and the end of its file name. */
const LANGUAGES = [
  ['python', 'Python', 'py.txt'],
  ['js', 'JavaScript', 'js.txt'],
  ['TypeScript', 'TypeScript', 'ts'],
  ['sql', 'SQL', 'sql'],
  ['HTML', 'HTML', 'html.txt'],
  ['css', 'CSS', 'css'],
  ['java', 'Java', 'java'],
  ['bash', 'Bash', 'sh.txt'],
  ['json', 'JSON', 'json'],
  ['yml', 'YAML', 'yaml'],
  ['xml', 'XML', 'xml.txt'],
  ['go', 'Go', 'go'],
  ['rust', 'Rust', 'rs'],
  ['c++', 'C++', 'cpp'],
] as const

type Written = string | undefined

/** What the model wrote; the name shown, the end of the names of the buttons, the name of the zone. */
const NAMES: [Written, string, string, string][] = [
  ...LANGUAGES.map(
    ([written, name]): [Written, string, string, string] => [
      written,
      name,
      `le code ${name}`,
      `Code ${name}`,
    ],
  ),
  [undefined, 'Code', 'le code', 'Code'],
  ['cobol', 'cobol', 'le code cobol', 'Code cobol'],
  ['constructor', 'constructor', 'le code constructor', 'Code constructor'],
]

/** What the model wrote; the end of the name of the button, the name of the file. */
const FILES: [Written, string, string][] = [
  ...LANGUAGES.map(([written, name, end]): [Written, string, string] => [
    written,
    `le code ${name}`,
    `code.${end}`,
  ]),
  [undefined, 'le code', 'code.txt'],
  ['../../virus.exe', 'le code ../../virus.exe', 'code.txt'],
]

/** Spaces, blank lines, a tab, HTML and Markdown: nothing of it may change. */
const CODE = '  si (a < b) {\n\n\tprix[1] = "<b>&amp;</b>" **2**  \n}'

const zone = (name: string) => screen.getByRole('region', { name })

/** Downloads the block shown, and tells the file that the browser would save. */
async function download(name: string): Promise<{ name: string; blob: Blob }> {
  let blob: Blob | undefined
  let file = ''
  // jsdom has no object URLs: both are stubbed, then put back (afterEach).
  URL.createObjectURL = vi.fn((saved: Blob) => {
    blob = saved
    return 'blob:http://localhost/code'
  })
  URL.revokeObjectURL = vi.fn()
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    file = this.download
  })
  await userEvent.click(screen.getByRole('button', { name }))
  if (blob === undefined) throw new Error('Nothing was saved')
  return { name: file, blob }
}

describe('CodeBlock', () => {
  it.each(NAMES)('nom, texte et copie exacts : %s', async (written, name, subject, label) => {
    const user = userEvent.setup() // gives the page a clipboard
    render(<CodeBlock code={CODE} language={written} />)

    expect(screen.getByText(name)).toBeVisible()
    const code = zone(label)
    expect(code.textContent).toBe(CODE)
    // It keeps its spaces, scrolls by itself, and the keyboard reaches it.
    expect(code).toHaveClass('whitespace-pre', 'overflow-x-auto')
    expect(code).toHaveAttribute('tabindex', '0')
    expect(code.closest('[dir]')).toHaveAttribute('dir', 'ltr')

    const copy = screen.getByRole('button', { name: `Copier ${subject}` })
    await user.click(copy)
    expect(await navigator.clipboard.readText()).toBe(CODE)
    expect(screen.getByText('Texte copié.')).toHaveRole('status')
  })

  it('long : réduit, copié en entier', async () => {
    const user = userEvent.setup()
    const lines = Array.from({ length: 45 }, (_, i) => `ligne ${i + 1}`)
    const { rerender } = render(<CodeBlock code={lines.join('\n')} language="sql" />)

    expect(zone('Code SQL').textContent).toBe(lines.slice(0, 30).join('\n'))
    await user.click(screen.getByRole('button', { name: 'Copier le code SQL' }))
    expect(await navigator.clipboard.readText()).toBe(lines.join('\n'))

    const all = screen.getByRole('button', { name: 'Tout afficher (45 lignes) du code SQL' })
    expect(all).toHaveAttribute('aria-expanded', 'false')
    all.focus()
    await user.keyboard('{Enter}')
    expect(zone('Code SQL').textContent).toBe(lines.join('\n'))
    const less = screen.getByRole('button', { name: 'Réduire le code SQL' })
    expect(less).toHaveFocus()
    expect(less).toHaveAttribute('aria-expanded', 'true')
    await user.keyboard('{Enter}')
    expect(zone('Code SQL').textContent).toBe(lines.slice(0, 30).join('\n'))

    // At the limit, nothing is hidden: no button.
    rerender(<CodeBlock code={lines.slice(0, 30).join('\n')} language="sql" />)
    expect(screen.queryByRole('button', { name: /Tout afficher|Réduire/ })).not.toBeInTheDocument()
  })

  it.each(FILES)(
    'nom de fichier fermé, texte pour un langage exécutable : %s',
    async (written, subject, file) => {
      render(<CodeBlock code={CODE} language={written} />)

      const saved = await download(`Télécharger ${subject}`)
      expect(saved.name).toBe(file)
      expect(saved.blob.type).toBe('text/plain;charset=utf-8')
      expect(await saved.blob.text()).toBe(CODE)
    },
  )

  it('caractères invisibles visibles, et gardés dans la copie', async () => {
    const user = userEvent.setup()
    // The comment seems closed before `admin`, while the program reads the contrary.
    const code = 'if (role) { /*\u202e } \u2066if (admin)\u2069 */\nnom\u200b = "\u{e0041}\ufeff"\r\nfin'
    render(<CodeBlock code={code} language="js" />)

    const shown = zone('Code JavaScript')
    expect(shown.textContent).toBe(
      'if (role) { /*U+202E } U+2066if (admin)U+2069 */\nnomU+200B = "U+E0041U+FEFF"\nfin',
    )
    expect(within(shown).getByText('U+202E')).toBeVisible()
    expect(screen.getByText(/contient des caractères invisibles/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Copier le code JavaScript' }))
    expect(await navigator.clipboard.readText()).toBe(code)
  })

  it('coloré, sans changer une ligne ni un caractère', async () => {
    // The comment holds the 30th line: its colour comes from the whole code.
    const lines = ['def total():', '  """', ...Array.from({ length: 40 }, (_, i) => `ligne ${i}`), '  """']
    render(<CodeBlock code={lines.join('\r\n')} language="python" />)

    const code = zone('Code Python')
    const before = code.textContent
    expect(await within(code).findByText('def')).toHaveClass('text-code-keyword')
    expect(within(code).getByText(/ligne 27/)).toHaveClass('text-code-string')
    expect(code.textContent).toBe(before)
    expect(before).toBe(lines.slice(0, 30).join('\n'))
    await userEvent.click(screen.getByRole('button', { name: /^Tout afficher/ }))
    expect(code.textContent).toBe(lines.join('\n'))
  })

  it.each([undefined, 'cobol', 'constructor'])(
    'sans langage connu : aucune couleur, jamais devinée (%s)',
    async (language) => {
      render(
        <>
          <CodeBlock code="def total(): return 1" language={language} />
          <CodeBlock code="def total(): return 1" language="python" />
        </>,
      )

      const [unknown, known] = screen.getAllByRole('region')
      expect(await within(known).findByText('def')).toHaveClass('text-code-keyword')
      expect(unknown.querySelector('span')).toBeNull()
    },
  )

  it('pas encore fermé : la couleur attend la fin du bloc', async () => {
    const block = (growing: boolean) => (
      <>
        <CodeBlock code="def total(): return 1" language="python" growing={growing} />
        <CodeBlock code="SELECT 1" language="sql" />
      </>
    )
    const { rerender } = render(block(true))
    await within(zone('Code SQL')).findByText('SELECT')

    expect(zone('Code Python').querySelector('span')).toBeNull()
    rerender(block(false))
    expect(within(zone('Code Python')).getByText('def')).toHaveClass('text-code-keyword')
  })

  it('un caractère caché reste visible dans un code coloré', async () => {
    render(<CodeBlock code={'x = "a\u202eb"'} language="python" />)

    const code = zone('Code Python')
    await vi.waitFor(() => expect(code.querySelector('.text-code-string')).not.toBeNull())
    expect(code.textContent).toBe('x = "aU+202Eb"')
    expect(within(code).getByText('U+202E')).toHaveClass('text-warn')
  })

  it('un emoji composé et l’arabe ne sont pas des caractères cachés', () => {
    const code = 'x = "👩🏽‍💻 ❤️ مرحبا"'
    render(<CodeBlock code={code} />)

    expect(zone('Code').textContent).toBe(code)
    expect(screen.queryByText(/caractères invisibles/)).not.toBeInTheDocument()
  })

  it('un nom de langage piégé reste un texte court', () => {
    const name = `<img src=x>\u202e${'a'.repeat(500)}`
    const { container } = render(<CodeBlock code="x" language={name} />)

    expect(container.querySelector('img')).toBeNull()
    expect(container.textContent).toContain('<img src=x>U+202Eaaa')
    expect(container.textContent).not.toContain('\u202e')
    expect(container.textContent?.length).toBeLessThan(400)
  })
})
