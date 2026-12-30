import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { type Handler, apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { ALICE, AS_MEMBER, LOST_BASE_ID, PRICED_GEMINI } from '../../test/fixtures'
import { LAUNCH, LISTED, METHOD, MISSION, STANDING, STANDS } from '../../test/method'
import { AgentsPanel } from '../agents/AgentsPanel'

const THREAD = '66666666-6666-4666-8666-666666666666'

/** Carole's agents, with « Relances » open on its sheet. */
async function show(routes: Record<string, Handler>, listed = LISTED) {
  const fetch = mockFetch({
    'GET /api/configured-agents': json([]),
    'GET /api/workflows': json([listed]),
    [STANDS]: json(STANDING),
    ...routes,
  })
  const onConversation = vi.fn()
  render(
    <AgentsPanel
      organization={AS_MEMBER}
      currentUser={{ id: ALICE.user_id, name: 'Carole' }}
      onChat={vi.fn()}
      onConversation={onConversation}
    />,
  )
  if (!listed.is_owner) await userEvent.click(screen.getByRole('button', { name: 'Partagés avec moi' }))
  const sheet = within(await screen.findByRole('complementary', { name: 'Fiche de la méthode' }))
  return { fetch, onConversation, sheet }
}

const launch = async (sheet: Awaited<ReturnType<typeof show>>['sheet']) =>
  userEvent.click(await sheet.findByRole('button', { name: 'Lancer' }))
const answer = () => screen.findByRole('textbox', { name: 'Quel mois ?' })
const prepare = () => screen.getByRole('button', { name: 'Préparer la mission' })
const text = (element: HTMLElement) => (element.textContent ?? '').replace(/\s/g, ' ')

afterEach(() => vi.restoreAllMocks())

describe('la fiche (FR-7, FR-12, FR-15)', () => {
  it('à son propriétaire : ses tâches, ses questions et ses propres lancements', async () => {
    const { sheet } = await show({})
    expect(screen.getAllByText('Méthode').length).toBeGreaterThan(0)
    const tasks = within(await sheet.findByRole('list', { name: 'Tâches' })).getAllByRole('listitem')
    expect(tasks.map((task) => task.textContent)).toEqual([
      '1.Chercher : Trouver les retards',
      '2.Rédiger : Écrire les lettres',
    ])
    expect(sheet.getByRole('list', { name: 'Questions au lancement' })).toHaveTextContent('Quel mois ?')
    const facts = sheet.getAllByRole('definition').map(text)
    expect(facts).toEqual(['4', '3', '0,12 $'])
  })

  it('à qui la reçoit sans toutes ses bases : ce qui manque, sans nom, et rien à lancer (AC-6)', async () => {
    const { sheet } = await show(
      {},
      {
        ...LISTED,
        is_owner: false,
        scope: null,
        total_knowledge_bases: 2,
        method: { steps: STANDING.steps, use: null },
      },
    )
    expect(await sheet.findByText(/^Vous n'avez pas accès à 1 des 2 bases/)).toBeInTheDocument()
    expect(sheet.queryByRole('button')).not.toHaveAccessibleName('Lancer')
    expect(sheet.queryByText('Vos lancements')).toBeNull()
  })
})

describe('le lancement (AC-5, AC-6, AC-10)', () => {
  it('au clavier : une réponse, puis le plan à approuver dans sa conversation', async () => {
    const { fetch, onConversation, sheet } = await show({
      [LAUNCH]: json({ conversation_id: THREAD, mission_id: MISSION }, 201),
    })
    await launch(sheet)
    const month = await answer()
    await userEvent.click(prepare())
    expect(month).toHaveFocus()
    expect(month).toHaveAccessibleDescription('Répondez à cette question.')
    expect(callsTo(fetch, LAUNCH)).toHaveLength(0)

    await userEvent.keyboard(' avril ')
    prepare().focus()
    await userEvent.keyboard('{Enter}')
    await vi.waitFor(() => expect(onConversation).toHaveBeenCalledWith(THREAD))
    expect(callsTo(fetch, LAUNCH)[0].body).toEqual({
      answers: ['avril'],
      model_id: PRICED_GEMINI.id,
    })
  })

  it('un refus garde les réponses', async () => {
    const { sheet, onConversation } = await show({ [LAUNCH]: apiError(409, 'method_bases_missing') })
    await launch(sheet)
    await userEvent.type(await answer(), 'avril')
    await userEvent.click(prepare())
    expect(await screen.findByRole('alert')).toHaveTextContent(/toutes les bases de cette méthode/)
    expect(screen.getByRole('alert')).toHaveFocus()
    expect(await answer()).toHaveValue('avril')
    expect(onConversation).not.toHaveBeenCalled()
  })

  it('une action ou une base qui manque : dit lesquelles, sans révéler la base', async () => {
    const { sheet } = await show({
      [STANDS]: json({
        ...STANDING,
        total_knowledge_bases: 2,
        missing_capabilities: ['web_search', 'emails'],
      }),
    })
    await launch(sheet)
    expect(await screen.findByText('Non disponible ici : Chercher sur le web, Envoyer des courriels.')).toBeInTheDocument()
    expect(screen.getByText(/^Vous n'avez pas accès à 1 des 2 bases/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Préparer la mission' })).toBeNull()
    expect(document.body).not.toHaveTextContent(LOST_BASE_ID)
    expect(METHOD).toBe(STANDING.id)
  })
})
