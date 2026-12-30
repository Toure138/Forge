import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { EXTENSION_ID } from '../../lib/copilotExtension'
import { apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { MyBrowsers } from './MyBrowsers'

const LIST = 'GET /api/copilot/links'
const CREATE = 'POST /api/copilot/links'
const CHALLENGE = 'c'.repeat(43)
const link = (id: string, name: string, may_act = false) => ({
  id,
  name,
  created_at: '2026-12-01T10:00:00Z',
  last_used_at: '2026-12-28T10:00:00Z',
  may_act,
})
const WORK = link('link-1', 'Chrome du travail')
const HOME = link('link-2', 'Edge')

/** The extension of this browser: what it is told, and whether it links. */
function extension(isLinked = true) {
  const told: unknown[] = []
  vi.stubGlobal('chrome', {
    runtime: {
      sendMessage: (id: string, message: { type: string }, reply: (answer: unknown) => void) => {
        if (id !== EXTENSION_ID) throw new Error('Unknown extension.')
        told.push(message)
        reply(
          message.type === 'forge.copilot.challenge'
            ? { challenge: CHALLENGE }
            : { linked: isLinked },
        )
      },
    },
  })
  return told
}

beforeEach(() => vi.stubGlobal('chrome', undefined))
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('relier (AC-11)', () => {
  it('au clavier : rien n’est créé avant ma confirmation, puis le code va à l’extension', async () => {
    const user = userEvent.setup()
    const told = extension()
    const spy = mockFetch({
      [LIST]: [json([]), json([HOME])],
      [CREATE]: json({ id: 'link-2', code: 'the-code', expires_at: '2026-12-29T10:02:00Z' }, 201),
    })
    render(<MyBrowsers />)
    expect(await screen.findByText('Aucun navigateur relié')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Relier ce navigateur' }))
    const name = await screen.findByLabelText('Nom de ce navigateur')
    expect(name).toHaveFocus()
    expect(screen.getByText(/en votre nom/)).toBeVisible()
    expect(callsTo(spy, CREATE)).toEqual([])
    expect(told).toEqual([{ type: 'forge.copilot.challenge' }])

    await user.keyboard('Edge{Enter}')
    expect(await screen.findByText('Navigateur relié.')).toBeVisible()
    expect(callsTo(spy, CREATE)[0].body).toEqual({ name: 'Edge', challenge: CHALLENGE, may_act: false })
    expect(told[1]).toEqual({ type: 'forge.copilot.code', code: 'the-code' })
    expect(await screen.findByText('Edge')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Mes navigateurs' })).toHaveFocus()
  })

  it('agir se choisit en reliant, et se voit ensuite (spec 043, FR-19)', async () => {
    const user = userEvent.setup()
    extension()
    const spy = mockFetch({
      [LIST]: [json([]), json([link('link-3', 'Chrome', true)])],
      [CREATE]: json({ id: 'link-3', code: 'the-code', expires_at: '2026-12-29T10:02:00Z' }, 201),
    })
    render(<MyBrowsers />)
    await user.click(await screen.findByRole('button', { name: 'Relier ce navigateur' }))
    await user.click(await screen.findByLabelText('Il pourra aussi agir sur les pages'))
    await user.click(screen.getByRole('button', { name: 'Relier' }))
    expect(await screen.findByText(/peut agir sur les pages/)).toBeVisible()
    expect(callsTo(spy, CREATE)[0].body).toMatchObject({ may_act: true })
  })

  it('annuler ne crée rien', async () => {
    const user = userEvent.setup()
    extension()
    const spy = mockFetch({ [LIST]: json([]) })
    render(<MyBrowsers />)
    await user.click(await screen.findByRole('button', { name: 'Relier ce navigateur' }))
    await user.click(await screen.findByRole('button', { name: 'Annuler' }))
    expect(callsTo(spy, CREATE)).toEqual([])
    expect(screen.getByRole('button', { name: 'Relier ce navigateur' })).toBeVisible()
  })

  it('extension absente, limite atteinte, échange refusé : chacun son message', async () => {
    const user = userEvent.setup()
    mockFetch({
      [LIST]: json([]),
      [CREATE]: [
        apiError(409, 'copilot_links_limit'),
        json({ id: 'x', code: 'c', expires_at: '2026-12-29T10:02:00Z' }, 201),
      ],
    })
    render(<MyBrowsers />)
    const begin = async () =>
      user.click(await screen.findByRole('button', { name: 'Relier ce navigateur' }))
    await begin()
    expect(await screen.findByRole('alert')).toHaveTextContent("n'est pas installée")
    extension(false)
    for (const said of [/déjà relié cinq navigateurs/, /n'a pas pu être relié/]) {
      await begin()
      await user.click(await screen.findByRole('button', { name: 'Relier' }))
      await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(said))
    }
  })
})

it('coupe un seul navigateur, après confirmation (AC-12)', async () => {
  const user = userEvent.setup()
  const spy = mockFetch({
    [LIST]: [json([WORK, HOME]), json([HOME])],
    'DELETE /api/copilot/links/link-1': noContent(),
  })
  render(<MyBrowsers />)
  expect(await screen.findAllByText('Utilisé le 28 décembre 2026')).toHaveLength(2)
  await user.click(screen.getByRole('button', { name: 'Couper Chrome du travail' }))
  const question = screen.getByRole('alertdialog', { name: 'Couper « Chrome du travail » ?' })
  expect(callsTo(spy, 'DELETE /api/copilot/links/link-1')).toEqual([])
  await user.click(within(question).getByRole('button', { name: 'Couper' }))
  expect(await screen.findByText("« Chrome du travail » n'est plus relié.")).toBeVisible()
  await waitFor(() => expect(screen.queryByText('Chrome du travail')).toBeNull())
  expect(screen.getByText('Edge')).toBeVisible()
})
