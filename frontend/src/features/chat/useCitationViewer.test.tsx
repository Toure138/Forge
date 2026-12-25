import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type CitedSource, setCsrfToken } from '../../lib/api'
import { CITATION, MESSAGE, SOURCE, THREAD } from '../../test/analysis'
import { type Handler, apiError, json, jsonResponse, mockFetch } from '../../test/fetch'
import { useCitationViewer } from './useCitationViewer'

const route = (n: number) => `GET /api/conversations/${THREAD}/messages/${MESSAGE}/citations/${n}`
/** 1 and 2 come from the same document, 3 from another one. */
const SOURCES: CitedSource[] = [
  { ...SOURCE, n: 1 },
  { ...SOURCE, n: 2 },
  { ...SOURCE, n: 3, document_id: 'doc-sud' },
]
const available = json({ status: 'available', citation: CITATION })
const removed = { status: 'access_removed', citation: null }

/** An answer given by the test, when it wants. */
function later() {
  let answer: (response: Response) => void = () => {}
  const response = new Promise<Response>((resolve) => (answer = resolve))
  return { handler: (() => response) as Handler, answer: (r: Response) => act(async () => answer(r)) }
}

/** The least that uses it: a number of the text, the button, then the list or a passage. */
function Harness() {
  const viewer = useCitationViewer('org-acme', THREAD, MESSAGE, SOURCES)
  const { opened } = viewer
  return (
    <>
      <button onClick={(e) => viewer.open(3, { returnTo: e.currentTarget, moveFocus: true })}>
        marque
      </button>
      <button onClick={(e) => viewer.openList(e.currentTarget)}>Sources</button>
      {viewer.isOpen && opened === null && (
        <>
          <p ref={viewer.listTitleRef} tabIndex={-1}>
            Liste
          </p>
          {SOURCES.map(({ n }) => (
            <button
              key={n}
              ref={n === viewer.lastShown ? viewer.lineRef : undefined}
              onClick={() => viewer.choose(n)}
            >
              ligne {n}
            </button>
          ))}
        </>
      )}
      {opened !== null && (
        <>
          <p ref={viewer.titleRef} tabIndex={-1}>
            Source {opened.n} {opened.status}
          </p>
          <button onClick={viewer.backToList}>Toutes les sources</button>
        </>
      )}
      <button onClick={viewer.close}>Fermer</button>
      <output>{[...viewer.refused].join(' ')}</output>
    </>
  )
}

const press = (name: string) => userEvent.click(screen.getByRole('button', { name }))
const refused = () => screen.getByRole('status').textContent
const focused = () => document.activeElement?.textContent

beforeEach(() => setCsrfToken('csrf-eve'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('useCitationViewer (spec 026)', () => {
  it('liste, passage, retour, fermeture : le focus revient', async () => {
    const spy = mockFetch({ [route(2)]: available, [route(3)]: available })
    render(<Harness />)
    await press('Sources')
    expect(focused()).toBe('Liste')
    // The list asks nothing.
    expect(spy).not.toHaveBeenCalled()

    await press('ligne 2')
    await waitFor(() => expect(focused()).toBe('Source 2 ready'))
    await press('Toutes les sources')
    expect(focused()).toBe('ligne 2')
    await press('ligne 2')
    await waitFor(() => expect(focused()).toBe('Source 2 ready'))
    expect(spy).toHaveBeenCalledTimes(2)
    // Not the line, which is gone: what opened it all.
    await press('Fermer')
    expect(focused()).toBe('Sources')
    expect(screen.queryByText('Liste')).not.toBeInTheDocument()

    await press('marque')
    await waitFor(() => expect(focused()).toBe('Source 3 ready'))
    await press('Toutes les sources')
    expect(focused()).toBe('ligne 3')
    await press('Fermer')
    expect(focused()).toBe('marque')
  })

  it('un refus tardif compte, une panne ne retire rien ; une réussite rend les informations', async () => {
    const [lateRefusal, lateSuccess, failure] = [later(), later(), later()]
    mockFetch({
      [route(1)]: [lateRefusal.handler, available],
      [route(2)]: [lateSuccess.handler, apiError(500, 'internal_error'), failure.handler],
      [route(3)]: [available, apiError(403, 'not_a_knowledge_base_member'), apiError(404, 'not_found')],
    })
    render(<Harness />)
    await press('Sources')
    await press('ligne 1')
    await press('Toutes les sources')
    await press('ligne 3')
    await screen.findByText('Source 3 ready')
    expect(refused()).toBe('')
    // The passage of 3 is shown by then.
    await lateRefusal.answer(jsonResponse(removed))
    expect(refused()).toBe('doc-nord')
    expect(screen.getByText('Source 3 ready')).toBeInTheDocument()

    // A success gives them back only when it is the last one asked for.
    await press('Toutes les sources')
    await press('ligne 2')
    await press('Toutes les sources')
    await lateSuccess.answer(jsonResponse({ status: 'available', citation: CITATION }))
    expect(refused()).toBe('doc-nord')
    await press('ligne 1')
    await screen.findByText('Source 1 ready')
    expect(refused()).toBe('')

    // Neither a failure nor a lost connection is a refusal.
    await press('Toutes les sources')
    await press('ligne 2')
    await screen.findByText('Source 2 error')
    await press('Toutes les sources')
    await press('ligne 2')
    await act(async () => failure.answer(new Response('', { status: 502 })))
    await screen.findByText('Source 2 error')
    expect(refused()).toBe('')

    // Not a member of the base (004, FR-13), or a document that is no longer there.
    for (const _ of ['403', '404']) {
      await press('Toutes les sources')
      await press('ligne 3')
      await screen.findByText('Source 3 error')
      expect(refused()).toBe('doc-sud')
    }
  })
})
