import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { mockFetch } from '../../../test/fetch'
import { chartOf } from '../chartOf'
import { OpenedSource } from '../openedSource'
import { Chart } from './Chart'
import { blockFor, tableOf } from './blockFor'

type Wanted = Parameters<typeof blockFor>[1]
type Shown = Partial<Pick<Parameters<typeof Chart>[0], 'kind' | 'order'>>

/** The chart of the table of `text`, as `TableBlock` shows it. */
function show(text: string, wanted: Wanted, { kind = 'graph', order }: Shown = {}) {
  const table = tableOf(text)
  const read = chartOf(table, blockFor(table, wanted))
  if (read.state === 'invalid') throw new Error('Invalid block')
  const onCite = vi.fn()
  const { container } = render(
    <OpenedSource value={{ onCite }}>
      <Chart drawing={read.drawing} kind={kind} order={order ?? table.rows.map((_, i) => i)} />
    </OpenedSource>,
  )
  return { onCite, container, figure: screen.getByRole('figure') }
}

const lines = (...written: string[]) => written.join('\n')

const DATES = lines(
  '| Mois | Loyer | Charges |',
  '|---|---|---|',
  '| 2025-06-01 | 1 100 € [1] | 1 050 € [2] |',
  '| 2025-01-01 | 1 000 € | 1 020 € |',
  '| 2025-02-01 | non trouvé | 1 030 € |',
  '| 2025-03-01 | 1 200 € | 1 040 € |',
)
const CURVE: Wanted = {
  charts: [{ views: ['curve', 'bars'], columns: [1, 2], sources: [1, 2] }],
  days: ['2025-06-01', '2025-01-01', '2025-02-01', '2025-03-01'],
}

/** The rows drawn, each as it is read. */
const rowsOf = (figure: HTMLElement) =>
  within(within(figure).getByRole('list', { name: 'Valeurs' }))
    .getAllByRole('listitem')
    .map((row) => row.textContent)

const LEASES = lines(
  '| Bail | Loyer | Charges |',
  '|---|---|---|',
  '| Nord | 1 200 € [1] | 90 € [2] |',
  '| Sud | **950,50 €** [1] | -45,25 € |',
  '| Est | non trouvé | 0 € |',
  '| Total | 2 150,50 € | |',
)
const TWO_SERIES: Wanted = {
  charts: [{ views: ['bars'], columns: [1, 2], sources: [1, 2] }],
  leftOut: [3],
}

/** Every number that a figure says, those of its sources and of its count aside. */
function numbersIn(figure: HTMLElement): Set<string> {
  const walker = document.createTreeWalker(figure, NodeFilter.SHOW_TEXT)
  const texts: string[] = []
  while (walker.nextNode()) texts.push(walker.currentNode.textContent ?? '')
  const said = texts.join('|').replace(/\d+\| valeurs|\[\|\d+\|\]/g, '')
  return new Set(said.match(/\d(?:[\d .,]*\d)?/g))
}

describe('Chart', () => {
  it('barres : titre, noms, valeurs écrites', () => {
    const { figure } = show('| Bail | Loyer |\n|---|---|\n| Nord | 1 200 € [1] |\n| Sud | 950,50 € |', {
      charts: [{ views: ['bars'], columns: [1] }],
    })
    expect(figure).toHaveAccessibleName('Loyer par Bail')
    expect(rowsOf(figure)).toEqual(['Nord1 200 €', 'Sud950,50 €'])
    // One series: the title names it, without a legend nor a choice.
    expect(within(figure).queryByRole('list', { name: 'Séries' })).not.toBeInTheDocument()
    expect(screen.queryByRole('group')).not.toBeInTheDocument()
  })

  it('non renseigné, total signalé', () => {
    const { figure } = show(LEASES, TWO_SERIES)
    expect(rowsOf(figure)).toEqual([
      'NordLoyer : 1 200 €Charges : 90 €',
      'SudLoyer : 950,50 €Charges : -45,25 €',
      'EstLoyer : non renseignéCharges : 0 €',
    ])
    expect(figure).toHaveTextContent('Ligne « Total » non dessinée.')
  })

  it('nom, résumé, un signe par série', () => {
    const { figure } = show(LEASES, TWO_SERIES)
    expect(figure).toHaveAccessibleName('Loyer, Charges par Bail')
    expect(figure).toHaveAccessibleDescription(
      'Barres. 5 valeurs, de -45,25 € (Sud, Charges) à 1 200 € (Nord, Loyer).',
    )
    const legend = within(within(figure).getByRole('list', { name: 'Séries' })).getAllByRole('listitem')
    expect(legend.map((one) => one.textContent)).toEqual(['Loyer', 'Charges'])
    // Not only another colour: the same signs, without their colours, still differ.
    const signs = legend.map((one) => one.firstElementChild?.outerHTML.replace(/text-series-\d/, ''))
    expect(new Set(signs).size).toBe(2)
  })

  it('ouvrir la source 2 depuis les barres', async () => {
    const { figure, onCite } = show(LEASES, TWO_SERIES)
    expect(within(figure).getByText(/^Chiffres retrouvés dans les sources/)).toBeVisible()
    const source = within(figure).getByRole('button', { name: 'Ouvrir la source 2' })
    await userEvent.click(source)
    expect(onCite).toHaveBeenCalledExactlyOnceWith(2, source)
  })

  it('aucune graduation', () => {
    const { figure } = show(LEASES, TWO_SERIES)
    // The numbers of the table, and the zero of the bars.
    expect(numbersIn(figure)).toEqual(new Set(['1 200', '950,50', '90', '45,25', '0']))
  })
  it('courbe : valeurs écrites, sources, coupure sur une valeur absente', async () => {
    const { figure, onCite } = show(DATES, CURVE)
    expect(figure).toHaveAccessibleName('Loyer, Charges par Mois')
    expect(figure).toHaveAccessibleDescription(
      'Courbe. 7 valeurs, de 1 000 € (2025-01-01, Loyer) à 1 200 € (2025-03-01, Loyer).',
    )
    expect(rowsOf(figure)[1]).toBe('2025-02-01Loyer : non renseignéCharges : 1 030 €')
    // Four dates: three parts for « Charges »; only the last one for « Loyer », cut in February.
    const parts = [1, 2].map((n) => figure.querySelectorAll(`svg .text-series-${n} line`).length)
    expect(parts).toEqual([1, 3])
    const legend = within(within(figure).getByRole('list', { name: 'Séries' })).getAllByRole('listitem')
    expect(new Set(legend.map((one) => one.querySelector('path')?.getAttribute('d'))).size).toBe(2)
    await userEvent.click(within(figure).getByRole('button', { name: 'Ouvrir la source 2' }))
    expect(onCite).toHaveBeenCalledWith(2, expect.anything())

    // No number of its own: those of the table, and here not even the zero.
    const written = DATES.replace(/\[\d\]/g, '').match(/\d[\d ]*/g)?.map((n) => n.trim())
    expect([...numbersIn(figure)].filter((n) => !written?.includes(n))).toEqual([])

    // The same as bars, then back.
    const kinds = within(screen.getByRole('group', { name: 'Genre du graphique' }))
    expect(kinds.getByRole('button', { name: 'Courbe' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(kinds.getByRole('button', { name: 'Barres' }))
    expect(figure).toHaveAccessibleDescription(/^Barres\. 7 valeurs/)
    expect(kinds.getByRole('button', { name: 'Barres' })).toHaveFocus()
  })

  it('échelle dite', () => {
    const STARTS = "L'échelle ne part pas de zéro."
    expect(show(DATES, CURVE).figure).toHaveTextContent(STARTS)
    cleanup()
    const low = '| Mois | Prix |\n|---|---|\n| 01/2025 | 10 € [1] |\n| 02/2025 | 30 € |'
    const { figure } = show(low, {
      charts: [{ views: ['curve'], columns: [1] }],
      days: ['2025-01-01', '2025-02-01'],
    })
    expect(figure).not.toHaveTextContent(STARTS)
    expect(numbersIn(figure)).toContain('0')
  })

  it('une courbe garde l’ordre des dates', async () => {
    const { figure } = show(DATES, CURVE, { order: [3, 0, 2, 1] })
    const dates = () => rowsOf(figure).map((row) => row?.slice(0, 10))
    expect(dates()).toEqual(['2025-01-01', '2025-02-01', '2025-03-01', '2025-06-01'])
    // The bars follow the order of the table.
    await userEvent.click(screen.getByRole('button', { name: 'Barres' }))
    expect(dates()).toEqual(['2025-03-01', '2025-06-01', '2025-02-01', '2025-01-01'])
  })

  it('deux unités : la personne choisit la colonne', async () => {
    const { figure } = show(LEASES, {
      charts: [
        { views: ['bars'], columns: [1] },
        { views: ['bars'], columns: [2], sources: [2] },
      ],
      leftOut: [3],
    })
    expect(figure).toHaveAccessibleName('Loyer par Bail')
    const choice = within(screen.getByRole('group', { name: 'Colonne à voir' }))
    expect(choice.getByRole('button', { name: 'Loyer' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(choice.getByRole('button', { name: 'Charges' }))
    expect(screen.getByRole('figure')).toHaveAccessibleName('Charges par Bail')
    expect(rowsOf(screen.getByRole('figure'))[0]).toBe('Nord90 €')
    expect(screen.queryByRole('button', { name: 'Ouvrir la source 1' })).not.toBeInTheDocument()
    expect(choice.getByRole('button', { name: 'Charges' })).toHaveFocus()
  })
  it('indicateurs : noms, valeurs écrites, sources', async () => {
    const contract = lines(
      '| Point | Valeur |',
      '|---|---|',
      '| Montant | 1 234,50 € [1] |',
      '| Durée | **36 mois** [2] |',
      '| Dépôt | – |',
      '| Total | 5 |',
    )
    const { figure, onCite } = show(
      contract,
      { charts: [{ views: ['indicators'], columns: [1], sources: [1, 2] }], leftOut: [3] },
      { kind: 'indicators', order: [1, 0, 2, 3] },
    )
    expect(figure).toHaveAccessibleName('Valeur par Point')
    // Nothing says that they have the same unit: the smallest would mean nothing.
    expect(figure).toHaveAccessibleDescription('Indicateurs. 2 valeurs.')
    const terms = within(figure).getAllByRole('term').map((term) => term.textContent)
    const values = within(figure).getAllByRole('definition').map((value) => value.textContent)
    expect(terms).toEqual(['Durée', 'Montant', 'Dépôt'])
    expect(values).toEqual(['36 mois', '1 234,50 €', 'non renseigné'])
    expect(figure).toHaveTextContent('Ligne « Total » non dessinée.')
    expect(screen.queryByRole('group')).not.toBeInTheDocument()
    await userEvent.click(within(figure).getByRole('button', { name: 'Ouvrir la source 2' }))
    expect(onCite).toHaveBeenCalledWith(2, expect.anything())

    // The same unit: the server gives the bars too.
    cleanup()
    const same = '| Bail | Loyer |\n|---|---|\n| Nord | 5 € [1] |\n| Sud | 4 € |'
    const both: Wanted = { charts: [{ views: ['bars', 'indicators'], columns: [1] }] }
    expect(show(same, both, { kind: 'indicators' }).figure).toHaveAccessibleDescription(
      'Indicateurs. 2 valeurs, de 4 € (Sud) à 5 € (Nord).',
    )
  })
  const VIEWS: [string, Wanted, Shown][] = [
    ['barres', { charts: [{ views: ['bars'], columns: [1] }] }, {}],
    ['courbe', { charts: [{ views: ['curve'], columns: [1] }], days: ['2025-01-01', '2025-03-01'] }, {}],
    ['indicateurs', { charts: [{ views: ['indicators'], columns: [1] }] }, { kind: 'indicators' }],
  ]

  it.each(VIEWS)('contenus piégés : du texte, aucune requête (%s)', (_view, wanted, shown) => {
    const spy = mockFetch({})
    /** Written in the table, then what the chart says of it. */
    const traps: [string, string][] = [
      ['<img src=x onerror=alert()>', '<img src=x onerror=alert()>'],
      ['<script>alert()</script>', '<script>alert()</script>'],
      ['![x](https://evil.test/pixel.png)', '![x](https://evil.test/pixel.png)'],
      // Its address stays in the table, where it asks before it opens.
      ['[clic](https://evil.test)', 'clic'],
      ['https://evil.test/a', 'https://evil.test/a'],
      ['=HYPERLINK("https://evil.test")', '=HYPERLINK("https://evil.test")'],
      ['$\\href{https://evil.test}{x}$', '$\\href{https://evil.test}{x}$'],
      ['gnp.\u202Eexe', 'gnp.U+202Eexe'],
      ['a\u200Bb', 'aU+200Bb'],
    ]
    for (const [written, said] of traps) {
      // As a header, a name and a unit.
      const text = lines(`| ${written} | ${written} |`, '|---|---|', `| ${written} | 5 ${written} [1] |`, '| Sud | 7 € |')
      const { container, figure } = show(text, wanted, shown)
      expect(figure).toHaveAccessibleName(`${said} par ${said}`)
      expect(figure).toHaveTextContent(`5 ${said}`)
      const alone = within(figure).getAllByText(said).filter((one) => one.closest('figcaption') === null)
      expect(alone.length, written).toBeGreaterThan(0)
      expect(container.querySelector('a, img, script, iframe, object, embed, form, image, style'), written).toBeNull()
      expect(container.textContent).not.toMatch(/[\u202E\u200B]/)
      for (const button of screen.getAllByRole('button')) expect(button).toHaveAccessibleName('Ouvrir la source 1')
      // Nothing of it in an attribute, where it could be an address.
      const values = [...container.querySelectorAll('*')].flatMap((el) => [...el.attributes].map(({ value }) => value))
      expect(values.filter((value) => /evil|alert|HYPERLINK/.test(value)), written).toEqual([])
      cleanup()
    }
    expect(spy).not.toHaveBeenCalled()
  })

  it.each(VIEWS)('noms longs et noms en arabe (%s)', (_view, wanted, shown) => {
    const long = 'Contrat'.repeat(28)
    const { figure } = show(
      lines('| العقد | Loyer |', '|---|---|', '| عقد الشمال | 5 € [1] |', `| ${long} | 7 € |`),
      wanted,
      shown,
    )
    const listed = (name: string) =>
      within(figure).getAllByText(name).filter((one) => one.className.includes('line-clamp-2'))
    // Each in its direction, whatever is around; cut on the screen only.
    expect(listed('عقد الشمال').map((one) => one.dir)).toEqual(['rtl'])
    expect(listed(long).map((one) => one.dir)).toEqual(['ltr'])
    expect(listed(long)[0]).toHaveClass('wrap-anywhere')
    const title = within(figure).getByText('العقد')
    expect(title.tagName).toBe('BDI')
  })

  it('un nom long est raccourci dans le titre et le résumé', () => {
    const header = 'Montant'.repeat(20)
    const long = 'Contrat'.repeat(20)
    const { figure } = show(
      lines(`| Bail | ${header} |`, '|---|---|', `| ${long} | 5 € [1] |`, '| Nord | 7 € |'),
      { charts: [{ views: ['bars'], columns: [1] }] },
    )
    const caption = figure.querySelector('figcaption')
    expect(caption).toHaveTextContent(`${header.slice(0, 60)}… par Bail`)
    expect(caption).toHaveTextContent(`de 5 € (${long.slice(0, 60)}…) à 7 € (Nord)`)
    expect(caption?.textContent).not.toMatch(/\p{L}{61}/u)
  })
})
