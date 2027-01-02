import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { openAdd } from '../../test/composer'
import { type AnswerBlock, setCsrfToken } from '../../lib/api'
import { CITATION, MESSAGE, PLAN, THREAD, controlledStream, ev } from '../../test/analysis'
import { CHARTED, CHARTED_BLOCKS, expectChart } from '../../test/answer'
import { type Handler, callsTo, mockFetch, sse } from '../../test/fetch'
import { refusedByLimit } from '../../test/fixtures'
import { Answer } from '../answer/Answer'
import { ConversationLayout } from './ConversationLayout'
import { useChat } from './useChat'

// The real one, which tells how many times it is worked out.
vi.mock('../answer/Answer', async (original) => {
  const { Answer: real } = await original<typeof import('../answer/Answer')>()
  return { Answer: vi.fn(real) }
})

type Agent = 'assistant' | 'rag'

const metadata = ev('metadata', { thread_id: THREAD, model: PLAN.model })
const token = (text: string) => ev('token', { text })
const finalOf = (text: string, blocks: AnswerBlock[]) =>
  ev('final', {
    text,
    outcome: 'answered',
    citations: [CITATION],
    message_id: MESSAGE,
    searched_question: null,
    truncated: false,
    blocks,
  })
const FINAL = finalOf('Trois mois [1].', [])
const DONE = ev('done')

function Discussion({ agent }: { agent: Agent }) {
  const chat = useChat('org-acme', { kind: 'builtin', name: agent })
  return (
    <ConversationLayout
      orgId="org-acme"
      chat={chat}
      title="Une question ?"
      canSend
      canDownload={false}
      offersTable={agent === 'rag'}
      onSend={chat.send}
      onNew={chat.reset}
    />
  )
}

function open(agent: Agent, handlers: Handler | Handler[]) {
  const route = `POST /api/agents/${agent}/stream`
  const spy = mockFetch({ [route]: handlers })
  render(<Discussion agent={agent} />)
  return () => callsTo(spy, route).map((call) => call.body)
}

const field = () => screen.getByRole('textbox', { name: 'Message' })
const button = (name: string) => screen.queryByRole('button', { name })
/** What a screen reader hears of the answer. */
const announced = () => document.querySelector('[role="status"].sr-only')?.textContent

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('« Arrêter » (FR-28, FR-30, AC-16)', () => {
  it('Arrêter remplace Envoyer, le champ reste utilisable et garde le focus', async () => {
    const [first, second] = [controlledStream(), controlledStream()]
    const bodies = open('assistant', [first.handler, second.handler])
    await userEvent.type(field(), 'Un')
    await userEvent.click(screen.getByRole('button', { name: 'Envoyer' }))

    expect(button('Envoyer')).not.toBeInTheDocument()
    expect(button('Arrêter')).toBeEnabled()
    // Not on « Arrêter »: a second press would stop at once.
    expect(field()).toHaveFocus()
    act(() => first.push(metadata + token('Voici')))
    await screen.findByText('Voici')
    // The next question is written meanwhile, and Enter does not lose it.
    await userEvent.type(field(), 'Deux{Enter}')
    expect(field()).toHaveValue('Deux')
    expect(bodies()).toHaveLength(1)

    await userEvent.click(screen.getByRole('button', { name: 'Arrêter' }))
    expect(button('Arrêter')).not.toBeInTheDocument()
    expect(field()).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(bodies()).toEqual([{ message: 'Un' }, { message: 'Deux', thread_id: THREAD }])
    expect(button('Arrêter')).toBeInTheDocument()

    // The answer ends while « Arrêter » has the focus: it goes back to the field.
    act(() => screen.getByRole('button', { name: 'Arrêter' }).focus())
    act(() => {
      second.push(token('Oui') + DONE)
      second.end()
    })
    await screen.findByRole('button', { name: 'Envoyer' })
    expect(field()).toHaveFocus()
  })

  it('la fin d’une réponse ne prend pas le focus à la personne', async () => {
    const stream = controlledStream()
    open('assistant', stream.handler)
    await userEvent.type(field(), 'Un{Enter}')
    act(() => screen.getByRole('button', { name: 'Nouveau' }).focus())
    act(() => {
      stream.push(metadata + token('Oui') + DONE)
      stream.end()
    })
    await screen.findByRole('button', { name: 'Envoyer' })
    expect(button('Nouveau')).toHaveFocus()
  })

  it.each<[Agent, string]>([
    ['assistant', 'Ce texte peut ne pas être gardé.'],
    ['rag', 'Cet échange peut ne pas être gardé.'],
  ])('après l’arrêt (%s) : ce qui n’est peut-être pas gardé, et la dépense, sans montant', async (agent, kept) => {
    const stream = controlledStream()
    open(agent, stream.handler)
    await userEvent.type(field(), 'Un{Enter}')
    act(() => stream.push(metadata + ev('step', { name: 'generation' }) + token('Le début')))
    await screen.findByText('Le début')
    await userEvent.click(screen.getByRole('button', { name: 'Arrêter' }))

    const said = screen.getByText('Réponse arrêtée.').parentElement
    expect(said).toHaveTextContent(
      `Réponse arrêtée. ${kept} Un arrêt peut compter plus qu'une réponse complète.`,
    )
    expect(document.body).not.toHaveTextContent(/[$€]/)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Un' })).toBeInTheDocument()
    if (agent === 'assistant') expect(screen.getByText('Le début')).toBeInTheDocument()
    else {
      expect(screen.queryByText('Le début')).not.toBeInTheDocument()
      expect(screen.getByRole('list', { name: 'Étapes' })).toBeInTheDocument()
    }
  })

  it('connexion coupée : le texte de l’assistant est dit incomplet (FR-27)', async () => {
    const stream = controlledStream()
    open('assistant', stream.handler)
    await userEvent.type(field(), 'Un{Enter}')
    act(() => stream.push(metadata + token('Le début')))
    await screen.findByText('Le début')
    act(() => stream.cut())
    expect(await screen.findByRole('alert')).toHaveTextContent('Le serveur est injoignable.')
    expect(screen.getByText('Le début')).toBeInTheDocument()
    expect(screen.getByText('Réponse incomplète.')).toBeInTheDocument()
  })
})

describe('arrivée du texte (AC-21)', () => {
  it('les autres messages ne sont pas refaits', async () => {
    const [first, second] = [controlledStream(), controlledStream()]
    open('assistant', [first.handler, second.handler])
    await userEvent.type(field(), 'Un{Enter}')
    act(() => {
      first.push(metadata + token('Première') + DONE)
      first.end()
    })
    await screen.findByRole('button', { name: 'Envoyer' })
    await userEvent.type(field(), 'Deux{Enter}')
    const shown = (text: string) =>
      vi.mocked(Answer).mock.calls.filter(([props]) => props.text === text).length
    const before = shown('Première')
    const node = screen.getByText('Première')

    let text = ''
    for (const word of ['Une ', 'autre ', 'réponse']) {
      text += word
      act(() => second.push(token(word)))
      await screen.findByText(text.trim())
      expect(shown(text)).toBe(1)
    }
    act(() => screen.getByRole('button', { name: 'Arrêter' }).click())
    expect(shown('Première')).toBe(before)
    expect(screen.getByText('Première')).toBe(node)
  })
})

describe('graphiques (spec 027, AC-13)', () => {
  it('aucune vue pendant l’arrivée, après un arrêt ou une coupure', async () => {
    const [stopped, cut, whole] = [controlledStream(), controlledStream(), controlledStream()]
    open('rag', [stopped.handler, cut.handler, whole.handler])
    const views = () => screen.queryAllByRole('button', { name: /^Voir/ })
    const ask = async (stream: typeof whole) => {
      await userEvent.type(field(), 'Un{Enter}')
      act(() => stream.push(metadata + token(CHARTED)))
      const table = await screen.findByRole('table')
      expect(views()).toEqual([])
      return table
    }
    await ask(stopped)
    await userEvent.click(screen.getByRole('button', { name: 'Arrêter' }))
    expect(screen.queryByRole('table')).not.toBeInTheDocument()

    await ask(cut)
    act(() => cut.cut())
    await screen.findByRole('alert')
    expect(views()).toEqual([])

    // Verified: the same table, at the same place, then what it can become.
    const table = await ask(whole)
    act(() => {
      whole.push(finalOf(CHARTED, CHARTED_BLOCKS) + DONE)
      whole.end()
    })
    await screen.findByRole('button', { name: /^Voir en graphique/ })
    expect(screen.getByRole('table')).toBe(table)
    await expectChart(document.body)
  })
})

describe('« Répondre avec un tableau » (spec 027, AC-8)', () => {
  it('« fais un graphique » demande le tableau, sans le bouton (spec 065, AC-1)', async () => {
    const bodies = open('rag', [sse(metadata + FINAL + DONE)])
    await userEvent.type(field(), 'Fais un graphique des loyers{Enter}')
    await screen.findByText(/Trois mois/)
    expect(bodies()).toEqual([{ message: 'Fais un graphique des loyers', as_table: true }])
  })

  it('activé pour une question, puis désactivé ; gardé après un refus de dépense', async () => {
    const answer = sse(metadata + FINAL + DONE)
    const bodies = open('rag', [answer, answer, refusedByLimit(), answer, refusedByLimit()])
    const table = () => screen.getByRole('button', { name: 'Répondre avec un tableau' })
    const isOn = async (on: boolean) => {
      await openAdd()
      expect(table()).toHaveAttribute('aria-pressed', String(on))
      // A sign, not the colour alone.
      expect(table().querySelectorAll('svg')).toHaveLength(on ? 1 : 0)
    }
    const ask = async (text: string) => {
      const sent = bodies().length
      await userEvent.type(field(), `${text}{Enter}`)
      expect(bodies()).toHaveLength(sent + 1)
      await screen.findByRole('button', { name: 'Envoyer' })
    }
    await isOn(false)
    await userEvent.click(table())
    await isOn(true)
    expect(bodies()).toEqual([])
    await userEvent.type(field(), 'Un{Enter}')
    // At once, without waiting for the answer.
    await isOn(false)
    await screen.findByText(/Trois mois/)
    await ask('Deux')
    await isOn(false)

    // Never asked: the question comes back as it was.
    await userEvent.click(table())
    await ask('Trois')
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(field()).toHaveValue('Trois')
    await isOn(true)
    await ask('')
    await isOn(false)
    expect(bodies()).toEqual([
      { message: 'Un', as_table: true },
      { message: 'Deux', thread_id: THREAD },
      { message: 'Trois', thread_id: THREAD, as_table: true },
      { message: 'Trois', thread_id: THREAD, as_table: true },
    ])
    // A question refused without it comes back without it.
    await ask('Quatre')
    await screen.findByRole('alert')
    await isOn(false)

    await userEvent.click(table())
    await userEvent.click(screen.getByRole('button', { name: 'Nouveau' }))
    await isOn(false)
  })
})

describe('copier une réponse (FR-31)', () => {
  it.each<[Agent, string, string[]]>([
    ['assistant', DONE, ['Copier la réponse']],
    ['rag', FINAL + DONE, ['Copier avec les numéros', 'Copier sans les numéros']],
  ])('%s : seulement une fois terminée', async (agent, end, names) => {
    const stream = controlledStream()
    open(agent, stream.handler)
    const copies = () => screen.queryAllByRole('button', { name: /^Copier/ })
    await userEvent.type(field(), 'Un{Enter}')
    act(() => stream.push(metadata + token('Le début')))
    await screen.findByText('Le début')
    expect(copies()).toEqual([])
    act(() => {
      stream.push(end)
      stream.end()
    })
    await screen.findByRole('button', { name: 'Envoyer' })
    expect(copies().map((copy) => copy.textContent?.trim())).toEqual(names)
  })
})

describe('annonces (AC-19)', () => {
  it.each<[Agent, string]>([
    ['assistant', DONE],
    ['rag', FINAL + DONE],
  ])('%s : en cours, terminée, arrêtée, jamais le texte', async (agent, end) => {
    const [first, second] = [controlledStream(), controlledStream()]
    open(agent, [first.handler, second.handler])
    expect(announced()).toBe('')
    await userEvent.type(field(), 'Un{Enter}')
    expect(announced()).toBe('Réponse en cours')
    act(() => first.push(metadata + token('Le début')))
    const text = await screen.findByText('Le début')
    expect(announced()).toBe('Réponse en cours')
    expect(text.closest('[aria-live], [role="status"], [role="log"]')).toBeNull()
    act(() => {
      first.push(end)
      first.end()
    })
    await waitFor(() => expect(announced()).toBe('Réponse terminée'))

    await userEvent.type(field(), 'Deux{Enter}')
    expect(announced()).toBe('Réponse en cours')
    await userEvent.click(screen.getByRole('button', { name: 'Arrêter' }))
    expect(announced()).toBe('Réponse arrêtée')
  })
})

describe('étapes (spec 026)', () => {
  const step = (name: string, status?: string, more = {}) => ev('step', { name, status, ...more })
  const list = () => screen.queryByRole('list', { name: 'Étapes' })

  it.each<[Agent, string]>([
    ['assistant', token('Trois mois.') + DONE],
    ['rag', FINAL + DONE],
  ])('%s, sans étapes : rien de vide', async (agent, events) => {
    open(agent, sse(metadata + events))
    await userEvent.type(field(), 'Un{Enter}')
    await screen.findByText(/Trois mois/)
    expect(list()).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /étape/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('coupée avant le premier mot : l’outil en échec reste déplié, l’erreur est dite', async () => {
    open('assistant', sse(metadata + ev('tool', { name: 'get_current_time', status: 'start' })))
    await userEvent.type(field(), 'Un{Enter}')
    await screen.findByRole('alert')
    expect(list()).toHaveTextContent("Consultation de l'heure En échec")
    expect(document.body).not.toHaveTextContent('get_current_time')
    // Nothing was written: nothing is incomplete.
    expect(screen.queryByText('Réponse incomplète.')).not.toBeInTheDocument()
  })

  it('annonce de chaque étape, sans toucher au focus', async () => {
    const [first, second] = [controlledStream(), controlledStream()]
    open('rag', [first.handler, second.handler])
    await userEvent.type(field(), 'Un{Enter}')
    const says = async (stream: typeof first, events: string, words: string) => {
      act(() => stream.push(events))
      await waitFor(() => expect(announced()).toBe(words))
      expect(field()).toHaveFocus()
    }
    await says(first, metadata + step('contextualization'), 'Compréhension de la question, en cours')
    await says(
      first,
      step('contextualization', 'skipped'),
      'Compréhension de la question, passée',
    )
    await says(first, step('retrieval', 'start'), 'Recherche dans les documents, en cours')
    await says(
      first,
      step('retrieval', 'end', { passages: 6, documents: 2 }),
      'Recherche dans les documents · 6 passages trouvés dans 2 documents, terminée',
    )
    await says(first, step('generation'), 'Génération de la réponse, en cours')
    // The draft that comes says nothing.
    await says(first, token('Le début'), 'Génération de la réponse, en cours')
    await screen.findByText('Le début')
    expect(announced()).toBe('Génération de la réponse, en cours')
    await says(
      first,
      step('verification'),
      'Génération de la réponse, terminée. Vérification des sources, en cours',
    )
    act(() => {
      first.push(FINAL + DONE)
      first.end()
    })
    await waitFor(() => expect(announced()).toMatch(/Réponse terminée$/))
    expect(screen.getByRole('button', { name: '4 étapes' })).toBeInTheDocument()

    await userEvent.type(field(), 'Deux{Enter}')
    expect(announced()).toBe('Réponse en cours')
    await says(second, metadata + step('generation'), 'Génération de la réponse, en cours')
    await userEvent.click(screen.getByRole('button', { name: 'Arrêter' }))
    expect(announced()).toBe('Génération de la réponse, arrêtée. Réponse arrêtée')
  })
})

describe('suivre la fin (FR-26, AC-15)', () => {
  it('la réponse vérifiée garde les paragraphes du brouillon : le navigateur s’y tient', async () => {
    const stream = controlledStream()
    open('rag', stream.handler)
    await userEvent.type(field(), 'Un{Enter}')
    act(() => stream.push(metadata + token('Trois mois [1].')))
    const read = (await screen.findByText(/Trois mois/)).closest('p')
    act(() => {
      stream.push(FINAL + DONE)
      stream.end()
    })
    await screen.findByRole('button', { name: 'Ouvrir la source 1' })
    expect(screen.getByText(/Trois mois/).closest('p')).toBe(read)
  })

  it('remonter, puis revenir à la fin', async () => {
    const stream = controlledStream()
    open('assistant', stream.handler)
    await userEvent.type(field(), 'Un{Enter}')
    const thread = screen.getByRole('heading', { name: 'Un' }).closest('.overflow-y-auto') as HTMLElement
    // jsdom has no layout: 400 px of screen, over a text that grows.
    let height = 1000
    Object.defineProperty(thread, 'clientHeight', { value: 400 })
    Object.defineProperty(thread, 'scrollHeight', { get: () => height })
    const arrives = async (text: string) => {
      height += 100
      act(() => stream.push(token(text)))
      await screen.findByText(new RegExp(`${text}$`))
    }
    act(() => stream.push(metadata))
    await arrives('un')
    expect(thread.scrollTop).toBe(1100)
    expect(button('Revenir à la fin')).not.toBeInTheDocument()

    // A little higher is enough, even if the text arrives before the browser tells it.
    thread.scrollTop = 660
    await arrives('deux')
    expect(thread.scrollTop).toBe(660)
    fireEvent.scroll(thread)
    await arrives('trois')
    expect(thread.scrollTop).toBe(660)

    await userEvent.click(screen.getByRole('button', { name: 'Revenir à la fin' }))
    expect(thread.scrollTop).toBe(1300)
    expect(button('Revenir à la fin')).not.toBeInTheDocument()
    expect(document.body).not.toHaveFocus()
    // Then the end is followed again.
    await arrives('quatre')
    expect(thread.scrollTop).toBe(1400)

    // Down to the end by hand: the same.
    thread.scrollTop = 500
    fireEvent.scroll(thread)
    expect(button('Revenir à la fin')).toBeInTheDocument()
    thread.scrollTop = 990
    fireEvent.scroll(thread)
    expect(button('Revenir à la fin')).not.toBeInTheDocument()
  })

  it.each<[Agent, string]>([
    ['rag', 'un brouillon effacé par l’arrêt'],
    ['assistant', 'une fenêtre agrandie, ou un bloc réduit'],
  ])('%s, %s : la fin est visible, elle est suivie de nouveau', async (agent, _case) => {
    // jsdom has no layout, so nothing to observe either.
    let resized = () => {}
    const watched: Element[] = []
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(tell: () => void) {
          resized = tell
        }
        observe = (el: Element) => watched.push(el)
        disconnect = () => {}
      },
    )
    const stream = controlledStream()
    open(agent, stream.handler)
    await userEvent.type(field(), 'Un{Enter}')
    const thread = screen.getByRole('heading', { name: 'Un' }).closest('.overflow-y-auto') as HTMLElement
    const size = { client: 400, scroll: 1000 }
    let top = 0
    Object.defineProperty(thread, 'clientHeight', { get: () => size.client })
    Object.defineProperty(thread, 'scrollHeight', { get: () => size.scroll })
    // As in a browser: never below the end.
    Object.defineProperty(thread, 'scrollTop', {
      get: () => Math.min(top, Math.max(0, size.scroll - size.client)),
      set: (asked: number) => {
        top = asked
      },
    })
    act(() => stream.push(metadata + token('début')))
    await screen.findByText('début')
    thread.scrollTop = 300
    fireEvent.scroll(thread)
    expect(button('Revenir à la fin')).toBeInTheDocument()

    if (agent === 'rag') {
      size.scroll = 400
      await userEvent.click(screen.getByRole('button', { name: 'Arrêter' }))
    } else {
      expect(watched).toEqual([thread, thread.firstElementChild])
      size.client = 1000
      act(() => resized())
    }
    expect(button('Revenir à la fin')).not.toBeInTheDocument()
    if (agent === 'rag') return

    size.scroll = 3000
    act(() => stream.push(token(' et suite')))
    await screen.findByText('début et suite')
    expect(thread.scrollTop).toBe(2000)
  })
})
