import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Answer } from './Answer'
import { AnswerCopy } from './AnswerCopy'
import { ChartAsked } from './answerBlocks'
import { blockFor, tableOf } from './charts/blockFor'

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

  it('tri de toutes les lignes, sources comprises, seulement une fois terminé', async () => {
    const user = userEvent.setup()
    const onCite = vi.fn()
    // 60 rows: amounts from 60 down to 1, the last ones beyond what is shown first.
    const rows = Array.from({ length: 60 }, (_, i) => `| Client ${i} | ${60 - i} € [${60 - i}] |`)
    rows[1] = '| Client 1 | — [59] |'
    rows[2] = '| Client 2 | |'
    const text = table('| | Montant [1] |', '|---|---|', ...rows)
    const answer = (inProgress: boolean) => (
      <Answer
        text={text}
        inProgress={inProgress}
        citationNumbers={Array.from({ length: 60 }, (_, i) => i + 1)}
        onCite={onCite}
      />
    )
    const { rerender } = render(answer(true))
    expect(screen.queryByRole('button', { name: /^Trier/ })).not.toBeInTheDocument()

    rerender(answer(false))
    const first = zone(1).innerHTML
    const byAmount = screen.getByRole('button', { name: 'Trier par Montant' })
    const column = screen.getByRole('columnheader', { name: /Montant/ })
    const clients = () => rowsOf(1).map((row) => within(row).getAllByRole('cell')[0].textContent)

    await user.click(byAmount)
    expect(column).toHaveAttribute('aria-sort', 'ascending')
    expect(screen.getByText('Trié par Montant, ordre croissant')).toBeVisible()
    expect(rowsOf(1)).toHaveLength(50)
    expect(clients().slice(0, 3)).toEqual(['Client 59', 'Client 58', 'Client 57'])
    // The number of a row goes with it.
    await user.click(within(rowsOf(1)[0]).getByRole('button', { name: 'Ouvrir la source 1' }))
    expect(onCite).toHaveBeenLastCalledWith(1, document.activeElement)

    await user.click(byAmount)
    expect(column).toHaveAttribute('aria-sort', 'descending')
    expect(screen.getByText('Trié par Montant, ordre décroissant')).toBeVisible()
    expect(clients().slice(0, 3)).toEqual(['Client 0', 'Client 3', 'Client 4'])
    await user.click(screen.getByRole('button', { name: /^Tout afficher/ }))
    // An empty cell and a dash alone, last both ways, in their first order.
    expect(clients().slice(-2)).toEqual(['Client 1', 'Client 2'])
    await user.click(screen.getByRole('button', { name: /^Réduire/ }))

    await user.click(byAmount)
    expect(screen.queryByText(/^Trié/)).not.toBeInTheDocument()
    expect(zone(1).innerHTML).toBe(first)

    // A header without words has its button too, and one column at a time is sorted.
    await user.click(byAmount)
    await user.click(screen.getByRole('button', { name: 'Trier par la colonne 1' }))
    expect(screen.getByText('Trié par la colonne 1, ordre croissant')).toBeVisible()
    expect(column).toHaveAttribute('aria-sort', 'none')
    expect(clients().slice(0, 3)).toEqual(['Client 0', 'Client 1', 'Client 2'])
  })

  it("copie et export dans l'ordre affiché", async () => {
    const user = userEvent.setup()
    const files = savedFiles()
    const text = table('| Lot | Prix |', '|---|---|', '| A | – |', '| B | 1 234 € |', '| =C | 999 € [1] |')
    render(
      <>
        <Answer text={text} citationNumbers={[1]} onCite={() => {}} />
        <AnswerCopy text={text} citationNumbers={[1]} />
      </>,
    )
    await user.click(screen.getByRole('button', { name: 'Trier par Prix' }))

    await user.click(screen.getByRole('button', { name: 'Copier le tableau 1' }))
    expect(await navigator.clipboard.readText()).toBe("Lot\tPrix\n'=C\t999 €\nB\t1 234 €\nA\t–")
    await user.click(screen.getByRole('button', { name: 'Exporter le tableau 1 en CSV' }))
    expect((await contentOf(files[0].blob)).split('\r\n').slice(1)).toEqual([
      "'=C;999 €",
      'B;1 234 €',
      'A;–',
    ])
    // The whole answer is copied as it was written.
    await user.click(screen.getByRole('button', { name: 'Copier avec les numéros' }))
    expect((await navigator.clipboard.readText()).split('\n').at(-1)).toMatch(/^\| =C/)
  })

  it('trop de cases : texte ; texte collé dessous : paragraphe', () => {
    const wide = table('| a | b |', '|---|---|', '| 1 | 2 | 3 [1] |')
    const { container } = show(`${wide}\n\n${table('| c |', '|---|', '| 4 |', 'La **suite** [2].')}`)

    // A cell under the wrong column would mislead: as written, its source still opens.
    expect(container.querySelector('p')?.textContent).toBe(wide)
    expect(screen.getByRole('button', { name: 'Ouvrir la source 1' })).toBeVisible()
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
      within(zone(n)).getByRole('button', { name: 'Trier par a' }),
    ])
    for (const stop of stops) {
      await user.tab()
      expect(stop).toHaveFocus()
    }
  })
  const LEASES = table(
    '| Bail | Loyer |',
    '|---|---|',
    '| =Nord | 1 200 € [1] |',
    '| Sud | 950 € [2] |',
    '| Est | 1 000 € [2] |',
  )
  const BARS = blockFor(tableOf(LEASES), {
    charts: [{ views: ['bars', 'indicators'], columns: [1], sources: [1, 2] }],
  })
  const names = () =>
    within(screen.getByRole('list', { name: 'Valeurs' }))
      .getAllByRole('listitem')
      .map((row) => row.textContent)

  it('tri, vue, copie, export, retour', async () => {
    const user = userEvent.setup()
    const files = savedFiles()
    const answer = (inProgress: boolean) => (
      <Answer
        text={LEASES}
        blocks={inProgress ? undefined : [BARS]}
        inProgress={inProgress}
        citationNumbers={[1, 2]}
        onCite={() => {}}
      />
    )
    const { rerender } = render(answer(true))
    expect(screen.queryByRole('button', { name: /^Voir/ })).not.toBeInTheDocument()
    rerender(answer(false))
    // The table first, whatever can be drawn (D2).
    expect(rowsOf(1)).toHaveLength(3)
    await user.click(screen.getByRole('button', { name: 'Trier par Loyer' }))

    const graph = screen.getByRole('button', { name: 'Voir en graphique, tableau 1' })
    await user.click(graph)
    expect(await screen.findByRole('figure', { name: 'Loyer par Bail' })).toBeVisible()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(names()).toEqual(['Sud950 €', 'Est1 000 €', '=Nord1 200 €'])
    // The same button goes back: the focus has not moved.
    expect(graph).toHaveFocus()
    expect(graph).toHaveAccessibleName('Voir le tableau 1')

    await user.click(screen.getByRole('button', { name: 'Copier le tableau 1' }))
    expect(await navigator.clipboard.readText()).toBe(
      "Bail\tLoyer\nSud\t950 €\nEst\t1 000 €\n'=Nord\t1 200 €",
    )
    await user.click(screen.getByRole('button', { name: 'Exporter le tableau 1 en CSV' }))
    expect((await contentOf(files[0].blob)).split('\r\n')).toEqual([
      '\ufeffBail;Loyer',
      'Sud;950 €',
      'Est;1 000 €',
      "'=Nord;1 200 €",
    ])

    await user.click(screen.getByRole('button', { name: 'Voir en indicateurs, tableau 1' }))
    expect(screen.getAllByRole('term').map((one) => one.textContent)).toEqual(['Sud', 'Est', '=Nord'])
    await user.click(screen.getByRole('button', { name: 'Voir le tableau 1' }))
    expect(rowsOf(1).map((row) => row.textContent)).toEqual(['Sud950 € [2]', 'Est1\u00a0000 € [2]', '=Nord1\u00a0200 € [1]'])
    expect(screen.getByText('Trié par Loyer, ordre croissant')).toBeVisible()
  })

  it('copie identique, avec et sans bloc', async () => {
    const user = userEvent.setup()
    const copied: string[] = []
    const shown: string[] = []
    for (const blocks of [undefined, [], [BARS]]) {
      const { unmount } = render(
        <>
          <Answer text={LEASES} blocks={blocks} citationNumbers={[1, 2]} onCite={() => {}} />
          <AnswerCopy text={LEASES} citationNumbers={[1, 2]} />
        </>,
      )
      shown.push(zone(1).outerHTML)
      if (blocks !== undefined && blocks.length > 0) {
        await user.click(screen.getByRole('button', { name: /^Voir en graphique/ }))
      }
      for (const name of ['Copier le tableau 1', 'Copier avec les numéros']) {
        await user.click(screen.getByRole('button', { name }))
        copied.push(await navigator.clipboard.readText())
      }
      unmount()
    }
    expect(new Set(shown).size).toBe(1)
    expect(copied.slice(2)).toEqual([...copied.slice(0, 2), ...copied.slice(0, 2)])
    expect(copied[1]).toBe(LEASES)
  })

  it('colonne refusée : la phrase, sans détail', async () => {
    const text = table(
      '| Bail | Montant | Écart | **Part** |',
      '|---|---|---|---|',
      '| Nord | 1 200 € [1] | 77 € | 61 % |',
      '| Sud | 950 € [1] | 88 € | 39 % |',
    )
    const show = (block: ReturnType<typeof blockFor>) =>
      render(<Answer text={text} blocks={[block]} citationNumbers={[1]} onCite={() => {}} />)
    const drawn = blockFor(tableOf(text), {
      charts: [{ views: ['bars'], columns: [1] }],
      notFound: [2, 3],
    })
    const { container, unmount } = show(drawn)
    const said =
      "Graphique non proposé pour « Écart » et « Part » : un chiffre n'a pas été retrouvé dans sa source."
    const sentences = () => [...container.querySelectorAll('p')].map((p) => p.textContent)
    expect(sentences()).toContain(said)
    await userEvent.click(screen.getByRole('button', { name: /^Voir en graphique/ }))
    expect(await screen.findByRole('figure')).toHaveAccessibleName('Montant par Bail')
    expect(sentences()).toContain(said)
    expect(container).not.toHaveTextContent(/77|88|61|39/)
    unmount()

    // Nothing else to draw: the sentence alone.
    const alone = show(blockFor(tableOf(text), { notFound: [2] }))
    expect(alone.container).toHaveTextContent('Graphique non proposé pour « Écart » : un chiffre')
    expect(screen.queryByRole('button', { name: /^Voir/ })).not.toBeInTheDocument()
  })
  it('chargement en échec : la phrase et le tableau, puis un nouvel essai', async () => {
    const logged = vi.spyOn(console, 'error').mockImplementation(() => {})
    // Another copy of the answer, whose drawings cannot be reached.
    vi.resetModules()
    vi.doMock('./charts/Chart', () => {
      throw new Error('offline')
    })
    try {
      const { Answer: Offline } = await import('./Answer')
      render(<Offline text={LEASES} blocks={[BARS]} citationNumbers={[1, 2]} onCite={() => {}} />)
      const graph = screen.getByRole('button', { name: /^Voir en graphique/ })
      await userEvent.click(graph)
      expect(await screen.findByRole('alert')).toHaveTextContent("Cet affichage n'est pas disponible.")
      expect(rowsOf(1)).toHaveLength(3)
      expect(graph).toHaveFocus()
      expect(graph).toHaveAccessibleName('Voir en graphique, tableau 1')

      vi.doUnmock('./charts/Chart')
      await userEvent.click(graph)
      expect(await screen.findByRole('figure', { name: 'Loyer par Bail' })).toBeVisible()
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
      expect(JSON.stringify(logged.mock.calls)).not.toMatch(/Nord|1 200/)
    } finally {
      vi.doUnmock('./charts/Chart')
      vi.resetModules()
    }
  })
})

describe('graphique demandé, réponse directe (spec 065, AC-3, AC-5)', () => {
  const SALES = table('| Mois | Ventes |', '|---|---|', '| Janvier | 120 |', '| Février | 95 |')
  const drawn = (origin: 'sources' | 'message' | 'answer', sources: number[] = []) => ({
    ...blockFor(tableOf(SALES), { charts: [{ views: ['bars'], columns: [1], sources }] }),
    origin,
  })

  it.each([
    ['message', 'Chiffres de votre message'],
    ['answer', 'Chiffres de la réponse, non vérifiés'],
  ] as const)('%s : le graphique d\'abord, et d\'où viennent ses chiffres', async (origin, said) => {
    render(
      <ChartAsked value>
        <Answer text={SALES} blocks={[drawn(origin)]} />
      </ChartAsked>,
    )
    const figure = await screen.findByRole('figure', { name: 'Ventes par Mois' })
    expect(figure).toHaveTextContent(said)
    await userEvent.click(screen.getByRole('button', { name: /^Voir le tableau/ }))
    expect(screen.getByRole('table')).toBeInTheDocument()
  })

  it('sans demande, le tableau d\'abord ; une origine et des sources qui se contredisent : rien', () => {
    const { rerender } = render(<Answer text={SALES} blocks={[drawn('answer')]} />)
    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Voir en graphique/ })).toBeInTheDocument()
    rerender(<Answer text={SALES} blocks={[drawn('answer', [1])]} />)
    expect(screen.queryByRole('button', { name: /^Voir en graphique/ })).not.toBeInTheDocument()
    rerender(<Answer text={SALES} blocks={[drawn('sources')]} citationNumbers={[1]} onCite={() => {}} />)
    expect(screen.queryByRole('button', { name: /^Voir en graphique/ })).not.toBeInTheDocument()
  })
})
