import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { WorkflowRun } from '../../lib/api'
import { controlledStream } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, mockFetch, sse } from '../../test/fetch'
import {
  AS_MEMBER,
  HOSTILE_NAME,
  LAUNCH_PREVIEW,
  PRICED_GEMINI,
  USABLE_DEFAULT_ONLY,
} from '../../test/fixtures'
import {
  READ_RUN,
  RUN,
  RUN_STARTED,
  STOP_RUN,
  approvalEvent,
  endedRun,
  reading,
  runError,
  searching,
  waitingRun,
  writing,
} from '../../test/workflowRun'
import { WorkflowScreen, type WorkflowView } from './WorkflowScreen'

const { workflow_id: ID, name: NAME } = LAUNCH_PREVIEW
const LAUNCH = `POST /api/workflows/${ID}/runs`

function show(initial: WorkflowView, routes: Record<string, Handler | Handler[]> = {}) {
  const fetch = mockFetch({
    [`GET /api/workflows/${ID}/launch`]: json({ ...LAUNCH_PREVIEW, questions: [] }),
    'GET /api/agents/workflow/models': json({ ...USABLE_DEFAULT_ONLY, models: [PRICED_GEMINI] }),
    ...routes,
  })
  const onClose = vi.fn()
  const { unmount } = render(
    <WorkflowScreen organization={AS_MEMBER} initial={initial} onChanged={vi.fn()} onClose={onClose} />,
  )
  return { fetch, onClose, unmount }
}

/** Launches the workflow, whose stream is then given piece by piece. */
async function launched(routes: Record<string, Handler | Handler[]> = {}) {
  const stream = controlledStream()
  const shown = show({ screen: 'launch', workflowId: ID }, { [LAUNCH]: stream.handler, ...routes })
  await userEvent.click(await screen.findByRole('button', { name: /^Lancer/ }))
  stream.push(RUN_STARTED)
  const progress = await screen.findByRole('region', { name: 'Exécution en cours' })
  return { ...shown, stream, progress }
}
const reopened = (run: WorkflowRun, routes: Record<string, Handler | Handler[]> = {}) =>
  show({ screen: 'run', workflowId: ID, name: NAME, runId: RUN }, { [READ_RUN]: json(run), ...routes })

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const labels = () =>
  within(screen.getByRole('list', { name: 'Étapes' }))
    .getAllByRole('listitem')
    .map((step) => step.lastElementChild?.textContent)
/** Whether the browser would ask before closing the page. */
const closingIsWarned = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))

afterEach(() => vi.restoreAllMocks())

describe('suivi (FR-15, AC-9, AC-25)', () => {
  it('annonce l’étape en cours, les documents lus, et montre les étapes finies', async () => {
    const { stream, progress } = await launched()
    const status = within(progress).getByRole('status')
    // The questions are answered before the launch.
    expect(status).toHaveTextContent('Chercher : Trouver les contrats')
    expect(progress).toHaveTextContent("le quitter ou fermer la page arrête l'exécution")

    act(() => stream.push(searching + reading(4, 12)))
    await waitFor(() => expect(status).toHaveTextContent('4 documents lus sur 12'))
    expect(status).toHaveTextContent('Lire : Lire chaque contrat')
    expect(status).toHaveTextContent('Étape 4 sur 5')
    expect(labels()).toEqual(['terminée', 'terminée', 'terminée', 'en cours', 'à venir'])
    expect(document.querySelector('[aria-current="step"]')).toHaveTextContent('Lire')

    act(() => stream.push(writing))
    await waitFor(() => expect(status).toHaveTextContent('Rédiger : Tableau des différences'))
    expect(status).not.toHaveTextContent('documents lus')
  })

  it('« Arrêter » : la route d’abord, puis le flux est fermé, et rien ne suit', async () => {
    let answer: (response: Response) => void = () => {}
    const { fetch, stream, progress } = await launched({
      [STOP_RUN]: () => new Promise<Response>((resolve) => (answer = resolve)),
    })
    await userEvent.click(within(progress).getByRole('button', { name: 'Arrêter' }))

    const stopping = within(progress).getByRole('button', { name: 'Arrêt en cours…' })
    expect(stopping).toHaveFocus()
    // Still stopping when a step is told meanwhile.
    act(() => stream.push(reading(1, 12)))
    await within(progress).findByText(/1 document lu/)
    await userEvent.click(stopping)
    expect(callsTo(fetch, STOP_RUN)).toHaveLength(1)
    expect(callsTo(fetch, LAUNCH)[0].signal?.aborted).toBe(false)

    answer(new Response(null, { status: 204 }))
    expect(await screen.findByText(/Aucun résultat n'a été rédigé/)).toHaveFocus()
    expect(callsTo(fetch, LAUNCH)[0].signal?.aborted).toBe(true)
    expect(labels()).toEqual(['terminée', 'terminée', 'terminée', 'arrêtée', 'à venir'])
    await waitFor(() => expect(closingIsWarned()).toBe(false))

    await userEvent.click(button('Lancer à nouveau'))
    expect(await screen.findByRole('button', { name: /^Lancer \(/ })).toBeInTheDocument()
  })

  it('arrêt demandé trop tard : la fin qui arrive est montrée', async () => {
    const { fetch, stream, progress } = await launched({ [STOP_RUN]: apiError(409, 'approval_closed') })
    await userEvent.click(within(progress).getByRole('button', { name: 'Arrêter' }))
    await waitFor(() => expect(callsTo(fetch, STOP_RUN)).toHaveLength(1))
    expect(callsTo(fetch, LAUNCH)[0].signal?.aborted).toBe(false)

    act(() => stream.push(runError('model_unavailable', 1)))
    expect(await screen.findByRole('alert')).toHaveTextContent(/a échoué/)
  })

  it.each([
    ['model_unavailable', /^L'étape 4, Lire : Lire chaque contrat, a échoué\. Le modèle est/, 'en échec'],
    ['agent_error', /^L'étape 4, Lire : Lire chaque contrat, a échoué\. L'exécution a/, 'en échec'],
    // A right lost: neither the step, nor the document, nor why (FR-28).
    ['access_lost', /^L'exécution s'est arrêtée : une partie des informations/, 'arrêtée'],
  ])('erreur %s : nomme l’étape en panne, jamais un droit perdu', async (code, message, label) => {
    const { stream } = await launched()
    act(() => stream.push(reading(2, 12) + runError(code, 3)))
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toMatch(message)
    expect(alert).toHaveFocus()
    expect(alert).not.toHaveTextContent('Raw server message')
    expect(labels()[3]).toBe(label)
  })

  it('un flux coupé ou incomplet n’est jamais une fin normale', async () => {
    const { stream } = await launched()
    stream.cut()
    expect(await screen.findByRole('alert')).toHaveTextContent('Le serveur est injoignable.')
  })
})

describe('quitter (FR-15, H4)', () => {
  it('au travail : prévient avant de fermer la page, et demande avant de revenir', async () => {
    const { fetch, onClose, unmount } = await launched()
    await waitFor(() => expect(closingIsWarned()).toBe(true))

    await userEvent.click(button('Retour aux agents'))
    const dialog = screen.getByRole('alertdialog', { name: "Quitter et arrêter l'exécution ?" })
    expect(dialog).toHaveAccessibleDescription(/L'exécution sera arrêtée/)
    expect(within(dialog).getByRole('button', { name: 'Rester' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(onClose).not.toHaveBeenCalled()

    await userEvent.click(button('Retour aux agents'))
    await userEvent.click(button('Arrêter et quitter'))
    expect(onClose).toHaveBeenCalled()
    unmount()
    expect(callsTo(fetch, LAUNCH)[0].signal?.aborted).toBe(true)
  })

  it('en attente : la question tombe, et rien ne retient plus la personne', async () => {
    const { onClose, stream } = await launched()
    await userEvent.click(button('Retour aux agents'))
    act(() => stream.push(approvalEvent()))

    expect(await screen.findByRole('heading', { name: 'Documents à approuver' })).toHaveFocus()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await waitFor(() => expect(closingIsWarned()).toBe(false))
    await userEvent.click(button('Retour aux agents'))
    expect(onClose).toHaveBeenCalled()
  })
})

describe('retour sur une attente (FR-18, AC-11)', () => {
  it('la retrouve, avec son étape', async () => {
    reopened(waitingRun())
    expect(await screen.findByRole('heading', { name: 'Documents à approuver' })).toHaveFocus()
    expect(screen.getByText('Attend votre accord')).toHaveAttribute('role', 'status')
    expect(labels()).toEqual(['terminée', 'terminée', 'attend votre accord', 'à venir', 'à venir'])
  })

  it.each([
    [endedRun('expired'), /délai de 24 heures est passé/],
    [endedRun('refused'), /^Vous avez refusé/],
    [endedRun('completed'), /ne peut pas être rouvert/],
    [endedRun('running'), /dans une autre page/],
    [endedRun('interrupted'), /interrompue/],
    [endedRun('failed', 'access_lost'), /une partie des informations n'est plus disponible/],
  ])('elle n’attend plus ($status) : le dit, sans rien à approuver', async (run, message) => {
    reopened(run)
    expect(await screen.findByText(message)).toHaveFocus()
    expect(screen.queryByRole('button', { name: /Approuver|Refuser/ })).not.toBeInTheDocument()
    expect(button('Lancer à nouveau')).toBeInTheDocument()
  })

  it('illisible : se réessaie ; introuvable : le dit', async () => {
    reopened(waitingRun(), {
      [READ_RUN]: [apiError(500, 'internal_error'), json(waitingRun())],
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Réessayer' }))
    expect(await screen.findByRole('heading', { name: 'Documents à approuver' })).toBeInTheDocument()
  })

  it('d’une autre personne ou inexistante : même réponse', async () => {
    reopened(waitingRun(), { [READ_RUN]: apiError(404, 'not_found') })
    expect(await screen.findByRole('alert')).toHaveTextContent("Ce workflow n'est plus disponible.")
  })

  it('un nom piégé reste du texte', async () => {
    const run = waitingRun()
    reopened({ ...run, steps: run.steps.map((step) => ({ ...step, name: HOSTILE_NAME })) })
    await screen.findByRole('heading', { name: 'Documents à approuver' })
    expect(screen.getByRole('list', { name: 'Étapes' })).toHaveTextContent('<script>')
    expect(document.querySelector('script, img, a[href]')).toBeNull()
  })
})

it('une exécution arrêtée ailleurs est dite arrêtée, pas en panne', async () => {
  show(
    { screen: 'launch', workflowId: ID },
    { [LAUNCH]: sse(RUN_STARTED + runError('run_stopped', 1)) },
  )
  await userEvent.click(await screen.findByRole('button', { name: /^Lancer/ }))
  expect(await screen.findByText(/^L'exécution est arrêtée/)).toHaveAttribute('role', 'status')
})
