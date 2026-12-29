import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockFetch } from '../test/fetch'
import { stubObjectUrls } from '../test/previews'
import { Demo } from './Demo'
import { SAMPLES, longAnswer, manyFormulas } from './samples'

let urls: ReturnType<typeof stubObjectUrls>
beforeEach(() => (urls = stubObjectUrls()))
afterEach(() => {
  urls.restore()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

/** Every form of the spec, by the way it is written. */
const FORMS: [string, RegExp][] = [
  ...[1, 2, 3, 4, 5, 6].map((n): [string, RegExp] => [`titre ${n}`, new RegExp(`^#{${n}} `, 'm')]),
  ['gras', /\*\*trois mois\*\*/],
  ['italique', /(?<!\*)\*sauf accord écrit\*/],
  ['barré', /~~deux mois~~/],
  ['code dans une phrase', /`prix\[1\] = 2`/],
  ['liste à puces', /^- /m],
  ['liste imbriquée', /^ {4}1\. /m],
  ['numéros écrits', /^3\. .*\n5\. /m],
  ['case à cocher', /^- \[x\] /m],
  ['citation', /^> /m],
  ['séparateur', /^---$/m],
  ['lien', /\]\(https:\/\//],
  ['adresse nue', / https:\/\//],
  ['retour à la ligne', /<br>/],
  ['tableau aligné', /\|:---\|:---:\|/],
  ['formule dans une phrase', /\$\\pi r\^2\$/],
  ['formule en bloc', /\$\$\\int/],
  ['matrice', /pmatrix/],
  ['suite d’équations', /aligned/],
  ['montants', /5 \$ et 10 \$/],
  ['arabe', /[\u0600-\u06ff]/],
  ['emoji', /\p{Extended_Pictographic}/u],
  ...['python', 'javascript', 'typescript', 'sql', 'html', 'css', 'java', 'bash', 'json', 'yaml', 'xml', 'go', 'rust', 'cpp']
    .map((name): [string, RegExp] => [`code ${name}`, new RegExp(`^\`\`\`${name}$`, 'm')]),
]

/** What could load something; the images of « Images et pages » are drawn by the page itself. */
const loadedIn = (container: HTMLElement) =>
  [...container.querySelectorAll('[src], [href], script, iframe, img')].filter(
    (one) => one.closest('[data-previews]') === null,
  )

/** The text that a sample shows, without its title. */
const shownIn = (title: string) =>
  within(screen.getByRole('region', { name: title })).getByTestId('answer').textContent

describe('Demo', () => {
  it('montre le nouvel affichage, sans requête', async () => {
    const spy = mockFetch({})
    const { container } = render(<Demo />)
    const zone = within(screen.getByRole('region', { name: 'Exemple complet' }))

    expect(zone.getByRole('columnheader', { name: 'Critère' })).toBeVisible()
    expect(zone.getByRole('button', { name: 'Exporter le tableau 1 en CSV' })).toBeVisible()
    expect(zone.getByRole('button', { name: 'Copier le code SQL' })).toBeVisible()
    expect(zone.getByText(/^مدة الإشعار/)).toHaveAttribute('dir', 'rtl')
    // Both come after the text: their code is loaded on demand.
    expect(await zone.findAllByRole('math')).toHaveLength(2)
    await waitFor(() =>
      expect(zone.getByRole('region', { name: 'Code SQL' }).querySelector('.text-code-keyword')).not.toBeNull(),
    )
    // An attack stays text.
    expect(zone.getByText(/<script>alert\(1\)<\/script>/)).toBeVisible()

    await userEvent.click(zone.getByRole('button', { name: 'le guide des contrats' }))
    expect(screen.getByRole('alertdialog')).toHaveTextContent('guide.example')
    expect(loadedIn(container)).toEqual([])
    expect(spy).not.toHaveBeenCalled()
  }, 30_000)

  it('toutes les formes, d’un coup ou petit à petit, sans requête', () => {
    const spy = mockFetch({})
    const written = SAMPLES.map((sample) => sample.text).join('\n\n')
    for (const [form, pattern] of FORMS) expect(written, form).toMatch(pattern)
    for (const kind of ['form', 'limit', 'invalid', 'attack']) {
      expect(SAMPLES.some((sample) => sample.kind === kind)).toBe(true)
    }

    vi.useFakeTimers()
    const { container } = render(<Demo />)

    // Formatted, all at once.
    expect(screen.getByRole('button', { name: 'Mise en forme' })).toHaveAttribute('aria-pressed', 'true')
    const table = screen.getByRole('region', { name: 'Tableau aligné, avec ses sources' })
    expect(within(table).getByRole('columnheader', { name: 'Critère' })).toBeVisible()

    // As the Discussion shows it before this spec: nothing is missing.
    fireEvent.click(screen.getByRole('button', { name: 'Texte brut' }))
    for (const { title, text } of SAMPLES) expect(shownIn(title), title).toBe(text)

    // Little by little: a beginning, never something else, then everything.
    fireEvent.click(screen.getByRole('button', { name: 'Petit à petit' }))
    expect(screen.getAllByRole('status')[0]).toHaveTextContent('Texte en cours d’arrivée')
    act(() => vi.advanceTimersByTime(300))
    for (const { title, text } of SAMPLES) {
      const shown = shownIn(title) ?? ''
      expect(text.startsWith(shown), title).toBe(true)
      expect(shown.length, title).toBeGreaterThan(0)
    }
    expect(SAMPLES.some(({ title, text }) => shownIn(title) !== text)).toBe(true)
    act(() => vi.advanceTimersByTime(60_000))
    for (const { title, text } of SAMPLES) expect(shownIn(title), title).toBe(text)
    expect(screen.getAllByRole('status')[0]).toHaveTextContent('Texte entier')

    expect(loadedIn(container)).toEqual([])
    expect(spy).not.toHaveBeenCalled()
  }, 30_000)

  it('une source ouverte est dite, sans rien charger', async () => {
    const spy = mockFetch({})
    render(<Demo />)

    const zone = screen.getByRole('region', { name: 'Tableau aligné, avec ses sources' })
    await userEvent.click(within(zone).getByRole('button', { name: 'Ouvrir la source 2' }))
    expect(within(zone).getByText('Source 2 ouverte')).toBeVisible()
    expect(spy).not.toHaveBeenCalled()
  })

  it('liste, chaque état d’une étape et tri', async () => {
    // Spec 026: the server is played by the page.
    const spy = mockFetch({})
    const { container } = render(<Demo />)
    const zone = within(screen.getByRole('region', { name: 'Sources, étapes et tri' }))
    for (const state of ['En cours', 'Terminée', 'Passée', 'En échec', 'Arrêtée']) {
      expect(zone.getAllByText(state)[0], state).toBeVisible()
    }
    expect(zone.getByText("Consultation de l'heure · 2 fois")).toBeVisible()
    await userEvent.click(zone.getByRole('button', { name: '4 étapes' }))

    // Two passages of one document, a base without a name, a name that is very long.
    await userEvent.click(zone.getByRole('button', { name: 'Sources (5)' }))
    const list = within(zone.getByRole('region', { name: 'Sources (5)' }))
    const documents = within(list.getByRole('list', { name: 'Sources par document' })).getAllByRole('list')
    expect(documents.map((lines) => within(lines).getAllByRole('button').length)).toEqual([2, 1, 1, 1])
    expect(list.getAllByText(/^Base : /)).toHaveLength(3)
    expect(list.getAllByText(/.{120}/)).toHaveLength(1)
    await userEvent.click(list.getByRole('button', { name: /^Source 1/ }))
    expect(await zone.findByText(/^Le locataire donne congé/)).toBeVisible()
    await userEvent.click(zone.getByRole('button', { name: 'Toutes les sources' }))
    await userEvent.click(zone.getByRole('button', { name: /^Source 5/ }))
    expect(await zone.findByText(/^Accès retiré/)).toBeVisible()
    await userEvent.keyboard('{Escape}')

    const table = within(zone.getByRole('table'))
    const amounts = () => table.getAllByRole('row').slice(1).map((row) => row.lastChild?.textContent)
    const written = amounts()
    expect(written).toHaveLength(50)
    await userEvent.click(table.getByRole('button', { name: 'Trier par Montant' }))
    // By value: as text, « 1 022,00 € » would come first.
    expect(amounts().slice(0, 2)).toEqual(['47,00 €', '84,50 €'])
    await userEvent.click(table.getByRole('button', { name: 'Trier par Montant' }))
    await userEvent.click(zone.getByRole('button', { name: /^Tout afficher/ }))
    // The dashes come last, in both directions.
    expect(amounts().slice(-3)).toEqual(['—', '—', '—'])
    await userEvent.click(table.getByRole('button', { name: 'Trier par Montant' }))
    expect(amounts().slice(0, 50)).toEqual(written)

    expect(loadedIn(container)).toEqual([])
    expect(spy).not.toHaveBeenCalled()
  }, 30_000)

  it('chaque genre, chaque refus, contenus piégés', async () => {
    // Spec 027: the blocks of the server are made by the page.
    const spy = mockFetch({})
    const { container } = render(<Demo />)
    const section = (title: string) => {
      const found = screen.getByRole('heading', { name: title }).closest('section')
      if (found === null) throw new Error(title)
      return found
    }
    const views = (title: string) =>
      within(section(title)).queryAllByRole('button', { name: /^Voir en / }).map((one) => one.textContent?.split(',')[0])
    const see = async (title: string, view = /^Voir en graphique/) => {
      await userEvent.click(within(section(title)).getByRole('button', { name: view }))
      return within(section(title)).findByRole('figure')
    }
    const signs = (figure: HTMLElement) =>
      within(within(figure).getByRole('list', { name: 'Séries' })).getAllByRole('listitem').length

    // Each kind.
    const four = await see('Barres à quatre séries')
    expect(four).toHaveAccessibleDescription(/^Barres\. 20 valeurs/)
    expect(signs(four)).toBe(4)
    const negative = await see('Valeurs négatives, absentes, et ligne de total')
    expect(negative).toHaveAccessibleDescription(/de −1 250,00 € \(Bail Sud\)/)
    expect(within(negative).getAllByText('non renseigné')).toHaveLength(2)
    expect(negative).toHaveTextContent('Ligne « Total » non dessinée.')
    await see('Deux unités : une colonne à choisir')
    const units = within(section('Deux unités : une colonne à choisir'))
    expect(within(units.getByRole('group', { name: 'Colonne à voir' })).getAllByRole('button')).toHaveLength(2)
    expect(await see('Trente lignes, le maximum')).toHaveAccessibleDescription(/^Barres\. 30 valeurs/)

    const years = await see('Courbe sur dix ans, avec une coupure')
    expect(years).toHaveAccessibleDescription(/^Courbe\./)
    expect(within(years).getByText('non renseigné')).toBeVisible()
    // Eleven years: ten parts for the first series, eight for the one that is cut.
    expect([1, 2].map((n) => years.querySelectorAll(`svg .text-series-${n} line`).length)).toEqual([10, 8])
    const close = await see('Courbe à quatre séries, sans le zéro')
    expect(close).toHaveTextContent("L'échelle ne part pas de zéro.")
    expect(signs(close)).toBe(4)

    expect(views('Indicateurs aux unités différentes')).toEqual(['Voir en indicateurs'])
    expect(await see('Indicateurs aux unités différentes', /indicateurs/)).toHaveAccessibleDescription(
      'Indicateurs. 4 valeurs.',
    )
    expect(views('Barres ou indicateurs')).toEqual(['Voir en graphique', 'Voir en indicateurs'])

    const long = await see('Noms très longs')
    expect(within(long).getAllByText(/.{180}/).length).toBeGreaterThan(1)
    const arabic = await see('Noms en arabe')
    expect(arabic.querySelectorAll('[dir="rtl"]').length).toBeGreaterThan(3)

    // Each refusal: its sentence, its table, and what is still drawn.
    const TOO_MANY = 'Trop de valeurs pour un graphique lisible.'
    const UNAVAILABLE = "Cet affichage n'est pas disponible."
    const refusals: [string, string, number][] = [
      ['Colonne refusée, une autre dessinée', 'Graphique non proposé pour « Écart » : un chiffre', 1],
      ['Deux colonnes refusées, rien à dessiner', 'Graphique non proposé pour « Écart » et « Part » : un chiffre', 0],
      ['Trop de lignes', TOO_MANY, 0],
      ['Trop de séries, une autre unité dessinée', TOO_MANY, 1],
      ['Trop de colonnes', TOO_MANY, 0],
      ['Nom trop long', TOO_MANY, 0],
      ['Genre ou version inconnus', UNAVAILABLE, 0],
      ['Tableau lu autrement par le serveur', UNAVAILABLE, 0],
    ]
    for (const [title, sentence, drawn] of refusals) {
      expect(section(title), title).toHaveTextContent(sentence)
      expect(within(section(title)).getByRole('table'), title).toBeInTheDocument()
      expect(views(title), title).toHaveLength(drawn)
    }

    // Hostile contents, in each view.
    const TRAPS = 'Contenus piégés, dans chaque vue'
    for (const view of [/graphique/, /indicateurs/]) {
      const figure = await see(TRAPS, view)
      expect(figure).toHaveTextContent('<img src=x onerror=alert()>')
      expect(figure).toHaveTextContent('U+202E')
    }
    expect(loadedIn(container)).toEqual([])

    // As it was written, nothing is drawn.
    await userEvent.click(screen.getByRole('button', { name: 'Texte brut' }))
    expect(screen.queryByRole('button', { name: /^Voir/ })).not.toBeInTheDocument()
    expect(spy).not.toHaveBeenCalled()
  }, 120_000)

  it('images et pages : chaque cas, sans requête au serveur', async () => {
    // Spec 028: the images are drawn by the page.
    const spy = mockFetch({})
    render(<Demo />)
    const section = screen.getByRole('region', { name: 'Images et pages' })
    const zone = within(section)
    const gallery = within(zone.getByRole('list', { name: 'Images citées' }))
    expect(await gallery.findAllByRole('img')).toHaveLength(4)
    expect(zone.getByText('2 autres images dans les sources')).toBeVisible()
    expect(zone.getAllByRole('button', { name: /^Agrandir : .*U\+202E/ })).toHaveLength(1)
    expect(section).toHaveTextContent('![plan](/api/previews/photo)')

    const see = async (n: number, shown: RegExp) => {
      await userEvent.click(zone.getByRole('button', { name: `Ouvrir la source ${n}` }))
      const source = within(await zone.findByRole('region', { name: `Source ${n}` }))
      expect(await source.findByText(shown)).toBeVisible()
      return source
    }
    for (const [n, name, passage] of [
      [1, 'Image « Façade nord.jpg »', /^Fissure/],
      [2, 'Page 7 de « Rapport de visite.pdf »', /trois millimètres/],
      [5, 'Image « Mètre ruban.png »', /^12 mètres/],
      [6, 'Image « Panorama.png »', /^Rue des Lilas/],
    ] as const) {
      const source = await see(n, passage)
      expect(await source.findByRole('img', { name })).toBeVisible()
    }
    await see(3, /^Aperçu indisponible/)
    expect((await see(4, /seconde visite/)).queryByRole('img')).toBeNull()

    await see(1, /^Fissure/)
    await userEvent.click(zone.getByRole('button', { name: 'Agrandir : Image « Façade nord.jpg »' }))
    expect(screen.getByRole('dialog', { name: 'Image « Façade nord.jpg »' })).toBeVisible()
    await userEvent.keyboard('{Escape}')
    for (const image of section.querySelectorAll('img')) {
      expect(image.getAttribute('src')).toMatch(/^blob:/)
    }
    expect(spy).not.toHaveBeenCalled()
  }, 30_000)

  it('la mesure donne une ligne par affichage et par passage', async () => {
    expect(longAnswer(20_000)).toHaveLength(20_000)
    expect(manyFormulas(500).match(/\$[^$]+\$/g)).toHaveLength(500)
    render(<Demo plan={{ passes: 2, chunk: 100, streamed: 300, whole: [200, 400], formulas: 20, settle: 0 }} />)

    await userEvent.click(screen.getByRole('button', { name: /^Mesurer/ }))
    const report = await screen.findByRole('region', { name: 'Mesures' }, { timeout: 10_000 })
    const rows = (report.textContent ?? '').split('\n').filter((line) => /^\| (Mise|Texte)/.test(line))
    expect(rows.map((row) => row.split(' | ').slice(0, 2).join(' '))).toEqual([
      '| Mise en forme 1',
      '| Texte brut 1',
      '| Mise en forme 2',
      '| Texte brut 2',
    ])
    expect(report.textContent).toContain('200 signes d’un coup')
    expect(report.textContent).toContain('20 formules d’un coup')
    expect(report.textContent).not.toContain('NaN')
  }, 30_000)
})
