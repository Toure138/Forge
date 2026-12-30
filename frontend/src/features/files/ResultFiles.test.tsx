import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { HistoryExchange } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { MESSAGE } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, jsonResponse, mockFetch } from '../../test/fetch'
import { AS_MEMBER, HOSTILE_NAME } from '../../test/fixtures'
import { FINAL } from '../../test/mission'
import { RUN, RUN_RESULT } from '../../test/workflowRun'
import { AnalysisResult } from '../chat/AnalysisResult'
import { PastExchanges } from '../chat/PastExchanges'
import { WorkflowResult } from '../workflows/WorkflowResult'
import { ResultFilesAllowed, mayDownloadFiles } from './allowed'

/** Spec 036, FR-1, FR-3, FR-4, FR-12, FR-14, FR-15, FR-17; AC-8, AC-10. */

const PATH = `/api/conversations/conv/messages/${MESSAGE}/file`
const CHECK = `GET ${PATH}`
const MAKE = `POST ${PATH}`
const RUN_CHECK = `GET /api/workflow-runs/${RUN}/file`
const RUN_MAKE = `POST /api/workflow-runs/${RUN}/file`
const CHECKED = json({ confidential: false, title: HOSTILE_NAME })
const file =
  (name: string): Handler =>
  () =>
    new Response(new Uint8Array([0x50, 0x4b]), {
      headers: {
        'Content-Disposition': `attachment; filename="file"; filename*=UTF-8''${encodeURIComponent(name)}`,
      },
    })

const { createObjectURL, revokeObjectURL } = URL
let saved: string[] = []
beforeEach(() => {
  saved = []
  Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} })
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    saved.push(this.download)
  })
})
afterEach(() => {
  Object.assign(URL, { createObjectURL, revokeObjectURL })
  vi.restoreAllMocks()
})

const allowed = (children: ReactNode) => (
  <ResultFilesAllowed value={true}>{children}</ResultFilesAllowed>
)
const result = (changes: Partial<typeof FINAL> = {}, slides = false) => (
  <AnalysisResult
    orgId="org-acme"
    conversationId="conv"
    documents={[]}
    final={{ ...FINAL, ...changes }}
    slides={slides}
  />
)
const button = (name: 'Word' | 'PowerPoint') =>
  screen.getByRole('button', { name: `Télécharger en ${name}` })
const dialog = () => within(screen.getByRole('dialog'))
const title = () => dialog().findByRole('textbox', { name: 'Titre' })
const confirm = () => userEvent.click(dialog().getByRole('button', { name: 'Télécharger' }))

describe('télécharger un résultat (spec 036)', () => {
  it('en Word : le titre proposé, changé au clavier, les sources, puis le fichier', async () => {
    const user = userEvent.setup()
    const spy = mockFetch({ [CHECK]: CHECKED, [MAKE]: file('Préavis 2026.docx') })
    render(allowed(result()))
    expect(screen.queryByRole('button', { name: 'Télécharger en PowerPoint' })).toBeNull()
    button('Word').focus()
    await user.keyboard('{Enter}')
    expect(dialog().getByRole('heading')).toHaveFocus()
    // A title is text, whatever it holds.
    expect(await title()).toHaveValue(HOSTILE_NAME)
    expect(dialog().queryByText(/Confidentiel/)).toBeNull()
    await user.clear(await title())
    await confirm()
    expect(dialog().getByRole('alert')).toHaveTextContent('Donnez un titre au fichier.')
    expect(callsTo(spy, MAKE)).toHaveLength(0)

    await user.type(await title(), 'Préavis 2026')
    await user.click(dialog().getByRole('checkbox', { name: 'Inclure les sources' }))
    await user.type(await title(), '{Enter}')
    await waitFor(() => expect(saved).toEqual(['Préavis 2026.docx']))
    expect(callsTo(spy, MAKE).map((call) => call.body)).toEqual([
      { format: 'word', title: 'Préavis 2026', with_sources: false },
    ])
    expect(callsTo(spy, MAKE)[0].headers.get('X-Organization-Id')).toBe('org-acme')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(button('Word')).toHaveFocus()
    expect(screen.getByText('Fichier téléchargé.')).toHaveAttribute('role', 'status')
  })

  it('en PowerPoint : confidentiel annoncé ; trop long, le titre reste et le texte aussi', async () => {
    const spy = mockFetch({
      [CHECK]: json({ confidential: true, title: 'Bilan' }),
      [MAKE]: () =>
        jsonResponse({ code: 'presentation_too_long', message: 'Raw server message.', slides: 31 }, 409),
    })
    render(allowed(result({}, true)))
    await userEvent.click(button('PowerPoint'))
    await userEvent.type(await title(), ' annuel')
    expect(dialog().getByText(/Chaque page portera la mention « Confidentiel »/)).toBeInTheDocument()
    // The sources of a presentation always stay (FR-6).
    expect(dialog().queryByRole('checkbox')).toBeNull()
    await confirm()
    expect(await dialog().findByRole('alert')).toHaveTextContent(/31 diapositives, pour 25 au plus/)
    expect(await title()).toHaveValue('Bilan annuel')
    expect(screen.getByText(/trois mois/)).toBeInTheDocument()
    expect(callsTo(spy, MAKE)[0].body).toMatchObject({ format: 'slides', title: 'Bilan annuel' })
    expect(saved).toEqual([])
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(button('PowerPoint')).toHaveFocus()
  })

  it('un accès perdu : dit avant le titre, sans nommer Google', async () => {
    mockFetch({ [CHECK]: apiError(409, 'result_access_lost') })
    render(allowed(result()))
    await userEvent.click(button('Word'))
    const alert = await dialog().findByRole('alert')
    expect(alert).toHaveTextContent(messageFor('result_access_lost', { purpose: 'file' }))
    expect(alert).not.toHaveTextContent('Google')
    expect(dialog().queryByRole('button', { name: 'Télécharger' })).toBeNull()
  })

  it('le résultat d’un workflow : son nom proposé, le résultat reçu rendu avec son sceau', async () => {
    const spy = mockFetch({
      [RUN_CHECK]: json({ confidential: false, title: null }),
      [RUN_MAKE]: file('Relevé.docx'),
    })
    render(
      allowed(
        <WorkflowResult
          organization={AS_MEMBER}
          workflowName="Relevé des préavis"
          runId={RUN}
          steps={[]}
          final={RUN_RESULT}
        />,
      ),
    )
    await userEvent.click(button('Word'))
    expect(((await title()) as HTMLInputElement).value).toMatch(/^Relevé des préavis – \d/)
    await confirm()
    await waitFor(() => expect(saved).toEqual(['Relevé.docx']))
    expect(callsTo(spy, RUN_MAKE)[0].body).toMatchObject({ with_sources: true, result: RUN_RESULT })
  })
})

describe('sans bouton (FR-1, FR-15 ; AC-8)', () => {
  const none = () => expect(screen.queryByRole('button', { name: /^Télécharger en/ })).toBeNull()

  it('un Guest, une organisation qui les a coupés, un résultat introuvable', () => {
    const { rerender } = render(result({}, true))
    none()
    rerender(allowed(result({ outcome: 'not_found' }, true)))
    none()
    const can = { ...AS_MEMBER, permissions: ['results:download' as const] }
    expect(mayDownloadFiles(can)).toBe(true)
    expect(mayDownloadFiles({ ...can, permissions: [] })).toBe(false)
    expect(mayDownloadFiles({ ...can, result_files_enabled: false })).toBe(false)
  })

  it('dans l’historique : un résultat, jamais une réponse de l’Assistant', () => {
    const past: HistoryExchange = {
      position: 1,
      question: 'Compare',
      answer: {
        status: 'shown', text: 'Trois mois.', outcome: 'answered', citations: [],
        message_id: MESSAGE, blocks: [], limits: [], page_sources: [], calculations: [], web: null, outside: null,
      },
      page_site: null,
    }
    const list = (givesResults: boolean) =>
      allowed(
        <PastExchanges
          orgId="org-acme" conversationId="conv" exchanges={[past]} hasOlder={false}
          olderLoading={false} olderError={false} onOlder={vi.fn()} canDownload givesResults={givesResults}
        />,
      )
    const { rerender } = render(list(false))
    none()
    rerender(list(true))
    expect(button('Word')).toBeInTheDocument()
  })
})
