import { readFileSync } from 'node:fs'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useMemo, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type CitationView, type CitedSource, type PassageAddress, setCsrfToken } from '../../lib/api'
import { CITATION_STATUS_MESSAGES } from '../../lib/errors'
import { MESSAGE, SOURCE, THREAD } from '../../test/analysis'
import { CHARTED, CHARTED_BLOCKS, expectChart } from '../../test/answer'
import { apiError, type Handler, callsTo, json, mockFetch } from '../../test/fetch'
import { HOSTILE_NAME } from '../../test/fixtures'
import { PHONE, setScreenWidth } from '../../test/screenWidth'
import { Answer } from '../answer/Answer'
import { Sources } from './Sources'
import { OpenedAnswerContext, useCitationViewer } from './useCitationViewer'
import { WIDE_FROM } from './useIsWide'

const route = (n: number, answer = MESSAGE) =>
  `GET /api/conversations/${THREAD}/messages/${answer}/citations/${n}`
const NOWHERE: PassageAddress = {
  location_kind: 'none',
  page_start: null,
  page_end: null,
  heading_path: [],
}
const page = (title: string, number: number): PassageAddress => ({
  location_kind: 'page',
  page_start: number,
  page_end: number,
  heading_path: [title],
})
const source = (n: number, more: Partial<CitedSource> = {}): CitedSource => ({
  ...SOURCE,
  n,
  chunk_id: `chunk-${n}`,
  address: page(`Article ${n}`, n),
  ...more,
})
const NORD = { document_id: 'doc-nord', document_name: 'Contrat.pdf' }
const HOMONYM = { document_id: 'doc-autre', document_name: 'Contrat.pdf' }
const DRIVE = {
  document_id: 'doc-drive',
  document_name: 'Avenant.docx',
  drive_path: ['Contrats partagés', 'Archives'],
  knowledge_base_name: null,
}
/** Three documents, two of them with the same name. */
const FIVE = [
  source(1, NORD),
  source(2, DRIVE),
  source(3, NORD),
  source(4, HOMONYM),
  source(5, { ...DRIVE, address: NOWHERE }),
]
const TEXT = 'Passage relu, source'
const available = (cited: CitedSource): Handler =>
  json({ status: 'available', citation: { ...cited, text: `${TEXT} ${cited.n}.` } })
const closedView = (status: Exclude<CitationView['status'], 'available'>) =>
  json({ status, citation: null })

/** An answer: the numbers of its text, then its sources. */
function AnswerWith({
  sources,
  id = MESSAGE,
  canDownload = true,
}: {
  sources: CitedSource[]
  id?: string
  canDownload?: boolean
}) {
  const viewer = useCitationViewer('org-acme', THREAD, id, sources)
  return (
    <div>
      {sources.map(({ n }) => (
        <button
          key={n}
          onClick={(e) => viewer.open(n, { returnTo: e.currentTarget, moveFocus: true })}
        >
          marque {n}
        </button>
      ))}
      <Sources orgId="org-acme" sources={sources} viewer={viewer} canDownload={canDownload} />
    </div>
  )
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const press = (name: string | RegExp) => userEvent.click(button(name))
const all = () => button(/^Sources \(/)
const list = () => screen.queryByRole('region', { name: /^Sources \(/ })
const line = (n: number) =>
  within(screen.getByRole('region', { name: /^Sources \(/ })).getByRole('button', {
    name: new RegExp(`^Source ${n}\\b`),
  })
const passage = (n: number) => screen.queryByRole('region', { name: `Source ${n}` })
const zones = () => document.querySelectorAll('[data-source]')
/** Each document of the list, then its lines. */
const documents = () =>
  [...within(screen.getByRole('list', { name: 'Sources par document' })).getAllByRole('list')].map(
    (lines) => [
      lines.parentElement?.firstElementChild?.textContent,
      ...within(lines)
        .getAllByRole('button')
        .map((one) => one.textContent),
    ],
  )

beforeEach(() => setCsrfToken('csrf-eve'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('le bouton et la liste', () => {
  it('bouton et nombre, liste fermée, aucun bouton sans source', async () => {
    const spy = mockFetch({})
    const { unmount } = render(<AnswerWith sources={FIVE} />)
    expect(all()).toHaveAccessibleName('Sources (5)')
    expect(all()).toHaveAttribute('aria-expanded', 'false')
    expect(list()).not.toBeInTheDocument()
    expect(zones()).toHaveLength(0)
    expect(document.body).not.toHaveTextContent('Contrat.pdf')

    await press(/^Sources/)
    expect(all()).toHaveAttribute('aria-expanded', 'true')
    // One document each time, at the place of its first source; nothing where nothing is known.
    expect(documents()).toEqual([
      ['Contrat.pdfBase : Contrats', 'Source 1 Article 1 › page 1', 'Source 3 Article 3 › page 3'],
      ['Avenant.docxContrats partagés › Archives', 'Source 2 Article 2 › page 2', 'Source 5'],
      ['Contrat.pdfBase : Contrats', 'Source 4 Article 4 › page 4'],
    ])
    for (const text of list()?.querySelectorAll('p, span') ?? []) {
      expect(text).not.toBeEmptyDOMElement()
    }
    // The list asks nothing, neither Forge nor Google (P6).
    expect(spy).not.toHaveBeenCalled()
    // The same button closes it.
    await press(/^Sources \(/)
    expect(list()).not.toBeInTheDocument()
    unmount()

    const { container } = render(<AnswerWith sources={[]} />)
    expect(container.textContent).toBe('')
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('aucun texte de passage dans la liste', async () => {
    // Were the server to send it again, or the screen to keep what was read.
    const cited = { ...source(1), text: 'Phrase témoin.' }
    mockFetch({ [route(1)]: available(source(1)) })
    render(<AnswerWith sources={[cited]} />)
    await press(/^Sources/)
    await userEvent.click(line(1))
    await screen.findByText(`${TEXT} 1.`)
    await press('Toutes les sources')
    expect(list()).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/Phrase témoin|Passage relu/)
  })

  it.each(['access_removed', 'document_deleted'] as const)(
    'refus ou suppression : le document disparaît de toutes ses lignes, puis revient [%s]',
    async (status) => {
      const spy = mockFetch({
        [route(1)]: [available(FIVE[0]), closedView(status), available(FIVE[0])],
      })
      render(<AnswerWith sources={FIVE} />)
      await press(/^Sources/)
      const before = documents()
      const reopen = async (text: string) => {
        await userEvent.click(line(1))
        expect(await screen.findByText(text)).toBeInTheDocument()
        await press('Toutes les sources')
      }
      await reopen(`${TEXT} 1.`)
      expect(documents()).toEqual(before)

      await userEvent.click(line(1))
      expect(await screen.findByText(CITATION_STATUS_MESSAGES[status])).toBeInTheDocument()
      expect(passage(1)).not.toHaveTextContent(/Passage relu|Contrat|Article/)
      await press('Toutes les sources')
      expect(documents()).toEqual([
        ['Document indisponible', 'Source 1', 'Source 3'],
        ...before.slice(1),
      ])

      await reopen(`${TEXT} 1.`)
      expect(documents()).toEqual(before)
      // Never a cache: each opening asked the server (FR-7).
      expect(callsTo(spy, route(1))).toHaveLength(3)
      expect(callsTo(spy, route(1))[0].headers.get('X-Organization-Id')).toBe('org-acme')
    },
  )

  it('accès retiré, depuis un graphique (spec 027, AC-5)', async () => {
    const spy = mockFetch({ [route(1)]: [available(FIVE[0]), closedView('access_removed')] })
    const cited = [FIVE[0]]
    function Charted() {
      const viewer = useCitationViewer('org-acme', THREAD, MESSAGE, cited)
      return (
        <>
          <Answer
            text={CHARTED}
            blocks={CHARTED_BLOCKS}
            citationNumbers={[1]}
            openNumber={viewer.opened?.n}
            onCite={(n, marker) => viewer.open(n, { returnTo: marker, moveFocus: true })}
          />
          <Sources orgId="org-acme" sources={cited} viewer={viewer} canDownload />
        </>
      )
    }
    render(<Charted />)
    await expectChart(document.body)
    // The chart asks nothing: only the opening does, each time (FR-27).
    expect(spy).not.toHaveBeenCalled()
    const marker = within(screen.getByRole('figure')).getByRole('button', { name: 'Ouvrir la source 1' })
    await userEvent.click(marker)
    expect(await screen.findByText(`${TEXT} 1.`)).toBeInTheDocument()
    await press('Fermer la source 1')
    expect(marker).toHaveFocus()

    await userEvent.click(marker)
    expect(await screen.findByText(CITATION_STATUS_MESSAGES.access_removed)).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(TEXT)
    expect(screen.getByRole('figure')).toBeInTheDocument()
  })

  it('noms piégés : texte brut, aucune requête', async () => {
    const spy = mockFetch({})
    const image = '![x](https://evil.test/pixel.png)'
    const link = '<a href="https://evil.test">clic</a>'
    const { container } = render(
      <AnswerWith
        sources={[
          source(1, {
            document_name: HOSTILE_NAME,
            knowledge_base_name: link,
            drive_path: ['Contrats', '<img src=x onerror=alert(1)>'],
            address: { ...NOWHERE, heading_path: [image] },
          }),
        ]}
      />,
    )
    await press(/^Sources/)
    expect(documents()).toEqual([
      [
        `${HOSTILE_NAME}Contrats › <img src=x onerror=alert(1)>Base : ${link}`,
        `Source 1 ${image}`,
      ],
    ])
    expect(container.querySelector('img, a, script, iframe, object, embed')).toBeNull()
    expect(spy).not.toHaveBeenCalled()
  })
})

describe('le volet et le téléphone', () => {
  const routes = () => ({ [route(3)]: available(FIVE[2]), [route(4)]: available(FIVE[3]) })

  it('grand écran : liste, passage, retour, Échap', async () => {
    mockFetch(routes())
    render(<AnswerWith sources={FIVE} />)
    all().focus()
    await userEvent.keyboard('{Enter}')
    expect(within(list() as HTMLElement).getByText('Sources (5)')).toHaveFocus()

    line(3).focus()
    await userEvent.keyboard('{Enter}')
    await screen.findByText(`${TEXT} 3.`)
    // The passage alone: the list behind it would stay within reach of the keyboard.
    expect(list()).not.toBeInTheDocument()
    expect(within(passage(3) as HTMLElement).getByText('Source 3')).toHaveFocus()
    expect(zones()).toHaveLength(1)

    await press('Toutes les sources')
    expect(line(3)).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(zones()).toHaveLength(0)
    expect(all()).toHaveFocus()

    // From « Sources » itself, and from a passage opened by its number.
    await userEvent.keyboard('{Enter}')
    all().focus()
    await userEvent.keyboard('{Escape}')
    expect(zones()).toHaveLength(0)
    expect(all()).toHaveFocus()
    await press('marque 3')
    await screen.findByText(`${TEXT} 3.`)
    // « Sources » gives the list, not nothing.
    await press(/^Sources \(/)
    expect(list()).toBeInTheDocument()
    // Escape from a button of the passage.
    await press('marque 3')
    await screen.findByText(`${TEXT} 3.`)
    button("Télécharger l'original").focus()
    await userEvent.keyboard('{Escape}')
    expect(zones()).toHaveLength(0)
    expect(button('marque 3')).toHaveFocus()
    await press('marque 3')
    await press('Fermer la source 3')
    expect(zones()).toHaveLength(0)
    expect(button('marque 3')).toHaveFocus()
  })

  it('téléphone : la liste, avec le passage sous sa ligne', async () => {
    setScreenWidth(PHONE)
    mockFetch(routes())
    render(<AnswerWith sources={FIVE} />)
    await press('marque 3')
    await screen.findByText(`${TEXT} 3.`)
    expect(line(3).parentElement).toContainElement(passage(3))
    expect(within(passage(3) as HTMLElement).getByText('Source 3')).toHaveFocus()
    expect(line(3)).toHaveAttribute('aria-expanded', 'true')
    expect(screen.queryByRole('button', { name: 'Toutes les sources' })).not.toBeInTheDocument()

    await userEvent.click(line(4))
    await screen.findByText(`${TEXT} 4.`)
    expect(passage(3)).not.toBeInTheDocument()
    // Its line reduces it, and the list stays.
    await userEvent.click(line(4))
    expect(passage(4)).not.toBeInTheDocument()
    expect(line(4)).toHaveFocus()
    await press('Fermer les sources')
    expect(list()).not.toBeInTheDocument()
    expect(button('marque 3')).toHaveFocus()
  })

  it('écran tourné, un passage ouvert : rien ne se perd', async () => {
    const spy = mockFetch(routes())
    setScreenWidth(PHONE)
    render(<AnswerWith sources={FIVE} />)
    await press('marque 3')
    await screen.findByText(`${TEXT} 3.`)
    act(() => setScreenWidth(820))
    expect(screen.getByText(`${TEXT} 3.`)).toBeInTheDocument()
    expect(list()).not.toBeInTheDocument()
    expect(within(passage(3) as HTMLElement).getByText('Source 3')).toHaveFocus()
    act(() => setScreenWidth(819))
    expect(line(3).parentElement).toContainElement(passage(3))
    expect(callsTo(spy, route(3))).toHaveLength(1)
  })

  it('une seule réponse ouverte', async () => {
    const other = 'autre-reponse'
    mockFetch({ ...routes(), [route(3, other)]: available(FIVE[2]) })
    function Conversation() {
      const [answerId, setAnswerId] = useState<string | null>(null)
      const value = useMemo(() => ({ answerId, setAnswerId }), [answerId])
      return (
        <OpenedAnswerContext value={value}>
          <AnswerWith sources={FIVE} />
          <AnswerWith sources={FIVE} id={other} />
        </OpenedAnswerContext>
      )
    }
    render(<Conversation />)
    const [first, last] = screen.getAllByRole('button', { name: /^Sources \(/ })
    await userEvent.click(first)
    expect(zones()).toHaveLength(1)
    await userEvent.click(screen.getAllByRole('button', { name: 'marque 3' })[1])
    await screen.findByText(`${TEXT} 3.`)
    expect(zones()).toHaveLength(1)
    expect(first).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(last)
    expect(last).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(first)
    expect([first, last].map((b) => b.getAttribute('aria-expanded'))).toEqual(['true', 'false'])
    expect(zones()).toHaveLength(1)
  })

  it('le seuil est celui de `index.css`', () => {
    const css = readFileSync('src/index.css', 'utf-8')
    expect(css).toContain(`--breakpoint-split: ${WIDE_FROM};`)
  })
})

it('un fichier joint : « Fichier joint », et son original dans sa conversation (spec 017)', async () => {
  const file = { attachment: true, knowledge_base_id: null, knowledge_base_name: null, drive_path: null }
  const cited = source(1, { ...file, document_id: 'file-1', document_name: 'Offre.pdf' })
  const original = `GET /api/conversations/${THREAD}/attachments/file-1/original`
  const spy = mockFetch({
    [`GET /api/conversations/${THREAD}/messages/${MESSAGE}/citations/1`]: available(cited),
    [original]: apiError(404, 'attachment_not_found'),
  })
  // Without `knowledge_bases:use` too: it is the person's own file.
  render(<AnswerWith sources={[cited]} canDownload={false} />)
  await press(/^Sources/)
  expect(documents()[0][0]).toMatch(/Offre\.pdf.*Fichier joint/)
  await userEvent.click(line(1))
  expect(await screen.findByText(`${TEXT} 1.`)).toBeInTheDocument()
  expect(passage(1)).toHaveTextContent('Fichier joint')
  await press("Télécharger l'original")
  expect(await screen.findByRole('alert')).toHaveTextContent('Ce fichier joint est introuvable.')
  expect(callsTo(spy, original)).toHaveLength(1)
})

it('un fichier public dit son producteur, sa date et son lien ; un fichier à moi, non (spec 051, AC-6)', async () => {
  const origin = {
    source: 'data.gouv.fr' as const,
    publisher: 'INSEE',
    dataset: 'Population des communes',
    address: 'https://www.data.gouv.fr/datasets/population',
    updated_at: '2026-10-05T00:00:00Z',
    license: 'Licence Ouverte',
    taken_at: '2026-12-31T09:00:00Z',
  }
  const mine = { attachment: true, knowledge_base_id: null, knowledge_base_name: null }
  const cited = [
    source(1, { ...mine, document_id: 'doc-public', document_name: 'communes.csv', origin }),
    source(2, { ...mine, document_id: 'doc-mine', document_name: 'ventes.csv', origin: null }),
  ]
  mockFetch({ [route(1)]: available(cited[0]) })
  render(<AnswerWith sources={cited} />)
  await press(/^Sources \(/)
  const [first, second] = within(screen.getByRole('list', { name: 'Sources par document' }))
    .getAllByText(/\.csv$/)
    .map((name) => name.closest('li')!)
  expect(first).toHaveTextContent('Donnée publique : INSEE')
  expect(first).toHaveTextContent('Mis à jour le 5 octobre 2026, pris le 31 décembre 2026')
  expect(within(first).getByRole('link')).toHaveAttribute('href', origin.address)
  expect(second).toHaveTextContent('Fichier joint')
  expect(second).not.toHaveTextContent('Donnée publique')
  expect(within(second).queryByRole('link')).not.toBeInTheDocument()
  await press('marque 1')
  expect(await screen.findByText(/Passage relu/)).toBeVisible()
  expect(screen.getAllByText('Donnée publique : INSEE')[0]).toBeVisible()
})
