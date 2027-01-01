import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Activity, setCsrfToken } from '../../lib/api'
import { callsTo, mockFetch, noContent } from '../../test/fetch'
import { HOSTILE_NAME } from '../../test/fixtures'
import { REGULAR } from '../../test/regular'
import { LARGE_SCREEN, PHONE, setScreenWidth } from '../../test/screenWidth'
import { ActivityButton } from './ActivityButton'
import { ActivityPanel } from './ActivityPanel'
import { ActivityToggleContext, toValidate } from './activity'
import { useActivityPanel } from './useActivityPanel'

const NONE: Activity = { running: null, unseen: [], waiting: [], runs: [], regular: [] }
const mission = (n: number, request: string) => ({
  mission_id: `m${n}`,
  conversation_id: `c${n}`,
  request,
})
const UNTIL = '2027-01-04T07:00:00Z'
const FULL: Activity = {
  running: { ...mission(1, 'Compare les offres'), asks: false },
  unseen: [{ ...mission(2, 'Résume les contrats'), completed: true }],
  waiting: [{ ...mission(3, HOSTILE_NAME), asks_questions: false, expires_at: UNTIL }],
  runs: [{ run_id: 'r1', workflow_id: 'w1', name: 'Relances', deadline: UNTIL }],
  regular: [
    { ...REGULAR, id: 'p1', request: 'Point du mardi', status: 'paused', reason: 'person', next_at: null },
    { ...REGULAR, id: 'p2', request: 'Point du jeudi', status: 'paused', reason: 'unread', next_at: null },
    REGULAR,
  ],
}

const onConversation = vi.fn()
const onWorkflow = vi.fn()
const onChanged = vi.fn()

function Shell({ activity }: { activity: Activity }) {
  const panel = useActivityPanel()
  return (
    <ActivityToggleContext value={{ ...panel, count: toValidate(activity) }}>
      <ActivityButton />
      {panel.open && (
        <ActivityPanel
          orgId="org-acme"
          activity={activity}
          isOver={!panel.isWide}
          onClose={panel.close}
          onConversation={onConversation}
          onWorkflow={onWorkflow}
          onChanged={onChanged}
        />
      )}
    </ActivityToggleContext>
  )
}
const toggle = () => screen.getByRole('button', { name: /^Activité/ })
const group = (name: string) => within(screen.getByRole('region', { name }))

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  setScreenWidth(LARGE_SCREEN)
  localStorage.clear()
  vi.restoreAllMocks()
  for (const spy of [onConversation, onWorkflow, onChanged]) spy.mockReset()
})

describe('le panneau de la discussion (spec 064)', () => {
  it('chaque chose dans son groupe, et chaque ligne mène où agir (AC-1, AC-3)', async () => {
    render(<Shell activity={FULL} />)
    await userEvent.click(toggle())
    expect(screen.getAllByRole('heading', { level: 3 }).map((one) => one.textContent)).toEqual([
      'À valider',
      'En cours',
      'Terminé',
      'Prévu',
    ])
    const toDo = group('À valider')
    expect(toDo.getByText('Point du jeudi')).toBeInTheDocument()
    expect(toDo.queryByText('Point du mardi')).toBeNull()
    expect(document.querySelector('aside img, aside script, aside b')).toBeNull()

    await userEvent.click(toDo.getByRole('button', { name: /Plan à approuver/ }))
    await userEvent.click(toDo.getByRole('button', { name: /^Relances/ }))
    await userEvent.click(group('En cours').getByRole('button', { name: /^Compare les offres/ }))
    await userEvent.click(group('Terminé').getByRole('button', { name: /Résultat prêt/ }))
    await userEvent.click(group('Prévu').getByRole('button', { name: REGULAR.request }))
    expect(onConversation.mock.calls).toEqual([['c3'], ['c1'], ['c2'], [REGULAR.conversation_id]])
    expect(onWorkflow).toHaveBeenCalledExactlyOnceWith('w1')
  })

  it('une mission qui demande un accord est à valider, et plus « en cours »', async () => {
    render(<Shell activity={{ ...NONE, running: { ...mission(1, 'Écris à Paul'), asks: true } }} />)
    await userEvent.click(screen.getByRole('button', { name: 'Activité, 1 à valider' }))
    expect(group('À valider').getByRole('button', { name: /Attend votre accord/ })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'En cours' })).toBeNull()
  })

  it('une tâche régulière s’arrête ici', async () => {
    const path = `DELETE /api/regular-tasks/${REGULAR.id}`
    const spy = mockFetch({ [path]: noContent() })
    render(<Shell activity={{ ...NONE, regular: [REGULAR] }} />)
    await userEvent.click(toggle())
    await userEvent.click(screen.getByRole('button', { name: `Arrêter : ${REGULAR.request}` }))
    await waitFor(() => expect(onChanged).toHaveBeenCalledOnce())
    expect(callsTo(spy, path)).toHaveLength(1)
  })

  it('fermé au départ ; ouvert, il le reste sur cet appareil (AC-4)', async () => {
    const first = render(<Shell activity={FULL} />)
    expect(screen.queryByRole('complementary')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Activité, 3 à valider' }))
    first.unmount()

    const second = render(<Shell activity={NONE} />)
    expect(screen.getByRole('complementary', { name: 'Activité' })).toHaveTextContent('Rien en cours.')
    await userEvent.click(screen.getByRole('button', { name: "Fermer l'activité" }))
    second.unmount()

    render(<Shell activity={NONE} />)
    expect(screen.queryByRole('complementary')).toBeNull()
  })

  it('sur un téléphone : fermé, par-dessus, et Échap rend le focus (AC-4, AC-5)', async () => {
    localStorage.setItem('forge.activity', 'open')
    setScreenWidth(PHONE)
    render(<Shell activity={FULL} />)
    expect(screen.queryByRole('dialog')).toBeNull()
    await userEvent.click(toggle())
    expect(screen.getByRole('dialog', { name: 'Activité' })).toContainElement(
      document.activeElement as HTMLElement,
    )
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    await waitFor(() => expect(toggle()).toHaveFocus())
  })
})
