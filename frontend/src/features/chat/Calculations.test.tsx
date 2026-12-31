import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { CalculationOrigin, CalculationRef, CalculationView, HistoryExchange } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { MESSAGE, SOURCE } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { HOSTILE_NAME } from '../../test/fixtures'
import { FINAL, MISSION, PENDING } from '../../test/mission'
import { ResultFilesAllowed } from '../files/allowed'
import { AnalysisResult } from './AnalysisResult'
import { DOUBTFUL } from './calculationWords'
import { PastExchanges } from './PastExchanges'

/** Spec 035, FR-10, FR-11, FR-13, FR-20; AC-7, AC-12. */

const VIEW = `GET /api/missions/${MISSION}/calculations/2`
const ROWS = `${VIEW}/rows/1`
const WORKBOOK = `GET /api/missions/${MISSION}/workbook`
const TEXT = 'La 3B doit 20,20 € [2], selon un fichier [1].'
const CALCULATIONS = [{ n: 2, title: 'Total par classe' }]

const COLUMNS = [
  { name: 'Classe', kind: 'text', unit: null },
  { name: 'Total', kind: 'number', unit: '€' },
]
const CALCULATED: CalculationView = {
  n: 2,
  title: 'Total par classe',
  documents: [{ document_id: 'd1', name: HOSTILE_NAME }],
  rows_read: 11,
  steps: [{ sentence: 'Regrouper par Classe', rows: 2, notes: [] }],
  aside: [
    { step: null, table: 'ventes.csv', line: 12, column: 'Montant', written: 'à voir', reason: "n'est pas un nombre." },
  ],
  aside_total: 3,
  left_out: 1,
  result: { columns: COLUMNS, rows: [['3A', '16,90 €'], ['3B', '20,20 €']], total: 250, lines: [] },
  rounding: null,
}
const BEHIND: CalculationOrigin = {
  tables: [
    { table: 'ventes.csv', rows: { columns: COLUMNS, rows: [['3B', '20,20 €']], total: 1, lines: [3] } },
  ],
}

const { createObjectURL, revokeObjectURL } = URL
afterEach(() => {
  Object.assign(URL, { createObjectURL, revokeObjectURL })
  vi.restoreAllMocks()
})

function show(routes: Record<string, Handler | Handler[]>) {
  const spy = mockFetch(routes)
  render(
    <ResultFilesAllowed value={true}>
    <AnalysisResult
      orgId="org-acme"
      conversationId="conv"
      documents={[]}
      missionId={MISSION}
      final={{ ...FINAL, text: TEXT, calculations: CALCULATIONS }}
    />
    </ResultFilesAllowed>,
  )
  return spy
}
const line = () => screen.getByRole('button', { name: /Calcul : Total par classe/ })
const opened = () => screen.queryByRole('group', { name: 'Calcul 2' })

describe('« Calcul » sous un résultat', () => {
  it('le numéro du texte ouvre le calcul, au clavier, et le reprend à la fermeture', async () => {
    const user = userEvent.setup()
    const spy = show({ [VIEW]: json(CALCULATED), [ROWS]: json(BEHIND) })
    expect(callsTo(spy, VIEW)).toHaveLength(0)
    const marker = screen.getByRole('button', { name: 'Ouvrir le calcul 2' })
    expect(screen.getByRole('button', { name: 'Ouvrir la source 1' })).toBeInTheDocument()
    marker.focus()
    await user.keyboard('{Enter}')

    expect(opened()).toHaveFocus()
    const view = within(opened()!)
    const table = within(await view.findByRole('region', { name: 'Résultat du calcul 2' }))
    expect(table.getByRole('columnheader', { name: 'Total (€)' })).toBeInTheDocument()
    expect(table.getByRole('cell', { name: '16,90 €' })).toBeInTheDocument()
    expect(view.getByText('2 lignes sur 250')).toBeInTheDocument()
    expect(view.getByText(/Regrouper par Classe/)).toHaveTextContent('→ 2 lignes')
    // A name is text, whatever it holds.
    expect(view.getByText(HOSTILE_NAME)).toBeInTheDocument()
    await user.click(view.getByText('3 lignes écartées'))
    expect(view.getByText(/ligne 12/)).toHaveTextContent(
      "ventes.csv, ligne 12, Montant : « à voir » n'est pas un nombre.",
    )
    expect(view.getByText('et 2 lignes de plus')).toBeInTheDocument()

    await user.keyboard('{Escape}')
    expect(opened()).toBeNull()
    expect(marker).toHaveFocus()
  })

  it('les lignes d’origine d’un total, avec leur place dans le fichier', async () => {
    const user = userEvent.setup()
    const spy = show({ [VIEW]: json(CALCULATED), [ROWS]: json(BEHIND) })
    await user.click(line())
    expect(line()).toHaveAttribute('aria-expanded', 'true')
    await user.click(await screen.findByRole('button', { name: "Lignes d'origine de 3B" }))
    const rows = within(await screen.findByRole('region', { name: 'Lignes de ventes.csv' }))
    expect(rows.getAllByRole('cell').map((cell) => cell.textContent)).toEqual(['3', '3B', '20,20 €'])
    expect(callsTo(spy, ROWS)).toHaveLength(1)
  })

  it('un document perdu ou changé : la raison, rien du calcul', async () => {
    const gone = apiError(409, 'calculation_unavailable')
    show({ [VIEW]: gone, [WORKBOOK]: gone })
    await userEvent.click(line())
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('calculation_unavailable'))
    expect(screen.queryByRole('table')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Télécharger en Excel' }))
    await waitFor(() => expect(screen.getAllByRole('alert')).toHaveLength(2))
  })

  it('un fichier Excel, enregistré sans être gardé ni ouvert', async () => {
    const bytes = new Uint8Array([0x50, 0x4b])
    show({ [WORKBOOK]: () => new Response(bytes) })
    const saved: string[] = []
    Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push(this.download)
    })
    const button = screen.getByRole('button', { name: 'Télécharger en Excel' })
    await userEvent.click(button)
    await waitFor(() => expect(saved).toEqual(['calculs.xlsx']))
    expect(button).toHaveFocus()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('sans calcul : ni liste, ni bouton', () => {
    render(
      <AnalysisResult orgId="o" conversationId="c" documents={[]} missionId={MISSION} final={FINAL} />,
    )
    expect(screen.queryByRole('button', { name: 'Télécharger en Excel' })).toBeNull()
    expect(screen.queryByRole('region', { name: 'Calculs' })).toBeNull()
  })
})

it("dans l'historique : le même calcul, de la même Mission", async () => {
  const spy = mockFetch({ [VIEW]: json(CALCULATED) })
  const past: HistoryExchange = {
    position: 0,
    question: 'Les totaux',
    page_site: null,
    mission: { ...PENDING, status: 'completed', offer: null, ending: 'complete' },
    answer: {
      status: 'shown', text: TEXT, outcome: 'answered', citations: [SOURCE], message_id: MESSAGE,
      blocks: [], limits: [], page_sources: [], calculations: CALCULATIONS, web: null, outside: null,
    },
  }
  render(
    <ResultFilesAllowed value={true}><PastExchanges orgId="org-acme" conversationId="conv" exchanges={[past]} hasOlder={false}
      olderLoading={false} olderError={false} onOlder={vi.fn()} canDownload /></ResultFilesAllowed>,
  )
  await userEvent.click(screen.getByRole('button', { name: 'Ouvrir le calcul 2' }))
  expect(await screen.findByRole('cell', { name: '20,20 €' })).toBeInTheDocument()
  expect(callsTo(spy, VIEW)).toHaveLength(1)
  expect(screen.getByRole('button', { name: 'Télécharger en Excel' })).toBeInTheDocument()
})

/** Spec 048: the answer to a plain question about an attached sheet. */
describe('le calcul d’une réponse', () => {
  const ANSWER = `GET /api/conversations/conv/messages/${MESSAGE}/calculations/2`
  const LEFT_OUT: CalculationOrigin = {
    tables: [
      { table: 'ventes.csv', rows: { columns: COLUMNS, rows: [['3C', '4 €']], total: 1, lines: [4] } },
    ],
  }
  const showPast = (calculations: CalculationRef[]) => {
    const past: HistoryExchange = {
      position: 0,
      question: 'Les totaux',
      page_site: null,
      mission: null,
      answer: {
        status: 'shown', text: TEXT, outcome: 'answered', citations: [SOURCE], message_id: MESSAGE,
        blocks: [], limits: [], page_sources: [], calculations, web: null, outside: null,
      },
    }
    const spy = mockFetch({
      [ANSWER]: json(CALCULATED), [`${ANSWER}/rows/1`]: json(BEHIND), [`${ANSWER}/left-out`]: json(LEFT_OUT),
    })
    render(
      <ResultFilesAllowed value={true}><PastExchanges orgId="org-acme" conversationId="conv" exchanges={[past]}
        hasOlder={false} olderLoading={false} olderError={false} onOlder={vi.fn()} canDownload /></ResultFilesAllowed>,
    )
    return spy
  }

  it('AC-1, AC-11 : les lignes comptées et celles qui ne le sont pas, au clavier', async () => {
    const user = userEvent.setup()
    const spy = showPast(CALCULATIONS)
    line().focus()
    await user.keyboard('{Enter}')
    ;(await screen.findByRole('button', { name: "Lignes d'origine de 3B" })).focus()
    await user.keyboard('{Enter}')
    const counted = await screen.findByRole('region', { name: 'Lignes de ventes.csv' })
    expect(within(counted).getByRole('cell', { name: '3' })).toBeInTheDocument()
    expect(callsTo(spy, `${ANSWER}/left-out`)).toHaveLength(0)
    screen.getByRole('button', { name: '1 ligne non comptée' }).focus()
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('cell', { name: '4 €' })).toBeInTheDocument()
    expect(screen.queryByText(DOUBTFUL)).toBeNull()
    // The Excel file is that of a Mission.
    expect(screen.queryByRole('button', { name: 'Télécharger en Excel' })).toBeNull()
  })

  it('AC-4 : un nombre du texte qui ne vient pas du calcul est signalé', () => {
    showPast([{ ...CALCULATIONS[0]!, doubtful: true }])
    expect(screen.getByText(DOUBTFUL)).toBeInTheDocument()
  })
})
