import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { WorkflowRun } from '../../lib/api'
import { controlledStream } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, jsonResponse, mockFetch, sse } from '../../test/fetch'
import {
  AS_MEMBER,
  HOSTILE_NAME,
  LAUNCH_PREVIEW,
  PRICED_GEMINI,
  USABLE_DEFAULT_ONLY,
  WORKFLOW,
} from '../../test/fixtures'
import {
  APPROVE_RUN,
  LIST_APPROVAL,
  READ_RUN,
  REFUSE_RUN,
  RUN,
  RUN_STARTED,
  STOP_RUN,
  TEXT_APPROVAL,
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
    [`GET /api/workflows/${ID}/models`]: json({ ...USABLE_DEFAULT_ONLY, models: [PRICED_GEMINI] }),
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
  const shown = show({ screen: 'launch', workflowId: ID, owner: WORKFLOW }, { [LAUNCH]: stream.handler, ...routes })
  await userEvent.click(await screen.findByRole('button', { name: /^Lancer/ }))
  stream.push(RUN_STARTED)
  const progress = await screen.findByRole('region', { name: 'Exécution en cours' })
  return { ...shown, stream, progress }
}
const reopened = (run: WorkflowRun, routes: Record<string, Handler | Handler[]> = {}) =>
  show(
    { screen: 'run', workflowId: ID, owner: WORKFLOW, name: NAME, runId: RUN },
    { [READ_RUN]: json(run), ...routes },
  )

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

  it('un flux fermé avant de nommer l’exécution : rien à relire, l’échec est dit', async () => {
    show({ screen: 'launch', workflowId: ID, owner: WORKFLOW }, { [LAUNCH]: sse('') })
    await userEvent.click(await screen.findByRole('button', { name: /^Lancer/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent("L'exécution a rencontré une erreur.")
  })
})

describe('flux coupé (spec 020, FR-22, AC-21)', () => {
  type Stream = ReturnType<typeof controlledStream>
  const noRelaunch = () => {
    expect(screen.queryByRole('button', { name: 'Lancer à nouveau' })).not.toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/relancez/i)
  }

  it.each([
    ['coupé', (stream: Stream) => stream.cut()],
    ['fermé sans fin', (stream: Stream) => stream.end()],
  ])('flux %s : l’exécution est relue avant toute annonce', async (_, lose) => {
    let answer: (response: Response) => void = () => {}
    const { fetch, stream } = await launched({
      [READ_RUN]: () => new Promise<Response>((resolve) => (answer = resolve)),
    })
    lose(stream)

    const checking = await screen.findByText("Vérification de l'exécution…")
    expect(checking).toHaveFocus()
    expect(checking).toHaveAttribute('role', 'status')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    noRelaunch()

    answer(jsonResponse(waitingRun()))
    expect(await screen.findByRole('heading', { name: 'Documents à approuver' })).toHaveFocus()
    expect(labels()[2]).toBe('attend votre accord')
    noRelaunch()
    expect(callsTo(fetch, LAUNCH)).toHaveLength(1)
  })

  it.each([
    [endedRun('stopped'), /^L'exécution est arrêtée/],
    [endedRun('completed'), /déjà terminée/],
    [endedRun('failed', 'model_unavailable'), /a échoué/],
  ])('elle est finie ($status) : le dit', async (run, message) => {
    const { stream } = await launched({ [READ_RUN]: json(run) })
    stream.cut()
    expect(await screen.findByText(message)).toHaveFocus()
    expect(screen.queryByText(/Le serveur est injoignable/)).not.toBeInTheDocument()
  })

  it('relecture impossible : « Réessayer » relit, sans jamais inviter à relancer', async () => {
    const unreachable: Handler = () => Promise.reject(new TypeError('network error'))
    const { fetch, stream } = await launched({
      [READ_RUN]: [unreachable, apiError(500, 'agent_error'), json(waitingRun())],
    })
    stream.cut()

    const lost = await screen.findByText(/^Le serveur est injoignable/)
    expect(lost).toHaveAttribute('role', 'alert')
    expect(lost).toHaveFocus()
    noRelaunch()

    await userEvent.click(button('Réessayer'))
    await waitFor(() => expect(callsTo(fetch, READ_RUN)).toHaveLength(2))
    // This code usually says to launch again.
    expect(await screen.findByRole('alert')).toHaveFocus()
    expect(screen.getByRole('alert')).not.toHaveTextContent(/injoignable/)
    noRelaunch()

    await userEvent.click(button('Réessayer'))
    expect(await screen.findByRole('heading', { name: 'Documents à approuver' })).toHaveFocus()
    expect(callsTo(fetch, LAUNCH)).toHaveLength(1)
  })

  it('encore au travail : le dit, et « Réessayer » relit jusqu’à sa fin', async () => {
    const { fetch, stream } = await launched({
      [READ_RUN]: [
        json(endedRun('running')),
        apiError(500, 'internal_error'),
        json(endedRun('running')),
        json(endedRun('stopped')),
      ],
    })
    const said =
      "La connexion a été coupée et l'exécution n'est pas encore terminée. Réessayez dans un instant."
    stream.cut()

    const unfinished = await screen.findByText(said)
    expect(unfinished).toHaveFocus()
    expect(unfinished).toHaveAttribute('role', 'status')
    expect(labels()[2]).toBe('en cours')
    expect(document.body).not.toHaveTextContent(/dans une autre page/)
    noRelaunch()

    // The cut is still known after a reading that failed.
    await userEvent.click(button('Réessayer'))
    expect(await screen.findByRole('alert')).toHaveFocus()
    await userEvent.click(button('Réessayer'))
    expect(await screen.findByText(said)).toHaveFocus()
    noRelaunch()
    expect(callsTo(fetch, READ_RUN)).toHaveLength(3)

    await userEvent.click(button('Réessayer'))
    expect(await screen.findByText(/^L'exécution est arrêtée/)).toHaveFocus()
    expect(callsTo(fetch, LAUNCH)).toHaveLength(1)
  })

  it('après un accord : relue aussi, même coupée avant le premier événement', async () => {
    const approved = controlledStream()
    let answer: (response: Response) => void = () => {}
    const { fetch } = reopened(waitingRun(), {
      [READ_RUN]: [
        json(waitingRun()),
        () => new Promise<Response>((resolve) => (answer = resolve)),
      ],
      [APPROVE_RUN]: approved.handler,
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Approuver' }))
    approved.cut()
    expect(await screen.findByText("Vérification de l'exécution…")).toHaveFocus()
    answer(jsonResponse(waitingRun(TEXT_APPROVAL)))
    expect(await screen.findByRole('heading', { name: 'Texte à approuver' })).toHaveFocus()
    noRelaunch()
    expect(callsTo(fetch, APPROVE_RUN)).toHaveLength(1)
  })

  it.each([
    [{ ...LIST_APPROVAL, documents: [] }, 'Documents à approuver', /La liste ne peut pas être/],
    [{ ...TEXT_APPROVAL, text: null, citations: [] }, 'Texte à approuver', /Le texte ne peut pas être/],
  ])('une validation reçue sans contenu ($kind) reste une validation', async (empty, title, said) => {
    const { fetch, stream } = await launched({
      [READ_RUN]: json(waitingRun(empty.kind === 'text' ? TEXT_APPROVAL : LIST_APPROVAL)),
    })
    act(() => stream.push(approvalEvent(empty)))
    expect(await screen.findByRole('heading', { name: title })).toHaveFocus()
    expect(screen.getByText(said)).toHaveAttribute('role', 'status')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approuver' })).not.toBeInTheDocument()
    noRelaunch()

    await userEvent.click(button('Réessayer'))
    expect(await screen.findByRole('button', { name: 'Approuver' })).toBeInTheDocument()
    expect(callsTo(fetch, LAUNCH)).toHaveLength(1)
  })
})

describe('quitter (FR-15, H4)', () => {
  it('au travail : prévient avant de fermer la page, et demande avant de revenir', async () => {
    const { fetch, onClose, unmount } = await launched()
    await waitFor(() => expect(closingIsWarned()).toBe(true))

    await userEvent.click(button('Retour aux assistants'))
    const dialog = screen.getByRole('alertdialog', { name: "Quitter et arrêter l'exécution ?" })
    expect(dialog).toHaveAccessibleDescription(/L'exécution sera arrêtée/)
    expect(within(dialog).getByRole('button', { name: 'Rester' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(onClose).not.toHaveBeenCalled()

    await userEvent.click(button('Retour aux assistants'))
    await userEvent.click(button('Arrêter et quitter'))
    expect(onClose).toHaveBeenCalled()
    unmount()
    expect(callsTo(fetch, LAUNCH)[0].signal?.aborted).toBe(true)
  })

  it('en attente : la question tombe, et rien ne retient plus la personne', async () => {
    const { onClose, stream } = await launched()
    await userEvent.click(button('Retour aux assistants'))
    act(() => stream.push(approvalEvent()))

    expect(await screen.findByRole('heading', { name: 'Documents à approuver' })).toHaveFocus()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await waitFor(() => expect(closingIsWarned()).toBe(false))
    await userEvent.click(button('Retour aux assistants'))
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

  it('au travail après une relecture : c’est une autre page, pas une coupure', async () => {
    reopened(waitingRun(), {
      [READ_RUN]: [apiError(500, 'internal_error'), json(endedRun('running'))],
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Réessayer' }))
    expect(await screen.findByText(/dans une autre page/)).toHaveFocus()
    expect(screen.queryByText(/connexion a été coupée/)).not.toBeInTheDocument()
  })

  it('un nom piégé reste du texte', async () => {
    const run = waitingRun()
    reopened({ ...run, steps: run.steps.map((step) => ({ ...step, name: HOSTILE_NAME })) })
    await screen.findByRole('heading', { name: 'Documents à approuver' })
    expect(screen.getByRole('list', { name: 'Étapes' })).toHaveTextContent('<script>')
    expect(document.querySelector('script, img, a[href]')).toBeNull()
  })
})

describe('arrêtée sans la personne (spec 020, FR-12, AC-11)', () => {
  const gone = apiError(404, 'not_found')
  /** Taken back, deleted or given to someone else: the server tells no cause, nor does the screen. */
  const expectTheMessage = async () => {
    const said = await screen.findByText(/^Cette exécution s'est arrêtée/)
    expect(said.textContent).toBe(
      "Cette exécution s'est arrêtée avant la fin. Aucun texte n'est gardé, et ce qui n'a pas été dépensé vous est rendu.",
    )
    expect(said).toHaveAttribute('role', 'status')
    expect(said).toHaveFocus()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: /à approuver$/ })).not.toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/partag|supprim|retir|propriétaire|disponible/i)
  }

  it('au travail : dit par son flux', async () => {
    const { stream } = await launched()
    act(() => stream.push(reading(2, 12) + runError('run_stopped', 3)))
    await expectTheMessage()
    expect(labels()).toEqual(['terminée', 'terminée', 'terminée', 'arrêtée', 'à venir'])
  })

  it('au travail, le flux coupé : dit par la relecture', async () => {
    const { stream } = await launched({ [READ_RUN]: gone })
    stream.cut()
    await expectTheMessage()
  })

  it('en attente, rouverte depuis la liste', async () => {
    reopened(waitingRun(), { [READ_RUN]: gone })
    await expectTheMessage()
  })

  it.each([
    ['Approuver', APPROVE_RUN],
    ['Refuser', REFUSE_RUN],
  ])('en attente, à l’écran : « %s » arrive trop tard', async (answer, route) => {
    reopened(waitingRun(), { [route]: gone })
    await userEvent.click(await screen.findByRole('button', { name: answer }))
    await expectTheMessage()
  })

  it('pendant mon « Arrêter » : c’est mon arrêt', async () => {
    const { stream, progress } = await launched({ [STOP_RUN]: () => new Promise<Response>(() => {}) })
    await userEvent.click(within(progress).getByRole('button', { name: 'Arrêter' }))
    act(() => stream.push(runError('run_stopped', 1)))
    expect(await screen.findByText(/^L'exécution est arrêtée/)).toHaveAttribute('role', 'status')
  })
})
