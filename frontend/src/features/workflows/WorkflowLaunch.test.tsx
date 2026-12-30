import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Owned } from '../../lib/agents'
import type { CalendarLaunch, LaunchPreview, Permission } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { controlledStream, ev } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import {
  AS_MEMBER,
  HOSTILE_NAME,
  KB_CONTRATS,
  LAUNCH_PREVIEW,
  LOST_BASE_ID,
  PRICED_GEMINI,
  QWEN_MODEL,
  RECEIVED_WORKFLOW,
  USABLE_DEFAULT_ONLY,
  WORKFLOW,
  WORKFLOW_DETAIL,
} from '../../test/fixtures'
import { WorkflowScreen } from './WorkflowScreen'

const { id: ID } = WORKFLOW_DETAIL
const PREVIEW = `GET /api/workflows/${ID}/launch`
const LAUNCH = `POST /api/workflows/${ID}/runs`
const MODELS = `GET /api/workflows/${ID}/models`
const OTHER = { ...PRICED_GEMINI, id: 'google_genai:gemini-3.8-pro', display_name: 'Gemini 3.8 Pro' }

const preview = (changes: Partial<LaunchPreview> = {}): Handler =>
  json({ ...LAUNCH_PREVIEW, ...changes })
/** The screen with `OTHER`: more expensive, with its own fingerprint. */
const WITH_OTHER: Partial<LaunchPreview> = {
  model: { id: OTHER.id, display_name: OTHER.display_name, provider: OTHER.provider },
  max_cost_usd: 4.5,
  fingerprint: 'b'.repeat(64),
}
const STARTED = ev('metadata', {
  run_id: 'run-1',
  steps: LAUNCH_PREVIEW.steps,
  model: LAUNCH_PREVIEW.model,
})

function show(
  routes: Record<string, Handler | Handler[]> = {},
  permissions: readonly Permission[] = AS_MEMBER.permissions,
  owner: Owned = WORKFLOW,
) {
  const fetch = mockFetch({
    [PREVIEW]: preview(),
    [MODELS]: json({ ...USABLE_DEFAULT_ONLY, models: [PRICED_GEMINI, OTHER] }),
    ...routes,
  })
  const { unmount } = render(
    <WorkflowScreen
      organization={{ ...AS_MEMBER, permissions: [...permissions] }}
      initial={{ screen: 'launch', workflowId: ID, owner }}
      onChanged={vi.fn()}
      onClose={vi.fn()}
    />,
  )
  return { fetch, unmount }
}

/** The amounts are written with no-break spaces. */
const text = (element: HTMLElement) => (element.textContent ?? '').replace(/\s/g, ' ')
const launchButton = () => screen.findByRole('button', { name: /^Lancer/ })
const type = () => screen.findByRole('textbox', { name: 'Type de contrat' })
const points = () => screen.getByRole('textbox', { name: /^Points à comparer/ })
const model = () => screen.getByRole('combobox', { name: 'Modèle' })
const fill = async () => {
  await userEvent.type(await type(), 'nettoyage')
  await userEvent.type(points(), 'le préavis')
}
const expectAnswersKept = async () => {
  expect(await type()).toHaveValue('nettoyage')
  expect(points()).toHaveValue('le préavis')
}

afterEach(() => vi.restoreAllMocks())

describe('avant le lancement (FR-9, FR-10, AC-5)', () => {
  it('montre les étapes, les bases, les documents, le modèle et le coût, sans rien lancer', async () => {
    const { fetch } = show()
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent(/^Lancer/)
    const steps = within(await screen.findByRole('list', { name: 'Étapes' })).getAllByRole('listitem')
    expect(steps.map((step) => step.textContent)).toEqual([
      '1.Demander : Que voulez-vous comparer ?',
      '2.Chercher : Trouver les contrats',
      '3.Faire valider : Vérifier la liste',
      '4.Lire : Lire chaque contrat',
      '5.Rédiger : Tableau des différences',
    ])
    const recap = screen.getByRole('region', { name: 'Ce qui sera fait' })
    expect(recap).toHaveTextContent('Contrats')
    expect(recap).toHaveTextContent("Vous n'avez pas accès à 1 des 2 bases de ce workflow.")
    expect(recap).toHaveTextContent('12 documents au plus')
    expect(model()).toHaveDisplayValue('Gemini 3.8 Flash · Google')
    expect(model()).toHaveAccessibleDescription('Le texte des documents sera envoyé à Google.')
    expect(text(await launchButton())).toBe('Lancer (2,08 $ au plus)')
    expect(document.body).not.toHaveTextContent(/sans vous montrer leur liste/)
    expect(document.body).not.toHaveTextContent(LOST_BASE_ID)

    // The server alone knows which bases I can read (spec 020, R7).
    expect(callsTo(fetch, MODELS).map((c) => [...c.query.keys()])).toEqual([[]])
    expect(callsTo(fetch, LAUNCH)).toHaveLength(0)
  })

  it('Lire sans validation, et Drive non connecté : le dit avant l’accord', async () => {
    show({
      [PREVIEW]: preview({ reads_without_approval: true, drive_notice: 'drive_not_connected' }),
    })
    expect(await screen.findByText(/seront lus sans vous montrer leur liste/)).toBeInTheDocument()
    expect(screen.getByText(/Drive/)).toHaveAttribute('role', 'status')
  })

  it('aucun bouton « Répondre avec un tableau » : la forme est celle de l’auteur (spec 027, AC-8)', async () => {
    show()
    await launchButton()
    expect(screen.queryByRole('button', { name: /avec un tableau/ })).not.toBeInTheDocument()
  })

  it('un texte piégé reste du texte', async () => {
    show({
      [PREVIEW]: preview({
        name: HOSTILE_NAME,
        steps: [{ block: 'search', name: HOSTILE_NAME }],
        questions: [{ text: HOSTILE_NAME, kind: 'short', required: true }],
        knowledge_bases: [{ id: KB_CONTRATS.id, name: HOSTILE_NAME }],
      }),
    })
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Lancer')
    await launchButton()
    expect(document.querySelector('script, img, a[href]')).toBeNull()
  })
})

describe('refus avant l’affichage', () => {
  it.each([
    ['no_readable_knowledge_base', 409, /aucune des bases de ce workflow/],
    ['not_found', 404, "Ce workflow n'est plus disponible."],
  ])('%s : parle du workflow, sans lancement possible', async (code, status, message) => {
    show({ [PREVIEW]: apiError(status, code) })
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(message)
    expect(alert).not.toHaveTextContent('conversation')
    expect(screen.queryByRole('button', { name: /^Lancer/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Modifier le workflow' })).toBeInTheDocument()
  })

  it('modèles illisibles : le dit, au lieu de « Aucun modèle à proposer »', async () => {
    show({
      [PREVIEW]: apiError(409, 'agent_default_model_unavailable'),
      [MODELS]: apiError(500, 'internal_error'),
    })
    expect(await screen.findByText(messageFor('internal_error'))).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('Aucun modèle à proposer')
  })

  it.each<[string, Owned]>([
    ['son propriétaire', WORKFLOW],
    ['une personne qui l’a reçu (spec 020, R7)', RECEIVED_WORKFLOW],
  ])('modèle par défaut inutilisable : %s en choisit un, jamais Forge (FR-13)', async (_, owner) => {
    const stream = controlledStream()
    const { fetch } = show(
      {
        [PREVIEW]: [
          apiError(409, 'agent_default_model_unavailable'),
          preview({ ...WITH_OTHER, questions: [] }),
        ],
        // The only one left is not chosen for the person either.
        [MODELS]: json({ ...USABLE_DEFAULT_ONLY, models: [OTHER], default_model_id: null }),
        [LAUNCH]: stream.handler,
      },
      undefined,
      owner,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Le modèle par défaut de ce workflow n'est pas utilisable. Choisissez un autre modèle.",
    )
    expect(await screen.findByRole('combobox', { name: 'Modèle' })).toHaveDisplayValue(
      'Choisissez un modèle',
    )
    expect(callsTo(fetch, PREVIEW)).toHaveLength(1)

    await userEvent.selectOptions(model(), OTHER.id)
    expect(text(await launchButton())).toBe('Lancer (4,50 $ au plus)')
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus()
    expect(callsTo(fetch, PREVIEW)[1].query.get('model_id')).toBe(OTHER.id)

    await userEvent.click(await launchButton())
    stream.push(STARTED)
    expect(await screen.findByRole('region', { name: 'Exécution en cours' })).toBeInTheDocument()
    expect(callsTo(fetch, LAUNCH).map((c) => c.body)).toEqual([
      { model_id: OTHER.id, fingerprint: WITH_OTHER.fingerprint, answers: [] },
    ])
    // Read by its owner only.
    expect(callsTo(fetch, `GET /api/workflows/${ID}`)).toHaveLength(0)
  })
})

describe('un workflow reçu (spec 020, FR-8)', () => {
  const NONE = "Vous n'avez accès à aucune des bases de ce workflow."
  const refused = { [PREVIEW]: apiError(409, 'no_readable_knowledge_base') }

  it.each<[string, Owned, string]>([
    ['son propriétaire', WORKFLOW, "Demandez un accès, ou choisissez d'autres bases dans le workflow."],
    [
      'une personne qui l’a reçu',
      RECEIVED_WORKFLOW,
      'Contactez Carole, propriétaire du workflow, pour demander un accès.',
    ],
    [
      'une personne qui l’a reçu, sans propriétaire',
      { is_owner: false, owner_name: null },
      "Ce workflow n'a plus de propriétaire. Contactez un administrateur de votre organisation pour demander un accès.",
    ],
  ])('aucune base accessible, lu par %s', async (_, owner, advice) => {
    show(refused, undefined, owner)
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toBe(`${NONE} ${advice}`)
    expect(screen.queryAllByRole('button', { name: 'Modifier le workflow' })).toHaveLength(
      owner.is_owner ? 1 : 0,
    )
  })

  it('accès perdu au moment de lancer : le même message', async () => {
    show({ [LAUNCH]: apiError(409, 'no_readable_knowledge_base') }, undefined, RECEIVED_WORKFLOW)
    await fill()
    await userEvent.click(await launchButton())
    expect(await screen.findByRole('alert')).toHaveTextContent(`${NONE} Contactez Carole,`)
  })

  it('ne propose rien que son propriétaire seul peut faire', async () => {
    show({ [PREVIEW]: preview({ reads_without_approval: true }) }, undefined, RECEIVED_WORKFLOW)
    expect(await screen.findByText(/seront lus sans vous montrer leur liste/)).not.toHaveTextContent(
      'ajoutez Faire valider',
    )
    expect(screen.queryByRole('button', { name: 'Modifier le workflow' })).not.toBeInTheDocument()
  })
})

describe('réponses et modèle', () => {
  it('une réponse obligatoire vide est désignée avant l’envoi (FR-7)', async () => {
    const { fetch } = show()
    await userEvent.type(await type(), '   ')
    await userEvent.click(await launchButton())

    expect(screen.getByRole('alert')).toHaveTextContent('Répondez à cette question.')
    expect(await type()).toHaveFocus()
    expect(await type()).toHaveAccessibleDescription('Répondez à cette question.')
    expect(callsTo(fetch, LAUNCH)).toHaveLength(0)

    await userEvent.type(await type(), 'nettoyage')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('un autre modèle recalcule le coût ; l’accord porte sur le nouvel écran (FR-12)', async () => {
    let answer: (response: Response) => void = () => {}
    const { fetch } = show({
      [PREVIEW]: [
        preview(),
        () => new Promise<Response>((resolve) => (answer = resolve)),
      ],
      [LAUNCH]: apiError(409, 'run_in_progress'),
    })
    await fill()
    await screen.findByRole('option', { name: /Gemini 3.8 Pro/ })
    await userEvent.selectOptions(model(), OTHER.id)

    // Until then, nothing can be agreed to: neither the old amount nor the old fingerprint.
    const calculating = screen.getByText('Calcul du coût maximal avec ce modèle…')
    expect(calculating).toHaveAttribute('role', 'status')
    expect(await launchButton()).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(await launchButton())
    expect(callsTo(fetch, LAUNCH)).toHaveLength(0)

    answer(new Response(JSON.stringify({ ...LAUNCH_PREVIEW, ...WITH_OTHER })))
    await waitFor(async () => expect(text(await launchButton())).toBe('Lancer (4,50 $ au plus)'))
    await expectAnswersKept()
    await userEvent.click(await launchButton())
    expect(callsTo(fetch, LAUNCH)[0].body).toEqual({
      model_id: OTHER.id,
      fingerprint: WITH_OTHER.fingerprint,
      answers: ['nettoyage', 'le préavis'],
    })
  })

  it('un modèle refusé : l’écran reste celui du modèle d’avant, et le dit', async () => {
    show({ [PREVIEW]: [preview(), apiError(403, 'model_not_allowed')] })
    await fill()
    await screen.findByRole('option', { name: /Gemini 3.8 Pro/ })
    await userEvent.selectOptions(model(), OTHER.id)

    expect(await screen.findByRole('alert')).toHaveTextContent("Ce modèle n'est pas autorisé")
    expect(model()).toHaveValue(PRICED_GEMINI.id)
    expect(text(await launchButton())).toBe('Lancer (2,08 $ au plus)')
    await expectAnswersKept()
  })
})

describe('lancement refusé : les réponses restent (AC-7)', () => {
  it('launch_changed : le nouvel écran, puis un accord avec sa seule empreinte', async () => {
    const { fetch } = show({
      [PREVIEW]: [
        preview(),
        // The questions changed places, with one more.
        preview({
          max_cost_usd: 3,
          fingerprint: 'c'.repeat(64),
          questions: [
            { text: 'Service', kind: 'short', required: false },
            ...LAUNCH_PREVIEW.questions,
          ],
        }),
      ],
      [LAUNCH]: [apiError(409, 'launch_changed'), apiError(409, 'run_in_progress')],
    })
    await fill()
    await userEvent.click(await launchButton())

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(
      'Le workflow, ses bases ou son coût ont changé. Vérifiez avant de lancer.',
    )
    expect(alert).toHaveFocus()
    expect(text(await launchButton())).toBe('Lancer (3,00 $ au plus)')
    await expectAnswersKept()
    expect(screen.getByRole('textbox', { name: /^Service/ })).toHaveValue('')
    // Nothing is launched again without a new agreement.
    expect(callsTo(fetch, LAUNCH)).toHaveLength(1)

    await userEvent.click(await launchButton())
    expect(callsTo(fetch, LAUNCH).map((c) => c.body)).toEqual([
      {
        model_id: PRICED_GEMINI.id,
        fingerprint: LAUNCH_PREVIEW.fingerprint,
        answers: ['nettoyage', 'le préavis'],
      },
      {
        model_id: PRICED_GEMINI.id,
        fingerprint: 'c'.repeat(64),
        answers: ['', 'nettoyage', 'le préavis'],
      },
    ])
  })

  it('launch_changed : une réponse suit sa question reformulée, et une trop longue est refusée ici', async () => {
    const { fetch } = show({
      [PREVIEW]: [
        preview(),
        preview({
          fingerprint: 'c'.repeat(64),
          questions: [
            { text: 'Sorte de contrat', kind: 'short', required: true },
            { text: 'Points à comparer', kind: 'short', required: false },
          ],
        }),
      ],
      [LAUNCH]: [apiError(409, 'launch_changed'), apiError(409, 'run_in_progress')],
    })
    await userEvent.type(await type(), 'nettoyage')
    await userEvent.click(points())
    await userEvent.paste('x'.repeat(201))
    await userEvent.click(await launchButton())

    // Neither is lost: by its place for the first, whole for the second.
    expect(await screen.findByRole('textbox', { name: 'Sorte de contrat' })).toHaveValue('nettoyage')
    expect(points()).toHaveValue('x'.repeat(201))

    await userEvent.click(await launchButton())
    expect(points()).toHaveFocus()
    expect(points()).toHaveAccessibleDescription('Raccourcissez votre réponse.')
    expect(callsTo(fetch, LAUNCH)).toHaveLength(1)

    await userEvent.type(points(), '{Backspace}')
    await userEvent.click(await launchButton())
    expect(callsTo(fetch, LAUNCH)[1].body).toMatchObject({
      answers: ['nettoyage', 'x'.repeat(200)],
    })
  })

  it('nouvel écran illisible : l’ancienne empreinte n’est jamais renvoyée', async () => {
    const { fetch } = show({
      [PREVIEW]: [preview(), apiError(500, 'internal_error'), preview({ max_cost_usd: 3 })],
      [LAUNCH]: apiError(409, 'launch_changed'),
    })
    await fill()
    await userEvent.click(await launchButton())
    await userEvent.click(await screen.findByRole('button', { name: 'Actualiser' }))

    expect(text(await launchButton())).toBe('Lancer (3,00 $ au plus)')
    expect(screen.getByRole('alert')).toHaveTextContent('Vérifiez avant de lancer.')
    expect(callsTo(fetch, LAUNCH)).toHaveLength(1)
    await expectAnswersKept()
  })

  it.each<[string, readonly Permission[], string]>([
    ['sans le droit', ['workflows:use'], 'Contactez un administrateur.'],
    [
      'avec le droit de changer les limites',
      ['workflows:use', 'spending:manage'],
      "Vous pouvez changer cette limite dans l'onglet « Dépenses ».",
    ],
  ])('budget insuffisant, %s', async (_, permissions, advice) => {
    const refused = {
      code: 'spending_limit_reached',
      message: 'Raw server message.',
      spending: {
        limit: 'person',
        renews_on: '2027-01-01',
        free_model_available: false,
        needed_usd: 2.074321,
        available_usd: 1.2,
      },
    }
    show({ [LAUNCH]: json(refused, 409) }, permissions)
    await fill()
    await userEvent.click(await launchButton())

    const alert = await screen.findByRole('alert')
    expect(text(alert)).toBe(
      `Cette exécution peut coûter 2,08 $ au plus, et il vous reste 1,20 $ ce mois-ci. Votre limite se renouvelle le 1er janvier. ${advice}`,
    )
    expect(alert).toHaveFocus()
    await expectAnswersKept()
    expect(await launchButton()).toHaveAttribute('aria-disabled', 'false')
  })

  it.each([
    ['run_in_progress', 409, /déjà en cours/],
    ['too_many_waiting_runs', 409, /^Trois exécutions attendent/],
    ['no_readable_knowledge_base', 409, /aucune des bases de ce workflow/],
    ['invalid_answers', 422, /Une réponse manque/],
    ['answers_too_long', 422, /trop longues/],
  ])('%s', async (code, status, message) => {
    show({ [LAUNCH]: apiError(status, code) })
    await fill()
    await userEvent.click(await launchButton())
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    await expectAnswersKept()
  })
})

describe('après l’accord', () => {
  it('l’exécution prend la place de l’écran, et s’arrête si on le quitte', async () => {
    const stream = controlledStream()
    const { fetch, unmount } = show({ [LAUNCH]: stream.handler })
    await fill()
    await userEvent.dblClick(await launchButton())
    stream.push(STARTED + ev('step', { step_index: 1, block: 'search' }))

    const progress = await screen.findByRole('region', { name: 'Exécution en cours' })
    expect(progress).toHaveTextContent('Chercher : Trouver les contrats')
    expect(callsTo(fetch, LAUNCH)).toHaveLength(1)
    unmount()
    expect(callsTo(fetch, LAUNCH)[0].signal?.aborted).toBe(true)
  })

  it('un modèle local : dit que le texte reste sur la plateforme', async () => {
    show({
      [PREVIEW]: preview({
        model: { id: QWEN_MODEL.id, display_name: QWEN_MODEL.display_name, provider: 'ollama' },
      }),
    })
    await launchButton()
    expect(model()).toHaveAccessibleDescription(/restera sur l'infrastructure/)
  })
})


it('présente la recherche de courriels et interdit le lancement sans autorisation', async () => {
  const { fetch } = show({ [PREVIEW]: preview({
    knowledge_bases: [], total_knowledge_bases: 0, drive_notice: null,
    mail: { days: 7, words: 'contrat', question_indexes: [0], max_emails: 12, level: 'confidential', authorization: 'none' },
  }) })
  expect(await screen.findByRole('heading', { name: 'Vos courriels' })).toBeInTheDocument()
  expect(screen.getByText('Mots à chercher : contrat')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Autoriser la lecture de mes courriels' })).toBeInTheDocument()
  expect(await launchButton()).toHaveAttribute('aria-disabled', 'true')
  expect(callsTo(fetch, LAUNCH)).toHaveLength(0)
})


it('reprend le lancement après autorisation Gmail avec les réponses intactes', async () => {
  const mail = { days: 7, words: 'contrat', question_indexes: [0], max_emails: 12, level: 'standard', authorization: 'none' } as const
  const base = { knowledge_bases: [], total_knowledge_bases: 0, drive_notice: null }
  show({
    [PREVIEW]: [preview({ ...base, mail: { ...mail, question_indexes: [0] } }), preview({ ...base, mail: { ...mail, question_indexes: [0], authorization: 'active' } })],
    'POST /api/drive/mail-authorizations': noContent(),
    'GET /api/drive/mail-connection': json({ status: 'active', google_email: 'test@example.test', available: true, can_connect: true }),
  })
  vi.spyOn(window, 'open').mockReturnValue({} as Window)
  await fill()
  await userEvent.click(screen.getByRole('button', { name: 'Autoriser la lecture de mes courriels' }))
  await waitFor(async () => expect(await launchButton()).toHaveAttribute('aria-disabled', 'false'), { timeout: 5000 })
  await expectAnswersKept()
})

it("présente la recherche dans l'agenda, et reprend après l'autorisation (spec 029)", async () => {
  const calendar: CalendarLaunch = { period: 'next_7', words: '', question_indexes: [], max_events: 12, level: 'standard', authorization: 'none' }
  const base = { knowledge_bases: [], total_knowledge_bases: 0, drive_notice: null }
  show({
    [PREVIEW]: [preview({ ...base, calendar }), preview({ ...base, calendar: { ...calendar, authorization: 'active' } })],
    'POST /api/drive/calendar-authorizations': noContent(),
    'GET /api/drive/calendar-connection': json({ status: 'active', google_email: 'test@example.test', available: true, can_connect: true }),
  })
  const popup = vi.spyOn(window, 'open').mockReturnValue({} as Window)
  expect(await screen.findByRole('heading', { name: 'Votre agenda' })).toBeInTheDocument()
  expect(screen.getByText("Les 7 prochains jours. Jusqu'à 12 événements.")).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'Bases' })).not.toBeInTheDocument()
  expect(await launchButton()).toHaveAttribute('aria-disabled', 'true')
  await userEvent.click(screen.getByRole('button', { name: 'Autoriser la lecture de mon agenda' }))
  await waitFor(async () => expect(await launchButton()).toHaveAttribute('aria-disabled', 'false'), { timeout: 5000 })
  expect(popup.mock.calls[0][0]).toBe('/api/drive/calendar-authorize')
})
