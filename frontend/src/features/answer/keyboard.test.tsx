import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CITATION, MESSAGE, SOURCE, THREAD, controlledStream, ev } from '../../test/analysis'
import { callsTo, json, mockFetch, sse } from '../../test/fetch'
import { ConversationLayout } from '../chat/ConversationLayout'
import { useChat } from '../chat/useChat'
import { Answer } from './Answer'
import { AnswerCopy } from './AnswerCopy'
import { blockFor, tableOf } from './charts/blockFor'

const many = (count: number, line: (i: number) => string) =>
  Array.from({ length: count }, (_, i) => line(i + 1)).join('\n')
const CODE = `\`\`\`sql\n${many(40, (i) => `SELECT ${i};`)}\n\`\`\``
const TABLE = `| a | b |\n|---|---|\n${many(60, (i) => `| ${i} | x |`)}`
const TEXT = `Voir [le guide](https://guide.example/) [1].\n\n${CODE}\n\n${TABLE}`

// Absent from jsdom.
const { createObjectURL, revokeObjectURL } = URL
beforeEach(() => {
  Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} })
})
afterEach(() => {
  Object.assign(URL, { createObjectURL, revokeObjectURL })
  vi.restoreAllMocks()
})

describe('clavier (AC-19)', () => {
  it('tout au clavier, focus stable, chaque bouton dit ce qu’il concerne', async () => {
    const user = userEvent.setup()
    const onCite = vi.fn()
    const saved = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    render(
      <>
        <Answer text={TEXT} citationNumbers={[1]} onCite={onCite} />
        <AnswerCopy text={TEXT} citationNumbers={[1]} />
      </>,
    )
    const next = async (name: string) => {
      await user.tab()
      expect(document.activeElement).toHaveAccessibleName(name)
    }
    const press = () => user.keyboard('{Enter}')
    const stays = (name: string) => expect(document.activeElement).toHaveAccessibleName(name)
    const copied = () => navigator.clipboard.readText()

    await next('le guide')
    await press()
    expect(screen.getByRole('alertdialog')).toContainElement(document.activeElement as HTMLElement)
    await user.keyboard('{Escape}')
    stays('le guide')

    await next('Ouvrir la source 1')
    await press()
    expect(onCite).toHaveBeenCalledWith(1, document.activeElement)

    await next('Copier le code SQL')
    await press()
    expect(await copied()).toMatch(/^SELECT 1;[^]*SELECT 40;$/)
    stays('Copier le code SQL')
    await next('Télécharger le code SQL')
    await press()
    expect(saved).toHaveBeenCalledTimes(1)
    await next('Code SQL')
    await next('Tout afficher (40 lignes) du code SQL')
    await press()
    expect(screen.getByRole('region', { name: 'Code SQL' })).toHaveTextContent('SELECT 40;')
    stays('Réduire le code SQL')

    await next('Copier le tableau 1')
    await press()
    expect(await copied()).toMatch(/60\tx$/)
    await next('Exporter le tableau 1 en CSV')
    await press()
    expect(saved).toHaveBeenCalledTimes(2)
    await next('Tableau 1')
    await next('Trier par a')
    await press()
    expect(screen.getByText('Trié par a, ordre croissant')).toBeVisible()
    stays('Trier par a')
    await next('Trier par b')
    await next('Tout afficher (60 lignes) du tableau 1')
    await press()
    expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(61)
    stays('Réduire le tableau 1')

    await next('Copier avec les numéros')
    await press()
    expect(await copied()).toBe(TEXT)
    await next('Copier sans les numéros')
    await press()
    expect(await copied()).toBe(TEXT.replace(' [1]', ''))
    await user.tab()
    expect(document.body).toHaveFocus()
  }, 30_000)

  it.each([
    ['Code SQL', CODE],
    ['Tableau 1', TABLE],
  ])('le texte qui arrive ne prend pas le focus : %s', async (name, block) => {
    const { rerender } = render(<Answer text="" inProgress />)
    const text = `Voici :\n\n${block}\n\nLa **suite**.`
    let zone: HTMLElement | null = null
    for (let end = 1; end <= text.length; end += 3) {
      rerender(<Answer text={text.slice(0, end)} inProgress />)
      if (zone === null) {
        zone = screen.queryByRole('region', { name })
        act(() => zone?.focus())
      } else {
        expect(zone, text.slice(0, end)).toHaveFocus()
      }
    }
    // Its buttons come with the end of the answer.
    rerender(<Answer text={text} />)
    expect(zone).toHaveFocus()
    expect(screen.getAllByRole('button').length).toBeGreaterThan(1)
    // The colours come later, and change nothing either.
    if (name === 'Code SQL') {
      await waitFor(() => expect(zone?.querySelector('.text-code-keyword')).toBeInTheDocument())
      expect(zone).toHaveFocus()
    }
  })

  it('sources, étapes et tri au clavier', async () => {
    // Spec 026, AC-17. Sorting itself is above: here, a source that moved with its row.
    const stream = controlledStream()
    mockFetch({
      'POST /api/agents/rag/stream': stream.handler,
      [`GET /api/conversations/${THREAD}/messages/${MESSAGE}/citations/1`]: json({
        status: 'available',
        citation: CITATION,
      }),
    })
    render(<Discussion agent="rag" />)
    await userEvent.type(screen.getByRole('textbox', { name: 'Message' }), 'Un{Enter}')
    const steps = ['contextualization', 'generation', 'verification']
    act(() => stream.push(ev('metadata', { thread_id: THREAD, model: MODEL })))
    await tabTo('Arrêter')
    for (const [i, name] of steps.entries()) {
      act(() => stream.push(ev('step', { name })))
      await waitFor(() => expect(screen.getAllByRole('listitem')).toHaveLength(i + 1))
      on('Arrêter')
    }
    act(() => {
      stream.push(
        ev('final', {
          text: '| Contrat | Préavis |\n|---|---|\n| Sud | un mois |\n| Nord | trois mois [1] |',
          outcome: 'answered',
          citations: [SOURCE],
          message_id: MESSAGE,
          searched_question: null,
          truncated: false,
        }) + ev('done'),
      )
      stream.end()
    })
    await screen.findByRole('table')

    act(() => screen.getByRole('button', { name: 'Nouveau' }).focus())
    await tabTo('3 étapes')
    await press()
    expect(screen.getByRole('list', { name: 'Étapes' })).toBeVisible()
    on('3 étapes')

    await tabTo('Trier par Contrat')
    await press()
    const rows = within(screen.getByRole('table')).getAllByRole('row')
    expect(rows[1]).toHaveTextContent('Nord')
    await tabTo('Ouvrir la source 1')
    await press()
    expect(await screen.findByText(CITATION.text)).toBeVisible()
    expect(screen.getByText('Source 1')).toHaveFocus()
    await userEvent.tab({ shift: true })
    on('Toutes les sources')
    await press()
    on('Source 1 Article 9 › page 4')
    await press(' ')
    expect(screen.getByText('Source 1')).toHaveFocus()
    await press('{Escape}')
    on('Ouvrir la source 1')

    await tabTo('Sources (1)')
    await press()
    expect(document.activeElement).toHaveTextContent('Sources (1)')
    await userEvent.tab()
    on('Fermer les sources')
    await press()
    on('Sources (1)')
  })

  it('demander un tableau, changer de vue, choisir, ouvrir une source, revenir', async () => {
    // Spec 027, AC-15.
    const text =
      '| Bail | Loyer | Durée |\n|---|---|---|\n| Sud | 950 € [1] | 12 mois [1] |\n| Nord | 1 200 € [1] | 36 mois [1] |'
    const block = blockFor(tableOf(text), {
      charts: [
        { views: ['bars'], columns: [1] },
        { views: ['bars'], columns: [2] },
      ],
    })
    const route = 'POST /api/agents/rag/stream'
    const spy = mockFetch({
      [route]: sse(
        ev('metadata', { thread_id: THREAD, model: MODEL }) +
          ev('final', {
            text,
            outcome: 'answered',
            citations: [SOURCE],
            message_id: MESSAGE,
            searched_question: null,
            truncated: false,
            blocks: [block],
          }) +
          ev('done'),
      ),
      [`GET /api/conversations/${THREAD}/messages/${MESSAGE}/citations/1`]: json({
        status: 'available',
        citation: CITATION,
      }),
    })
    render(<Discussion agent="rag" />)
    const pressed = (state: boolean) =>
      expect(document.activeElement).toHaveAttribute('aria-pressed', String(state))

    await userEvent.type(screen.getByRole('textbox', { name: 'Message' }), 'Quels loyers ?')
    await userEvent.tab()
    on('Ajouter')
    await press(' ')
    await tabTo('Répondre avec un tableau')
    pressed(false)
    await press(' ')
    on('Répondre avec un tableau')
    pressed(true)
    await userEvent.keyboard('{Escape}')
    on('Ajouter')
    await userEvent.tab()
    on('Envoyer')
    await press()
    on('Message')
    expect(callsTo(spy, route)[0].body).toEqual({ message: 'Quels loyers ?', as_table: true })
    await screen.findByRole('table')
    expect(screen.queryByText('Réponse avec un tableau')).toBeNull()

    act(() => screen.getByRole('button', { name: 'Nouveau' }).focus())
    await tabTo('Voir en graphique, tableau 1')
    await press()
    on('Voir le tableau 1')
    expect(await screen.findByRole('figure', { name: 'Loyer par Bail' })).toHaveAccessibleDescription(
      'Barres. 2 valeurs, de 950 € (Sud) à 1 200 € (Nord).',
    )
    on('Voir le tableau 1')
    await tabTo('Durée')
    pressed(false)
    await press(' ')
    on('Durée')
    pressed(true)
    expect(screen.getByRole('figure', { name: 'Durée par Bail' })).toHaveTextContent('36 mois')

    await tabTo('Ouvrir la source 1')
    await press()
    expect(await screen.findByText(CITATION.text)).toBeVisible()
    expect(screen.getByText('Source 1')).toHaveFocus()
    await press('{Escape}')
    on('Ouvrir la source 1')

    await tabTo('Voir le tableau 1', { shift: true })
    await press()
    on('Voir en graphique, tableau 1')
    expect(screen.queryByRole('figure')).not.toBeInTheDocument()
    await userEvent.tab()
    await userEvent.tab()
    await userEvent.tab()
    on('Tableau 1')
  })

  it('arrêter au clavier', async () => {
    const stream = controlledStream()
    mockFetch({ 'POST /api/agents/assistant/stream': stream.handler })
    render(<Discussion />)
    const field = screen.getByRole('textbox', { name: 'Message' })
    await userEvent.type(field, 'Un{Enter}')
    act(() => stream.push(ev('token', { text: 'Voici' })))
    await screen.findByText('Voici')
    await userEvent.tab()
    expect(screen.getByRole('button', { name: 'Arrêter' })).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(screen.getByText('Réponse arrêtée.')).toBeInTheDocument()
    expect(field).toHaveFocus()
  })
})

const on = (name: string) => expect(document.activeElement).toHaveAccessibleName(name)
const press = (keys = '{Enter}') => userEvent.keyboard(keys)
/** Tab, as many times as needed, never out of the page. */
async function tabTo(name: string, options?: { shift: boolean }) {
  for (let i = 0; i < 20; i++) {
    await userEvent.tab(options)
    if (screen.queryByRole('button', { name }) === document.activeElement) return
  }
  throw new Error(`Out of reach: ${name}`)
}

function Discussion({ agent = 'assistant' }: { agent?: keyof typeof TARGETS }) {
  const chat = useChat('org-acme', TARGETS[agent])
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

const TARGETS = {
  assistant: { kind: 'builtin', name: 'assistant' },
  rag: { kind: 'builtin', name: 'rag' },
} as const
const MODEL = { id: 'm', display_name: 'Modèle', provider: 'google_genai' }
