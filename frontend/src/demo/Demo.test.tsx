import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { mockFetch } from '../test/fetch'
import { Demo } from './Demo'
import { SAMPLES, longAnswer, manyFormulas } from './samples'

afterEach(() => {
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
    expect(container.querySelector('[src], [href], script, iframe, img')).toBeNull()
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
    expect(screen.getByRole('status')).toHaveTextContent('Texte en cours d’arrivée')
    act(() => vi.advanceTimersByTime(300))
    for (const { title, text } of SAMPLES) {
      const shown = shownIn(title) ?? ''
      expect(text.startsWith(shown), title).toBe(true)
      expect(shown.length, title).toBeGreaterThan(0)
    }
    expect(SAMPLES.some(({ title, text }) => shownIn(title) !== text)).toBe(true)
    act(() => vi.advanceTimersByTime(60_000))
    for (const { title, text } of SAMPLES) expect(shownIn(title), title).toBe(text)
    expect(screen.getByRole('status')).toHaveTextContent('Texte entier')

    expect(container.querySelector('[src], [href], script, iframe, img')).toBeNull()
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

    expect(container.querySelector('[src], [href], script, iframe, img')).toBeNull()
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
