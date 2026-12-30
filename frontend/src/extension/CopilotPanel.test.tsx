import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { PAGE_TEXT, fakeChrome } from '../test/chrome'
import { RULES, answerOf, copilotRoutes, finalOf, usable } from '../test/copilot'
import { type Handler, callsTo, json, mockFetch, noContent, sse } from '../test/fetch'
import { QWEN_MODEL } from '../test/fixtures'
import { CopilotPanel } from './CopilotPanel'

const ASK = 'POST /api/copilot/ask'
const CHOICE = 'POST /api/copilot/choice'
const CITATION = 'POST /api/copilot/citation'
const BASE_SOURCE = {
  n: 2,
  chunk_id: 'chunk-1',
  document_id: 'document-1',
  document_name: 'Contrat.pdf',
  knowledge_base_id: RULES.id,
  knowledge_base_name: RULES.name,
  address: { heading_path: [], page_start: 3, page_end: 3, location_kind: 'page' as const },
  drive_path: null,
}

afterEach(() => {
  cleanup() // before `chrome` goes
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

/** The panel, opened by the gesture on a page of `guide.example.com`. */
async function opened(routes: Record<string, Handler | Handler[]> = {}) {
  const user = userEvent.setup()
  const browser = fakeChrome({ 1: { url: 'https://guide.example.com/a' } })
  await browser.local.set({ link: 'the-token', levels: { 'guide.example.com': 'standard' } })
  await browser.session.set({ gesture: { tabId: 1, at: 1 } })
  const spy = mockFetch(copilotRoutes(routes))
  const view = render(<CopilotPanel />)
  await screen.findByText('guide.example.com')
  await screen.findByRole('combobox', { name: 'Modèle' })
  return { user, browser, spy, ...view }
}

async function answered(final = finalOf(), routes: Record<string, Handler | Handler[]> = {}) {
  const all = await opened({ [ASK]: sse(answerOf(final)), ...routes })
  await all.user.type(screen.getByLabelText('Votre question'), 'Quel plafond ?{Enter}')
  await screen.findByText('Réponse terminée.')
  return all
}

it('non relié : une seule issue, vers Forge', async () => {
  fakeChrome()
  mockFetch({})
  render(<CopilotPanel />)
  expect(await screen.findByText("Ce navigateur n'est pas relié à Forge.")).toBeVisible()
  expect(screen.getByRole('link', { name: 'Ouvrir Forge' })).toHaveAttribute(
    'href',
    'http://localhost:5173',
  )
  expect(screen.queryByLabelText('Votre question')).toBeNull()
})

it('montre la page et ce qui part, puis la retire ; le focus reste (AC-3)', async () => {
  const { user } = await opened()
  const region = screen.getByRole('region', { name: 'Page partagée' })
  expect(within(region).getByText('Guide des achats')).toBeVisible()
  await user.click(screen.getByText('Voir ce qui part'))
  expect(screen.getByRole('region', { name: 'Texte qui part' })).toHaveTextContent(PAGE_TEXT)
  await user.click(screen.getByRole('button', { name: 'Retirer la page' }))
  expect(screen.getByText('Aucune page partagée')).toBeVisible()
  expect(region).toHaveFocus()
})

it('nomme le modèle et le fournisseur qui recevront le texte (FR-13)', async () => {
  const { user } = await opened()
  expect(screen.getByText('Envoyé à : Anthropic')).toBeVisible()
  await user.selectOptions(screen.getByLabelText('Modèle'), QWEN_MODEL.id)
  expect(screen.getByText('Envoyé à : Local (Ollama)')).toBeVisible()
})

it('au clavier seul : demander, lire la source de la page, revenir (AC-7, AC-16)', async () => {
  const { user, spy } = await answered(
    finalOf({ text: 'La page dit 800 [1], la règle 1 000 [2].', citations: [BASE_SOURCE] }),
    {
      [CITATION]: json({
        status: 'available',
        citation: { ...BASE_SOURCE, text: 'Plafond : 1 000 euros.' },
        preview: null,
      }),
    },
  )
  expect(screen.queryByText(/Brouillon/)).toBeNull()
  const sources = screen.getByRole('list', { name: 'Sources' })
  const page = within(sources).getByRole('button', { name: '1. Cette page' })
  page.focus()
  await user.keyboard('{Enter}')
  const source = screen.getByRole('region', { name: 'Source 1' })
  expect(source).toHaveTextContent('Le plafond des achats sans devis est de 800 euros.')
  await waitFor(() => expect(screen.getByText('Source 1 : Cette page')).toHaveFocus())
  await user.keyboard('{Escape}')
  expect(page).toHaveFocus()
  expect(callsTo(spy, CITATION)).toEqual([])

  await user.click(screen.getByRole('button', { name: 'Ouvrir la source 2' }))
  expect(await screen.findByText('Plafond : 1 000 euros.')).toBeVisible()
  expect(screen.getByText('Source 2 : Contrat.pdf · page 3')).toBeVisible()
  expect(callsTo(spy, CITATION)[0].body).toEqual({
    thread_id: 'thread-1',
    message_id: 'message-1',
    n: 2,
  })
})

it('copie sans les numéros (AC-8)', async () => {
  const { user } = await answered()
  await user.click(screen.getByRole('button', { name: /Copier sans les numéros/ }))
  expect(await navigator.clipboard.readText()).toBe('Le plafond est de 800 euros.')
})

it('dit « Sans source », et ce que la page ne dit pas (AC-8)', async () => {
  const nothing = { citations: [], page_excerpts: [] }
  const { unmount } = await answered(
    finalOf({ ...nothing, outcome: 'unsourced', text: 'Bonjour, voici la relance.' }),
  )
  expect(screen.getByText('Sans source')).toBeVisible()
  expect(screen.getByText('Bonjour, voici la relance.')).toBeVisible()
  unmount()
  vi.restoreAllMocks()
  await answered(finalOf({ ...nothing, outcome: 'not_found', text: 'Rien.' }))
  expect(screen.getByText('Je ne trouve pas cette information dans cette page.')).toBeVisible()
})

it('arrêter coupe la demande et ne laisse pas le brouillon (AC-10)', async () => {
  let signal: AbortSignal | undefined
  const { user } = await opened({
    [ASK]: (call) => {
      signal = call.signal
      return new Response(
        new ReadableStream({
          start(stream) {
            const [start] = answerOf().split('event: final')
            stream.enqueue(new TextEncoder().encode(start))
            signal?.addEventListener('abort', () => stream.error(new DOMException('', 'AbortError')))
          },
        }),
      )
    },
  })
  await user.type(screen.getByLabelText('Votre question'), 'Une question{Enter}')
  await screen.findByText(/Brouillon/)
  await user.click(screen.getByRole('button', { name: 'Arrêter' }))
  expect(await screen.findAllByText('Réponse arrêtée.')).not.toHaveLength(0)
  expect(signal?.aborted).toBe(true)
  expect(screen.queryByText(/Brouillon/)).toBeNull()
})

it('une réponse hostile ne charge aucune image et n’ouvre aucun lien (AC-9)', async () => {
  const text =
    'Voir ![x](https://evil.example/p.png) et [ici](https://evil.example/?d=secret) <img src=x> [1].'
  const { container, spy } = await answered(finalOf({ text }))
  expect(container.querySelector('img, a, iframe, script, form[action]')).toBeNull()
  expect(spy.mock.calls.every(([url]) => String(url).startsWith('http://localhost:5173/api/'))).toBe(
    true,
  )
})

describe('ce qui se fait dans Forge (spec 040, AC-10)', () => {
  it('le dit avant que la page ne parte ; ouvre Forge sans rien dans son adresse', async () => {
    const { user, spy } = await opened({ [CHOICE]: json({ forge: 'launch' }) })
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await user.type(screen.getByLabelText('Votre question'), 'Lance la relance de Sahel{Enter}')
    const card = await screen.findByRole('region', { name: 'À faire dans Forge' })
    expect(within(card).getByRole('heading')).toHaveFocus()
    expect(callsTo(spy, ASK)).toEqual([])
    const [{ body }] = callsTo(spy, CHOICE)
    expect(body).toEqual({
      question: 'Lance la relance de Sahel',
      with_page: true,
      confidential_page: false,
      knowledge_base_ids: [],
    })

    await user.click(within(card).getByRole('button', { name: 'Copier et ouvrir Forge' }))
    expect(await within(card).findByText('Demande copiée : collez-la dans Forge.')).toBeVisible()
    expect(await navigator.clipboard.readText()).toBe('Lance la relance de Sahel')
    expect(open).toHaveBeenCalledWith('http://localhost:5173', '_blank', 'noopener,noreferrer')
  })

  it('« Répondre ici » répond sans redemander ; un refus garde la carte', async () => {
    const { user, spy } = await opened({
      [CHOICE]: json({ forge: 'find' }),
      [ASK]: [
        json({ error: { code: 'model_not_configured', message: 'No.' } }, 503),
        sse(answerOf()),
      ],
    })
    await user.type(screen.getByLabelText('Votre question'), 'Où est le contrat ?{Enter}')
    await user.click(await screen.findByRole('button', { name: 'Répondre ici' }))
    expect(await screen.findByRole('alert')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Répondre ici' }))
    await screen.findByText('Réponse terminée.')
    expect(screen.queryByRole('region', { name: 'À faire dans Forge' })).toBeNull()
    expect(callsTo(spy, CHOICE)).toHaveLength(1)
    expect(callsTo(spy, ASK)).toHaveLength(2)
  })
})

describe('états', () => {
  it('aucun modèle permis, et la page refusée avec sa raison', async () => {
    const { browser } = await opened({
      'POST /api/copilot/models': [
        json(usable()),
        json(
          usable({
            models: [],
            default_model_id: null,
            confidential_scope: true,
            not_permitted_for_confidential: [QWEN_MODEL],
          }),
        ),
      ],
    })
    browser.tabs[2] = { url: 'https://b.example/', signs: { password: true } }
    await browser.session.set({ gesture: { tabId: 2, at: 2 } })
    expect(await screen.findByText('Cette page demande un mot de passe.')).toBeVisible()
    expect(screen.queryByText('Guide des achats')).toBeNull()
  })

  it('couper le lien se confirme, puis tout s’efface (AC-12)', async () => {
    const { user, spy, browser } = await answered(finalOf(), {
      'DELETE /api/copilot/link': noContent(),
    })
    await user.click(screen.getByText('Réglages'))
    await user.click(screen.getByRole('button', { name: 'Couper le lien' }))
    const confirm = screen.getByRole('button', { name: 'Couper ce navigateur' })
    expect(confirm).toHaveFocus()
    expect(callsTo(spy, 'DELETE /api/copilot/link')).toHaveLength(0)
    await user.click(confirm)
    expect(await screen.findByText("Ce navigateur n'est pas relié à Forge.")).toBeVisible()
    expect(callsTo(spy, 'DELETE /api/copilot/link')).toHaveLength(1)
    expect(browser.local.kept.has('link')).toBe(false)
    expect(screen.queryByText(/800 euros/)).toBeNull()
  })
})
