import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Composer } from './Composer'

const running: FakeRecognition[] = []
class FakeRecognition {
  static state = 'available'
  static available = vi.fn(() => Promise.resolve(FakeRecognition.state))
  get processLocally() {
    return this.local
  }
  set processLocally(value: boolean) {
    this.local = value
  }
  local = false
  lang = ''
  onresult: ((event: unknown) => void) | null = null
  onerror: ((event: { error: string }) => void) | null = null
  onend: (() => void) | null = null
  start = () => void running.push(this)
  stop = () => this.onend?.()
  abort = () => this.onend?.()
  hear = (transcript: string) =>
    act(() => this.onresult?.({ resultIndex: 0, results: [Object.assign([{ transcript }], { isFinal: true })] }))
}

function show() {
  const onSend = vi.fn(() => Promise.resolve(true))
  render(<Composer canSend isBusy={false} model={null} conversation={0} onSend={onSend} />)
  return onSend
}

afterEach(() => {
  vi.unstubAllGlobals()
  running.length = 0
  FakeRecognition.state = 'available'
})

describe('dicter (spec 050, AC-8)', () => {
  it.each(['downloadable', 'unavailable'])('reconnaissance %s sur l’appareil : aucun bouton', async (state) => {
    FakeRecognition.state = state
    vi.stubGlobal('SpeechRecognition', FakeRecognition)
    show()
    await waitFor(() => expect(FakeRecognition.available).toHaveBeenCalledWith({ langs: ['fr-FR'], processLocally: true }))
    expect(screen.queryByRole('button', { name: 'Dicter' })).not.toBeInTheDocument()
  })

  it('celle qui envoie la voix à distance n’est jamais prise', async () => {
    vi.stubGlobal('webkitSpeechRecognition', FakeRecognition)
    vi.stubGlobal('SpeechRecognition', class {})
    show()
    await act(() => Promise.resolve())
    expect(screen.queryByRole('button', { name: 'Dicter' })).not.toBeInTheDocument()
  })

  it('le texte dicté attend dans le champ ; un refus du micro se dit', async () => {
    vi.stubGlobal('SpeechRecognition', FakeRecognition)
    const onSend = show()
    await userEvent.type(screen.getByLabelText('Message'), 'Bonjour,')
    await userEvent.click(await screen.findByRole('button', { name: 'Dicter' }))
    expect(running[0].local).toBe(true)
    running[0].hear(' je veux suivre mes ventes ')
    expect(screen.getByLabelText('Message')).toHaveValue('Bonjour, je veux suivre mes ventes')
    expect(onSend).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Arrêter la dictée' }))
    expect(screen.getByLabelText('Message')).toHaveFocus()

    await userEvent.click(screen.getByRole('button', { name: 'Dicter' }))
    act(() => running[1].onerror?.({ error: 'not-allowed' }))
    expect(screen.getByRole('alert')).toHaveTextContent('micro')
  })
})
