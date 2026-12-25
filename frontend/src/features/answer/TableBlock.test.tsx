import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Answer } from './Answer'

const { createObjectURL: savedCreate, revokeObjectURL: savedRevoke } = URL

afterEach(() => {
  vi.restoreAllMocks()
  URL.createObjectURL = savedCreate
  URL.revokeObjectURL = savedRevoke
})

const show = (text: string) =>
  render(<Answer text={text} citationNumbers={[1, 2]} onCite={() => {}} />)

const table = (header: string, rule: string, ...rows: string[]) => [header, rule, ...rows].join('\n')

const LONG = table(
  '| N° | Client |',
  '|---|---|',
  ...Array.from({ length: 60 }, (_, i) => `| ${i + 1} | Client ${i + 1} [1] |`),
)

const zone = (n: number) => screen.getByRole('region', { name: `Tableau ${n}` })
const rowsOf = (n: number) => within(zone(n)).getAllByRole('row').slice(1)

/** The files that the browser would save, from now on. */
function savedFiles(): { name: string; blob: Blob }[] {
  const files: { name: string; blob: Blob }[] = []
  let last = new Blob()
  // jsdom has no object URLs: both are stubbed, then put back (afterEach).
  URL.createObjectURL = vi.fn((blob: Blob) => {
    last = blob
    return 'blob:http://localhost/table'
  })
  URL.revokeObjectURL = vi.fn()
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    files.push({ name: this.download, blob: last })
  })
  return files
}

/** With its first mark, which `Blob.text()` would drop. */
const contentOf = async (blob: Blob) =>
  new TextDecoder('utf-8', { ignoreBOM: true }).decode(await blob.arrayBuffer())

describe('TableBlock', () => {
  it('alignement et lignes restantes', async () => {
    const user = userEvent.setup()
    show(`${table('| a | b | c | d |', '|:--|:-:|--:|---|', '| 1 | 2 | 3 | 4 |')}\n\n${LONG}`)

    const aligned = ['text-left', 'text-center', 'text-right', 'text-start']
    for (const cells of [
      within(zone(1)).getAllByRole('columnheader'),
      within(zone(1)).getAllByRole('cell'),
    ]) {
      cells.forEach((cell, i) => expect(cell).toHaveClass(aligned[i]))
    }

    // The first lines, how many are left, then all of them.
    expect(rowsOf(2)).toHaveLength(50)
    expect(screen.getByText('Il reste 10 lignes.')).toBeVisible()
    const all = screen.getByRole('button', { name: 'Tout afficher (60 lignes) du tableau 2' })
    expect(all).toHaveAttribute('aria-expanded', 'false')
    all.focus()
    await user.keyboard('{Enter}')
    expect(rowsOf(2)).toHaveLength(60)
    expect(screen.queryByText(/Il reste/)).not.toBeInTheDocument()
    const less = screen.getByRole('button', { name: 'Réduire le tableau 2' })
    expect(less).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(rowsOf(2)).toHaveLength(50)

    // The short one has nothing to unfold.
    expect(screen.getAllByRole('button', { name: /^(Tout afficher|Réduire)/ })).toHaveLength(1)
  })

  it('une seule ligne restante est au singulier', () => {
    show(LONG.split('\n').slice(0, 53).join('\n'))

    expect(screen.getByText('Il reste 1 ligne.')).toBeVisible()
  })

  it('copie et export : toutes les lignes, sans numéros de source', async () => {
    const user = userEvent.setup() // gives the page a clipboard
    const files = savedFiles()
    show(
      [
        table(
          '| Critère [1] | **Valeur** |',
          '|---|---|',
          '| égal | =1+1 |',
          '| arobase | &#32;@SOMME(A1) |',
          '| plus | +cmd |',
          '| moins | -2+3 |',
          '| saut de ligne | un<br>deux |',
          '| point-virgule | a ; b |',
          '| guillemets | dit "oui" |',
          '| العقد | ثلاثة أشهر [2] |',
          '| nombre | -5,2 |',
          '| pourcentage | 12 % [1] |',
          '| au milieu | *trois* mois [1][2], puis un [1] an |',
          '| code | `prix[1]` et [9] |',
          '| lien | [le guide](https://guide.example) |',
          '| ligne courte |',
        ),
        LONG,
      ].join('\n\n'),
    )

    await user.click(screen.getByRole('button', { name: 'Exporter le tableau 1 en CSV' }))
    await user.click(screen.getByRole('button', { name: 'Exporter le tableau 2 en CSV' }))
    expect(files.map(({ name }) => name)).toEqual(['tableau-1.csv', 'tableau-2.csv'])
    expect(files[0].blob.type).toBe('text/csv;charset=utf-8')
    expect((await contentOf(files[0].blob)).split('\r\n')).toEqual([
      '\ufeffCritère;Valeur',
      "égal;'=1+1",
      "arobase;'@SOMME(A1)",
      "plus;'+cmd",
      "moins;'-2+3",
      'saut de ligne;"un\ndeux"',
      'point-virgule;"a ; b"',
      'guillemets;"dit ""oui"""',
      'العقد;ثلاثة أشهر',
      'nombre;-5,2',
      'pourcentage;12 %',
      'au milieu;trois mois, puis un an',
      'code;prix[1] et [9]',
      'lien;le guide',
      'ligne courte;',
    ])

    // Reduced on the screen, whole in the file and in the copy.
    expect(rowsOf(2)).toHaveLength(50)
    expect((await contentOf(files[1].blob)).split('\r\n')).toHaveLength(61)
    await user.click(screen.getByRole('button', { name: 'Copier le tableau 2' }))
    const copied = (await navigator.clipboard.readText()).split('\n')
    expect(copied).toHaveLength(61)
    expect(copied[60]).toBe('60\tClient 60')

    await user.click(screen.getByRole('button', { name: 'Copier le tableau 1' }))
    const cells = (await navigator.clipboard.readText()).split('\n').map((row) => row.split('\t'))
    expect(cells).toContainEqual(['pourcentage', '12 %'])
    expect(cells).toContainEqual(['égal', "'=1+1"])
  })

  it('trop de cases : texte ; texte collé dessous : paragraphe', () => {
    const wide = table('| a | b |', '|---|---|', '| 1 | 2 | 3 [1] |')
    const { container } = show(`${wide}\n\n${table('| c |', '|---|', '| 4 |', 'La **suite** [2].')}`)

    // A cell under the wrong column would mislead: as written, its source still opens.
    expect(container.querySelector('p')?.textContent).toBe(wide)
    expect(screen.getByRole('button', { name: 'Ouvrir la citation 1' })).toBeVisible()
    expect(rowsOf(1).map((row) => row.textContent)).toEqual(['4'])
    const below = screen.getByText('suite').closest('p')
    expect(below).toHaveTextContent('La suite [2].')
    expect(zone(1)).not.toContainElement(below)
  })

  it('au clavier : le tableau, ses actions, puis le tableau suivant', async () => {
    const user = userEvent.setup()
    const small = table('| a |', '|---|', '| 1 |')
    show(`${small}\n\n${small}`)

    const stops = [1, 2].flatMap((n) => [
      screen.getByRole('button', { name: `Copier le tableau ${n}` }),
      screen.getByRole('button', { name: `Exporter le tableau ${n} en CSV` }),
      zone(n),
    ])
    for (const stop of stops) {
      await user.tab()
      expect(stop).toHaveFocus()
    }
  })
})
