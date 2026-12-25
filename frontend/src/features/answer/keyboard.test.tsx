import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { controlledStream, ev } from '../../test/analysis'
import { mockFetch } from '../../test/fetch'
import { ConversationLayout } from '../chat/ConversationLayout'
import { useChat } from '../chat/useChat'
import { Answer } from './Answer'
import { AnswerCopy } from './AnswerCopy'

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

function Discussion() {
  const chat = useChat('org-acme', ASSISTANT)
  return (
    <ConversationLayout
      orgId="org-acme"
      chat={chat}
      title="Une question ?"
      setup={null}
      canSend
      canDownload={false}
      onSend={chat.send}
      onNew={chat.reset}
    />
  )
}

const ASSISTANT = { kind: 'builtin', name: 'assistant' } as const
