import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { AnswerSteps } from './AnswerSteps'
import { type Step, type StepState, withTool } from './steps'

const lines = () => screen.getAllByRole('listitem').map((line) => line.textContent)
const list = () => screen.queryByRole('list', { name: 'Étapes' })
/** Its drawing: decorative, so without any name. */
const sign = (line: Element) => line.querySelector('svg path')?.getAttribute('d')

const FOUR: Step[] = [
  { kind: 'rag', name: 'contextualization', state: 'done' },
  {
    kind: 'rag',
    name: 'retrieval',
    state: 'done',
    query: 'préavis du bail <b>Sud</b>',
    found: { passages: 6, documents: 2 },
  },
  { kind: 'rag', name: 'generation', state: 'done' },
  { kind: 'rag', name: 'verification', state: 'done' },
]

describe('les étapes d’une réponse', () => {
  it('seule une étape terminée a une coche', () => {
    const words: [StepState, string][] = [
      ['running', 'En cours'],
      ['done', 'Terminée'],
      ['skipped', 'Passée'],
      ['failed', 'En échec'],
      ['stopped', 'Arrêtée'],
    ]
    const steps = words.map(([state]): Step => ({ kind: 'rag', name: 'generation', state }))
    render(<AnswerSteps steps={steps} answer="running" />)

    // A word for each state, and a sign of its own: never the colour alone (FR-10).
    expect(lines()).toEqual(words.map(([, word]) => `Génération de la réponse ${word}`))
    const signs = screen.getAllByRole('listitem').map(sign)
    expect(new Set(signs).size).toBe(words.length)
  })

  it('une phrase par étape, une recherche sur une ligne', () => {
    render(
      <AnswerSteps
        steps={[
          ...FOUR,
          { kind: 'rag', name: 'rephrasing', state: 'skipped' },
          { kind: 'rag', name: 'retrieval', state: 'done', found: { passages: 1, documents: 1 } },
          { kind: 'rag', name: 'retrieval', state: 'done', found: { passages: 0, documents: 0 } },
          { kind: 'rag', name: 'retrieval', state: 'running' },
        ]}
        answer="running"
      />,
    )
    expect(lines()).toEqual([
      'Compréhension de la question Terminée',
      'Recherche : préavis du bail <b>Sud</b> · 6 passages trouvés dans 2 documents Terminée',
      'Génération de la réponse Terminée',
      'Vérification des sources Terminée',
      'Nouvelle formulation Passée',
      'Recherche dans les documents · 1 passage trouvé dans 1 document Terminée',
      'Recherche dans les documents · aucun passage trouvé Terminée',
      'Recherche dans les documents En cours',
    ])
  })

  it('repliées à la fin, dépliées après un échec ou un arrêt', async () => {
    const { rerender, unmount } = render(<AnswerSteps steps={FOUR} answer="running" />)
    expect(list()).toBeInTheDocument()
    // Nothing to reach meanwhile: a step that comes cannot move the focus.
    expect(screen.queryByRole('button')).not.toBeInTheDocument()

    rerender(<AnswerSteps steps={FOUR} answer="done" />)
    const fold = screen.getByRole('button', { name: '4 étapes' })
    expect(fold).toHaveAttribute('aria-expanded', 'false')
    expect(list()).not.toBeInTheDocument()
    await userEvent.click(fold)
    expect(fold).toHaveAttribute('aria-expanded', 'true')
    expect(lines()).toHaveLength(4)
    await userEvent.click(fold)
    expect(list()).not.toBeInTheDocument()
    unmount()

    render(<AnswerSteps steps={[{ kind: 'rag', name: 'generation', state: 'failed' }]} answer="broken" />)
    expect(lines()).toEqual(['Génération de la réponse En échec'])
    await userEvent.click(screen.getByRole('button', { name: '1 étape' }))
    expect(list()).not.toBeInTheDocument()
  })

  it('outils de l’assistant en français, répétés, inconnus, `constructor`', () => {
    const used = (...names: string[]) =>
      names.reduce<Step[]>(
        (steps, name) => withTool(withTool(steps, { name, status: 'start' }), { name, status: 'end' }),
        [],
      )
    const names = ['get_current_time', 'get_current_time', 'secret_lookup', 'task', 'constructor']
    render(<AnswerSteps steps={used(...names)} answer="running" />)
    expect(lines()).toEqual([
      "Consultation de l'heure · 2 fois Terminée",
      "Utilisation d'un outil Terminée",
      'Travail confié à un assistant secondaire Terminée',
      "Utilisation d'un outil Terminée",
    ])
  })
})
