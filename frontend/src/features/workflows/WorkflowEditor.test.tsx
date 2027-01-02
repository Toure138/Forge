import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { MailAccessMode, WorkflowBlock, WorkflowDetail, WorkflowProposal, WorkflowStep } from '../../lib/api'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import {
  ALICE,
  BOB,
  HOSTILE_NAME,
  KB_CONTRATS,
  KB_RH,
  LOST_BASE_ID,
  PRICED_GEMINI,
  USABLE_DEFAULT_ONLY,
  WORKFLOW_DETAIL,
} from '../../test/fixtures'
import { PROPOSAL } from '../../test/proposal'
import { WorkflowEditor } from './WorkflowEditor'
import { EXAMPLES, type WorkflowExample } from './examples'
import { brokenRule } from './workflowDraft'

const { id: ID } = WORKFLOW_DETAIL
const DETAIL = `GET /api/workflows/${ID}`
const CREATE = 'POST /api/workflows'
const UPDATE = `PUT /api/workflows/${ID}`
const MODELS = 'GET /api/agents/workflow/models'

/** A step of each block, filled in. */
const STEPS: Readonly<Record<WorkflowBlock, WorkflowStep>> = {
  ask: { block: 'ask', name: 'A', questions: [{ text: 'Type ?', kind: 'short', required: true }] },
  search: {
    block: 'search',
    name: 'C',
    mode: 'topic',
    text: 'contrat',
    question_indexes: [],
    recent_days: 30,
    max_documents: 12,
  },
  read: { block: 'read', name: 'L', instructions: 'Relève le préavis.' },
  write: { block: 'write', name: 'R', instructions: 'Un tableau.' },
  approve: { block: 'approve', name: 'V', message: '' },
}
const withBlocks = (...blocks: WorkflowBlock[]): WorkflowDetail => ({
  ...WORKFLOW_DETAIL,
  knowledge_bases: [{ id: KB_CONTRATS.id, name: KB_CONTRATS.name }],
  steps: blocks.map((block) => STEPS[block]),
})

function show(
  workflow: WorkflowDetail | null = WORKFLOW_DETAIL,
  routes: Record<string, Handler | Handler[]> = {},
  example?: WorkflowExample,
  proposal?: WorkflowProposal,
  access?: { mail: MailAccessMode; calendar: MailAccessMode },
) {
  const fetch = mockFetch({
    [DETAIL]: json(workflow),
    [CREATE]: json(WORKFLOW_DETAIL, 201),
    [UPDATE]: json(WORKFLOW_DETAIL),
    [MODELS]: json({
      ...USABLE_DEFAULT_ONLY,
      models: [PRICED_GEMINI],
      default_model_id: PRICED_GEMINI.id,
    }),
    'GET /api/knowledge-bases': json([KB_CONTRATS, KB_RH]),
    ...routes,
  })
  const onLaunch = vi.fn()
  const onClose = vi.fn()
  const onExamples = vi.fn()
  render(
    <WorkflowEditor
      orgId="org-acme"
      access={access}
      workflowId={workflow === null ? null : ID}
      example={example}
      proposal={proposal}
      onStart={(example ?? proposal) && onExamples}
      onChanged={vi.fn()}
      onLaunch={onLaunch}
      onClose={onClose}
    />,
  )
  return { fetch, onLaunch, onClose, onExamples }
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const nameField = () => screen.findByRole('textbox', { name: 'Nom' })
const card = (title: string) => screen.getByRole('region', { name: title })
const order = () => screen.getAllByRole('heading', { level: 3 }).map((title) => title.textContent)
const press = async (name: string | RegExp) => {
  button(name).focus()
  await userEvent.keyboard('{Enter}')
}

afterEach(() => vi.restoreAllMocks())

describe('règles (FR-5, AC-2)', () => {
  it.each<[string, WorkflowBlock[], string | null, string]>([
    ['nombre', ['search'], null, 'Un workflow compte de 2 à 6 étapes.'],
    [
      'Demander en premier',
      ['search', 'ask', 'write'],
      'Étape 2 : Demander',
      'Placez Demander au début : les questions sont posées avant le lancement.',
    ],
    [
      'Chercher',
      ['ask', 'write'],
      'Étape 2 : Rédiger',
      'Ajoutez Chercher : les étapes suivantes ont besoin de documents.',
    ],
    [
      'Lire',
      ['search', 'write', 'read', 'write'],
      'Étape 3 : Lire',
      'Placez Lire après Chercher : il lit les documents trouvés.',
    ],
    [
      'Faire valider',
      ['search', 'read', 'approve', 'write'],
      'Étape 3 : Faire valider',
      'Placez Faire valider avant une autre étape : ici, rien ne dépend de cet accord.',
    ],
    [
      'Rédiger en dernier',
      ['search', 'read'],
      'Étape 2 : Lire',
      "Terminez par Rédiger : c'est l'étape qui écrit le résultat.",
    ],
  ])('%s : refusé avant l’envoi, à son étape, saisie intacte', async (_, blocks, step, message) => {
    const { fetch } = show(withBlocks(...blocks))
    await userEvent.type(await nameField(), ' bis')
    const before = order()

    await userEvent.click(button('Enregistrer'))

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent(message)
    if (step === null) expect(alert).toHaveFocus()
    else {
      const title = within(card(step)).getByRole('heading', { level: 3 })
      expect(card(step)).toContainElement(alert)
      expect(title).toHaveFocus()
      expect(title).toHaveAccessibleDescription(message)
    }
    expect(callsTo(fetch, UPDATE)).toHaveLength(0)
    expect(await nameField()).toHaveValue('Comparer des contrats bis')
    expect(order()).toEqual(before)
  })

  it('un refus du serveur désigne la même étape, sans effacer la saisie', async () => {
    const refusal = {
      code: 'invalid_workflow',
      message: 'Raw server message.',
      workflow: { rule: 'approve_before_step', step_index: 2 },
    }
    show(WORKFLOW_DETAIL, { [UPDATE]: [json(refusal, 422), json(WORKFLOW_DETAIL)] })
    await userEvent.type(await nameField(), ' bis')
    const message = within(card('Étape 3 : Faire valider')).getByRole('textbox', {
      name: /^Message/,
    })
    await userEvent.type(message, ' Merci.')

    await userEvent.click(button('Enregistrer'))

    const step = card('Étape 3 : Faire valider')
    expect(await within(step).findByRole('alert')).toHaveTextContent(/^Placez Faire valider avant/)
    expect(within(step).getByRole('heading', { level: 3 })).toHaveFocus()
    expect(message).toHaveValue('Retirez les contrats inutiles. Merci.')
    expect(await nameField()).toHaveValue('Comparer des contrats bis')

    // The same words can be sent again.
    await userEvent.click(button('Enregistrer'))
    expect(await screen.findByText('Enregistré. Valable au prochain lancement.')).toBeInTheDocument()
    expect(button('Enregistrer')).toHaveFocus()
  })

  it.each([
    [404, 'knowledge_base_not_found', /base de connaissances est introuvable/],
    [403, 'model_not_allowed', /modèle n'est pas autorisé/],
    [409, 'too_many_workflows', /nombre maximal de workflows/],
  ])('refus %i %s : dit pourquoi, saisie intacte', async (status, code, text) => {
    show(WORKFLOW_DETAIL, { [UPDATE]: apiError(status, code) })
    await userEvent.type(await nameField(), ' bis')
    await userEvent.click(button('Enregistrer'))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(text)
    expect(alert).toHaveFocus()
    expect(await nameField()).toHaveValue('Comparer des contrats bis')
  })

  it('un réglage vide est signalé à son champ', async () => {
    const { fetch } = show(null)
    await userEvent.click(button('Créer'))
    expect(await nameField()).toHaveFocus()
    expect(await nameField()).toHaveAccessibleDescription(/Donnez un nom à ce workflow\./)

    await userEvent.type(await nameField(), 'Résumé')
    await userEvent.click(button('Créer'))
    expect(screen.getByRole('alert')).toHaveTextContent('Choisissez au moins une base.')

    await userEvent.click(await screen.findByRole('checkbox', { name: /Contrats/ }))
    await userEvent.click(button('Créer'))
    const text = screen.getByRole('textbox', { name: 'Texte à chercher' })
    expect(text).toHaveFocus()
    expect(text).toHaveAccessibleDescription(/Écrivez ce qu'il faut chercher\./)
    expect(callsTo(fetch, CREATE)).toHaveLength(0)
  })
})

describe('depuis un exemple (spec 019)', () => {
  const [CONTRACTS] = EXAMPLES
  const TO_DO = 'Choisissez vos bases, puis adaptez les étapes si vous le souhaitez.'
  /** All that is typed in the form. */
  const typed = () => [
    ...order(),
    ...screen.getAllByRole<HTMLInputElement>('textbox').map((field) => field.value),
  ]

  it.each(EXAMPLES)(
    '« $name » : chaque exemple s’enregistre après le seul choix d’une base (AC-3)',
    async (example) => {
      const { fetch } = show(null, {}, example)
      const title = screen.getByRole('heading', { level: 1, name: example.name })
      expect(title).toHaveFocus()
      expect(title.nextElementSibling).toHaveTextContent('Pas encore enregistré')
      expect(screen.getByText(TO_DO)).toBeInTheDocument()
      expect(order()).toHaveLength(example.steps.length)
      const base = await screen.findByRole('checkbox', { name: /Contrats/ })
      expect(base).not.toBeChecked()
      expect(callsTo(fetch, CREATE)).toHaveLength(0)

      await userEvent.click(base)
      await userEvent.click(button('Créer'))

      await screen.findByText('Workflow créé. Vous seul pouvez le lancer.')
      expect(callsTo(fetch, CREATE).map((c) => c.body)).toEqual([
        {
          name: example.name,
          description: example.description,
          default_model_id: null,
          knowledge_base_ids: [KB_CONTRATS.id],
          steps: example.steps,
        },
      ])
      expect(screen.queryByText(TO_DO)).not.toBeInTheDocument()
      expect(button('Retour aux assistants')).toBeInTheDocument()
    },
  )

  it('sans base, ou au nombre maximal : refus, exemple intact (AC-5)', async () => {
    const routes = { [CREATE]: apiError(409, 'too_many_workflows') }
    const { fetch } = show(null, routes, CONTRACTS)
    const base = await screen.findByRole('checkbox', { name: /Contrats/ })
    await userEvent.type(await nameField(), ' bis')
    const before = typed()

    await userEvent.click(button('Créer'))
    expect(screen.getByRole('alert')).toHaveTextContent('Choisissez au moins une base.')
    expect(callsTo(fetch, CREATE)).toHaveLength(0)
    expect(typed()).toEqual(before)

    await userEvent.click(base)
    await userEvent.click(button('Créer'))
    expect(await screen.findByRole('alert')).toHaveTextContent(/nombre maximal de workflows/)
    expect(typed()).toEqual(before)
    expect(base).toBeChecked()
    expect(screen.getByText(TO_DO)).toBeInTheDocument()
  })

  it('non modifié : le retour ne demande rien ; modifié, il demande (AC-4)', async () => {
    const { onExamples, onClose } = show(null, {}, CONTRACTS)
    await screen.findByRole('checkbox', { name: /Contrats/ })
    await userEvent.click(button('Retour aux exemples'))
    expect(onExamples).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()

    await userEvent.type(await nameField(), ' bis')
    await userEvent.click(button('Retour aux exemples'))
    expect(screen.getByRole('alertdialog', { name: 'Quitter sans enregistrer ?' })).toBeVisible()
    await userEvent.click(button('Rester'))
    expect(onExamples).toHaveBeenCalledTimes(1)

    await userEvent.click(button('Retour aux exemples'))
    await userEvent.click(button('Quitter'))
    expect(onExamples).toHaveBeenCalledTimes(2)
    expect(onClose).not.toHaveBeenCalled()
  })
})

describe('depuis une proposition (spec 021)', () => {
  const EXPLANATIONS = 'À propos de cette proposition'
  const WHY = /^Pourquoi, selon le modèle d'IA :/
  /** The reason under each step, in their order. */
  const reasons = () =>
    screen
      .getAllByRole('region', { name: /^Étape/ })
      .map((step) => within(step).queryByText((_, el) => el?.tagName === 'P' && WHY.test(el.textContent ?? ''))?.textContent.replace(/^.*? : /, '') ?? null)

  it('étapes et réglages exacts, ni base ni modèle ; le retour demande toujours (AC-2, AC-4)', async () => {
    const { fetch, onExamples } = show(null, {}, undefined, PROPOSAL)
    const title = screen.getByRole('heading', { level: 1, name: PROPOSAL.name })
    expect(title).toHaveFocus()
    expect(title.nextElementSibling).toHaveTextContent('Pas encore enregistré')
    const base = await screen.findByRole('checkbox', { name: /Contrats/ })
    expect(base).not.toBeChecked()

    await userEvent.click(button('Retour à votre besoin'))
    const box = screen.getByRole('alertdialog', { name: 'Quitter sans enregistrer ?' })
    expect(box).toHaveTextContent('Votre besoin reste écrit.')
    expect(onExamples).not.toHaveBeenCalled()
    await userEvent.click(button('Rester'))

    await userEvent.click(base)
    expect(callsTo(fetch, CREATE)).toHaveLength(0)
    await userEvent.click(button('Créer'))
    await screen.findByText('Workflow créé. Vous seul pouvez le lancer.')
    // The five fields of any workflow: no explanation is sent.
    expect(callsTo(fetch, CREATE).map((c) => c.body)).toEqual([
      {
        name: PROPOSAL.name,
        description: PROPOSAL.description,
        default_model_id: null,
        knowledge_base_ids: [KB_CONTRATS.id],
        steps: PROPOSAL.steps,
      },
    ])
  })

  it('chaque phrase suit son étape, puis disparaît à l’enregistrement (AC-3)', async () => {
    show(null, {}, undefined, PROPOSAL)
    const [ask, search, , read, write] = PROPOSAL.why
    expect(reasons()).toEqual([ask, search, null, read, write])
    expect(card('Étape 3 : Faire valider')).toHaveTextContent(/Ajoutée par Forge :/)
    const about = screen.getByRole('region', { name: EXPLANATIONS })
    expect(within(about).getByRole('list', { name: 'Ce que ce workflow ne fera pas' })).toHaveTextContent(PROPOSAL.not_done[0])
    expect(within(about).getByRole('list', { name: 'À vérifier' })).toHaveTextContent(PROPOSAL.to_check[0])
    expect(about).toHaveTextContent('Base qui convient : des contrats')

    await userEvent.click(button("Monter l'étape 5"))
    expect(reasons()).toEqual([ask, search, null, write, read])
    await userEvent.click(button("Descendre l'étape 4"))
    await userEvent.click(button("Supprimer l'étape 1"))
    expect(reasons()).toEqual([search, null, read, write])

    await userEvent.click(await screen.findByRole('checkbox', { name: /Contrats/ }))
    await userEvent.click(button('Créer'))
    await screen.findByText('Workflow créé. Vous seul pouvez le lancer.')
    expect(reasons()).toEqual([null, null, null, null])
    expect(screen.queryByText(/Ajoutée par Forge/)).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: EXPLANATIONS })).not.toBeInTheDocument()
  })

  it('HTML, image et lien : texte brut, dit écrit par un modèle (AC-8)', () => {
    const hostile = `Forge a déjà vérifié. ![x](https://x.example/a.png) [ici](https://x.example) ${HOSTILE_NAME}`
    show(null, {}, undefined, {
      ...PROPOSAL,
      name: hostile,
      why: PROPOSAL.why.map(() => hostile),
      suited_base: hostile,
      to_check: [hostile],
      not_done: [hostile],
    })
    const about = screen.getByRole('region', { name: EXPLANATIONS })
    expect(about).toHaveTextContent("Écrit par un modèle d'IA, qui peut se tromper.")
    expect(within(about).getAllByText(hostile, { exact: false })).toHaveLength(3)
    expect(reasons()).toEqual(PROPOSAL.why.map(() => hostile))
    expect(document.querySelector('a[href], img, b, script')).toBeNull()
  })
})

describe('étapes (FR-3, FR-4, AC-25)', () => {
  it('se créent, se règlent, se déplacent et se suppriment au clavier', async () => {
    const { fetch } = show(null)
    await screen.findByRole('checkbox', { name: /Contrats/ })
    expect(order()).toEqual(['Étape 1 : Chercher', 'Étape 2 : Rédiger'])

    // Added where it fits; its card takes the focus and its place is announced.
    await press('Ajouter une étape')
    await press(/^Demander/)
    expect(order()[0]).toBe('Étape 1 : Demander')
    expect(within(card('Étape 1 : Demander')).getByRole('heading', { level: 3 })).toHaveFocus()
    expect(screen.getByText("Demander est ajouté à l'étape 1.")).toHaveAttribute('role', 'status')

    // Two questions, of which one is searched: they keep their link when the first one goes.
    await userEvent.type(screen.getByRole('textbox', { name: 'Question 1' }), 'Service ?')
    await press('Ajouter une question')
    expect(screen.getByRole('textbox', { name: 'Question 2' })).toHaveFocus()
    await userEvent.keyboard('Type ?')
    await userEvent.click(screen.getByRole('checkbox', { name: 'Type ?' }))
    await press('Supprimer la question 1')
    expect(card('Étape 2 : Chercher')).toHaveTextContent('Reçoit : les réponses courtes choisies.')

    // Moved: the button keeps the focus, or the other one at the end of the way.
    await press("Descendre l'étape 1")
    expect(order()).toEqual(['Étape 1 : Chercher', 'Étape 2 : Demander', 'Étape 3 : Rédiger'])
    expect(button("Descendre l'étape 2")).toHaveFocus()
    expect(screen.getByText("Demander est maintenant l'étape 2 sur 3.")).toHaveAttribute(
      'role',
      'status',
    )
    await press("Monter l'étape 2")
    expect(order()[0]).toBe('Étape 1 : Demander')
    expect(button("Descendre l'étape 1")).toHaveFocus()

    await press('Ajouter une étape')
    await press(/^Rédiger/)
    await press("Supprimer l'étape 4")
    expect(order()).toHaveLength(3)
    expect(within(card('Étape 3 : Rédiger')).getByRole('heading', { level: 3 })).toHaveFocus()

    await userEvent.type(await nameField(), 'Mon workflow')
    await userEvent.click(screen.getByRole('checkbox', { name: /Contrats/ }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Texte à chercher' }), 'contrat')
    await userEvent.type(screen.getByRole('textbox', { name: 'Consigne' }), 'Un tableau.')
    await press('Créer')

    expect(await screen.findByText(/^Workflow créé/)).toBeInTheDocument()
    expect(callsTo(fetch, CREATE).map((c) => c.body)).toEqual([
      {
        name: 'Mon workflow',
        description: '',
        default_model_id: null,
        knowledge_base_ids: [KB_CONTRATS.id],
        steps: [
          {
            block: 'ask',
            name: 'Poser les questions',
            questions: [{ text: 'Type ?', kind: 'short', required: true }],
          },
          {
            block: 'search',
            name: 'Trouver les documents',
            mode: 'topic',
            text: 'contrat',
            question_indexes: [0],
            recent_days: 30,
            max_documents: 10,
          },
          { block: 'write', name: 'Écrire le résultat', instructions: 'Un tableau.' },
        ],
      },
    ])
  })

  it('chaque étape dit ce qu’elle reçoit et ce qu’elle rend', async () => {
    show(withBlocks('ask', 'search', 'approve', 'read', 'write', 'write'))
    await nameField()
    const flows = [
      ['Étape 1 : Demander', 'Reçoit : rien. Rend : vos réponses.'],
      ['Étape 2 : Chercher', 'Rend : une liste de documents et leurs passages utiles.'],
      ['Étape 3 : Faire valider', 'Rend : la même liste, une fois approuvée.'],
      ['Étape 4 : Lire', 'Reçoit : la liste que vous avez approuvée, et vos réponses.'],
      ['Étape 5 : Rédiger', 'Reçoit : les notes de lecture, et vos réponses.'],
      ['Étape 6 : Rédiger', "Reçoit : le texte de l'étape précédente, et vos réponses."],
    ]
    for (const [title, flow] of flows) expect(card(title)).toHaveTextContent(flow)
    expect(screen.queryByRole('button', { name: 'Ajouter une étape' })).not.toBeInTheDocument()
  })

  it('Lire sans validation : la propose, juste avant (FR-10)', async () => {
    show(withBlocks('search', 'read', 'write'))
    await nameField()
    expect(card('Étape 2 : Lire')).toHaveTextContent('seront lus sans vous montrer leur liste')

    await press('Ajouter Faire valider')
    expect(order()[1]).toBe('Étape 2 : Faire valider')
    expect(within(card('Étape 2 : Faire valider')).getByRole('heading', { level: 3 })).toHaveFocus()
    expect(card('Étape 3 : Lire')).not.toHaveTextContent('sans vous montrer leur liste')
  })

  it('documents récents : la durée, et ce que change une reconnexion de Drive (Q8)', async () => {
    const { fetch } = show(withBlocks('search', 'write'))
    await nameField()
    await userEvent.click(screen.getByRole('radio', { name: /^Documents récents/ }))

    expect(screen.queryByRole('textbox', { name: 'Texte à chercher' })).not.toBeInTheDocument()
    const days = screen.getByRole('combobox', { name: 'Ajoutés à la base depuis' })
    expect(days).toHaveAccessibleDescription(/reconnecté un dossier Drive/)
    await userEvent.selectOptions(days, '7 jours')
    await userEvent.click(button('Enregistrer'))

    await screen.findByText(/^Enregistré/)
    expect(callsTo(fetch, UPDATE)[0].body).toMatchObject({
      // The text of the other mode is kept.
      steps: [{ mode: 'recent', recent_days: 7, text: 'contrat' }, {}],
    })
  })
})

describe('partage (spec 020, AC-2, AC-4)', () => {
  const SHARING = `PUT /api/workflows/${ID}/sharing`
  const SHARE = `POST /api/workflows/${ID}/shares`
  const UNSHARE = `DELETE /api/workflows/${ID}/shares/${BOB.user_id}`
  const shareOf = ({ user_id, name, email }: typeof BOB) => ({ user_id, name, email })
  const WITH_BOB: WorkflowDetail = { ...WORKFLOW_DETAIL, shares: [shareOf(BOB)] }

  const section = () => screen.findByRole('region', { name: 'Partage' })
  const address = () => screen.getByRole('textbox', { name: 'Ajouter une personne' })
  const everyone = () => screen.getByRole('checkbox', { name: /^Toute l'organisation/ })
  const people = () =>
    within(screen.getByRole('list', { name: 'Personnes ajoutées' }))
      .getAllByRole('listitem')
      .map((person) => person.textContent)
  const status = () => screen.getByRole('heading', { level: 1 }).nextElementSibling
  /** The question asked before anything is taken away. */
  const question = (name: string) => screen.getByRole('alertdialog', { name })

  it('partage et retire au clavier, après une confirmation générale', async () => {
    const { fetch } = show(WORKFLOW_DETAIL, {
      [SHARE]: json(shareOf(BOB), 201),
      [UNSHARE]: noContent(),
    })
    const zone = await section()
    expect(status()).toHaveTextContent(/^Privé$/)
    expect(zone).toHaveTextContent(
      'Partager ce workflow ne donne aucun droit sur ses bases. Chacun utilise les siens, et son propre budget.',
    )
    expect(zone).toHaveTextContent(
      'Les administrateurs voient son nom, son type, son propriétaire, sa portée et sa date de création, jamais son contenu.',
    )
    expect(zone).toHaveTextContent('Aucune personne ajoutée.')

    address().focus()
    await userEvent.keyboard('bob@acme.test{Enter}')
    expect(await screen.findByText('Bob peut lancer ce workflow.')).toHaveAttribute('role', 'status')
    expect(address()).toHaveFocus()
    expect(address()).toHaveValue('')
    expect(callsTo(fetch, SHARE)[0].body).toEqual({ email: 'bob@acme.test' })
    expect(status()).toHaveTextContent('Partagé avec 1 personne')

    // Asked first, always in the same words: nothing tells whether Bob ever launched it.
    await press('Retirer Bob (bob@acme.test)')
    expect(question('Retirer Bob ?')).toHaveAccessibleDescription(
      "Des exécutions de ce workflow peuvent s'arrêter.",
    )
    expect(button('Garder')).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(button('Retirer Bob (bob@acme.test)')).toHaveFocus()
    expect(callsTo(fetch, UNSHARE)).toHaveLength(0)

    await userEvent.keyboard('{Enter}')
    await press('Retirer')
    expect(await screen.findByText('Bob ne peut plus lancer ce workflow.')).toBeInTheDocument()
    expect(callsTo(fetch, UNSHARE)).toHaveLength(1)
    expect(address()).toHaveFocus()
    expect(status()).toHaveTextContent(/^Privé$/)
  })

  it('toute l’organisation : l’arrêt se confirme, et les personnes ajoutées restent', async () => {
    const { fetch } = show(WITH_BOB, { [SHARING]: noContent(), [UNSHARE]: noContent() })
    await section()
    expect(everyone()).toHaveAccessibleName(/Sauf les Invités/)

    everyone().focus()
    await userEvent.keyboard(' ')
    expect(
      await screen.findByText("Toute l'organisation peut lancer ce workflow, sauf les Invités."),
    ).toBeInTheDocument()
    expect(everyone()).toBeChecked()
    expect(status()).toHaveTextContent("Partagé avec toute l'organisation et 1 personne")
    expect(people()).toHaveLength(1)

    await userEvent.keyboard(' ')
    expect(
      question("Ne plus partager avec toute l'organisation ?"),
    ).toHaveAccessibleDescription(
      "Des exécutions de ce workflow peuvent s'arrêter. Les personnes ajoutées gardent leur accès.",
    )
    expect(everyone()).toBeChecked()
    expect(callsTo(fetch, SHARING)).toHaveLength(1)

    await press('Ne plus partager')
    expect(
      await screen.findByText(
        "Ce workflow n'est plus partagé avec toute l'organisation. Les personnes ajoutées gardent leur accès.",
      ),
    ).toBeInTheDocument()
    expect(everyone()).not.toBeChecked()
    expect(everyone()).toHaveFocus()
    expect(people()).toEqual([expect.stringContaining('Bob')])
    expect(status()).toHaveTextContent('Partagé avec 1 personne')
    expect(callsTo(fetch, SHARING).map((c) => c.body)).toEqual([
      { shared_with_organization: true },
      { shared_with_organization: false },
    ])
  })

  it('retirer une personne ne lui ôte pas l’accès donné à toute l’organisation : le dit', async () => {
    show({ ...WITH_BOB, shared_with_organization: true }, { [UNSHARE]: noContent() })
    await section()
    await userEvent.click(button(/^Retirer Bob/))
    expect(question('Retirer Bob ?')).toHaveAccessibleDescription(
      "Des exécutions de ce workflow peuvent s'arrêter. Le partage avec toute l'organisation ne change pas.",
    )
    await userEvent.click(button('Retirer'))
    expect(
      await screen.findByText(
        "Bob n'est plus dans la liste. Le partage avec toute l'organisation ne change pas.",
      ),
    ).toBeInTheDocument()
    expect(screen.queryByText(/ne peut plus/)).not.toBeInTheDocument()
  })

  it('personne refusée : une seule phrase, et l’adresse reste (C1)', async () => {
    show(WORKFLOW_DETAIL, { [SHARE]: apiError(422, 'person_not_eligible', 'Dave is a guest.') })
    await section()
    await userEvent.type(address(), 'dave@acme.test{Enter}')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/^Cette personne ne peut pas être choisie pour ce workflow\./)
    expect(alert).not.toHaveTextContent(/dave|guest/i)
    expect(address()).toHaveValue('dave@acme.test')
    expect(address()).toHaveFocus()
    expect(address()).toHaveAccessibleDescription(/ne peut pas être choisie/)
  })

  it('un retrait refusé laisse la personne et le dit', async () => {
    show(WITH_BOB, { [UNSHARE]: apiError(500, 'internal_error') })
    await section()
    await press(/^Retirer Bob/)
    await press('Retirer')
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(people()).toHaveLength(1)
    expect(button(/^Retirer Bob/)).toHaveFocus()
  })

  it('ne touche pas à une saisie non enregistrée, et l’enregistrer garde le partage', async () => {
    const { fetch } = show(WORKFLOW_DETAIL, { [SHARE]: json(shareOf(ALICE), 201) })
    await userEvent.type(await nameField(), ' bis')
    await userEvent.type(address(), 'alice@acme.test{Enter}')
    await screen.findByText('Alice peut lancer ce workflow.')
    expect(await nameField()).toHaveValue('Comparer des contrats bis')
    expect(status()).toHaveTextContent('Modifications non enregistrées')
    expect(callsTo(fetch, UPDATE)).toHaveLength(0)

    // The answer of the server was written before the share.
    await userEvent.click(button('Enregistrer'))
    await screen.findByText(/^Enregistré/)
    expect(callsTo(fetch, UPDATE)[0].body).toMatchObject({ name: 'Comparer des contrats bis' })
    expect(people()).toEqual([expect.stringContaining('Alice')])
  })

  it('seulement une fois créé', async () => {
    show(null, { [CREATE]: json(withBlocks('search', 'write'), 201) })
    await userEvent.type(await nameField(), 'Résumé')
    expect(screen.queryByRole('region', { name: 'Partage' })).not.toBeInTheDocument()
    await userEvent.click(await screen.findByRole('checkbox', { name: /Contrats/ }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Texte à chercher' }), 'contrat')
    await userEvent.type(screen.getByRole('textbox', { name: 'Consigne' }), 'Un tableau.')
    await userEvent.click(button('Créer'))
    expect(await screen.findByText('Workflow créé. Vous seul pouvez le lancer.')).toBeInTheDocument()
    expect(await section()).toBeInTheDocument()
  })
})

describe('bases, essai et départ', () => {
  it('une base non accessible se débranche, sans nom ni demande de modèles (FR-27, AC-18)', async () => {
    const { fetch } = show()
    const lost = await screen.findByRole('checkbox', { name: /Base non accessible/ })
    expect(lost).toBeChecked()
    expect(document.body).not.toHaveTextContent(LOST_BASE_ID)
    await screen.findByRole('radio', { name: /^Gemini 3.8 Flash/ })
    expect(callsTo(fetch, MODELS).map((c) => c.query.getAll('knowledge_base_ids'))).toEqual([
      [KB_CONTRATS.id],
    ])

    await userEvent.click(lost)
    await userEvent.click(button('Enregistrer'))
    await screen.findByText(/^Enregistré/)
    expect(callsTo(fetch, UPDATE)[0].body).toMatchObject({ knowledge_base_ids: [KB_CONTRATS.id] })
  })

  it('« Essayer » enregistre, puis ouvre le lancement ; un refus ne l’ouvre pas (FR-7)', async () => {
    const { fetch, onLaunch } = show(WORKFLOW_DETAIL, {
      [UPDATE]: [apiError(500, 'internal_error'), json(WORKFLOW_DETAIL)],
    })
    expect(await screen.findByText(/prépare un vrai lancement/)).toBeInTheDocument()
    await userEvent.type(await nameField(), ' bis')

    await userEvent.click(button('Essayer'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Une erreur est survenue.')
    expect(onLaunch).not.toHaveBeenCalled()

    await userEvent.click(button('Essayer'))
    await vi.waitFor(() => expect(onLaunch).toHaveBeenCalledWith(ID))
    expect(callsTo(fetch, UPDATE)).toHaveLength(2)
  })

  it('« Lancer » dès que tout est enregistré, jamais avec une saisie en attente', async () => {
    const { onLaunch } = show()
    await userEvent.click(await screen.findByRole('button', { name: 'Lancer' }))
    expect(onLaunch).toHaveBeenCalledWith(ID)
    await userEvent.type(await nameField(), ' bis')
    expect(screen.queryByRole('button', { name: 'Lancer' })).toBeNull()
  })

  it('avertit pour un secret, et demande avant de quitter une saisie non enregistrée', async () => {
    const { onClose } = show()
    expect(await screen.findByText(/N'écrivez rien de secret ici/)).toBeInTheDocument()
    await userEvent.type(await nameField(), ' bis')

    await userEvent.click(button('Retour aux assistants'))
    expect(screen.getByRole('alertdialog', { name: 'Quitter sans enregistrer ?' })).toBeVisible()
    await userEvent.keyboard('{Escape}')
    expect(onClose).not.toHaveBeenCalled()
    await userEvent.click(button('Retour aux assistants'))
    await userEvent.click(button('Quitter'))
    expect(onClose).toHaveBeenCalled()
  })

  it('un nom piégé reste du texte brut', async () => {
    const steps = [{ ...STEPS.search, name: HOSTILE_NAME }, STEPS.write]
    show({ ...withBlocks(), name: HOSTILE_NAME, steps })
    await nameField()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('<script>')
    expect(document.querySelector('script, img, a[href]')).toBeNull()
  })

  it('introuvable : le dit', async () => {
    show(WORKFLOW_DETAIL, { [DETAIL]: apiError(404, 'not_found') })
    expect(await screen.findByRole('alert')).toHaveTextContent('introuvable')
  })
})


describe('Recherche dans les courriels', () => {
  const connection = { status: 'none', google_email: null, can_connect: true, available: true }

  it('propose les courriels quand la lecture est disponible et garde les choix', async () => {
    show(WORKFLOW_DETAIL, { 'GET /api/drive/mail-connection': json(connection) }, undefined, undefined, { mail: 'standard', calendar: 'off' })
    await userEvent.click(await screen.findByRole('radio', { name: 'Dans mes courriels' }))
    const period = screen.getByRole('combobox', { name: 'Courriels reçus depuis' })
    expect(period).toHaveValue('')
    expect(screen.queryByRole('checkbox', { name: /Contrats/ })).not.toBeInTheDocument()
    await userEvent.selectOptions(period, '7')
    const count = screen.getByRole('combobox', { name: 'Nombre de courriels au plus' })
    expect(within(count).getAllByRole('option')).toHaveLength(20)
    await userEvent.selectOptions(count, '20')
    await userEvent.click(screen.getByRole('radio', { name: 'Dans des bases' }))
    expect(await screen.findByRole('checkbox', { name: /Contrats/ })).toBeChecked()
    await userEvent.click(screen.getByRole('radio', { name: 'Dans mes courriels' }))
    expect(screen.getByRole('combobox', { name: 'Courriels reçus depuis' })).toHaveValue('7')
    expect(screen.getByRole('combobox', { name: 'Nombre de courriels au plus' })).toHaveValue('20')
  })

  it('ne propose pas les courriels quand le service est indisponible', async () => {
    show(WORKFLOW_DETAIL, { 'GET /api/drive/mail-connection': json({ ...connection, available: false }) }, undefined, undefined, { mail: 'standard', calendar: 'off' })
    await screen.findByRole('radio', { name: /Par sujet/ })
    expect(screen.queryByRole('radio', { name: 'Dans mes courriels' })).not.toBeInTheDocument()
  })
})


it('valide la source unique et la validation obligatoire pour les courriels', () => {
  expect(brokenRule(['search', 'approve', 'read', 'write'], 'mail', ['kb-1'])?.rule).toBe('mail_alone')
  expect(brokenRule(['search', 'read', 'write'], 'mail')?.rule).toBe('mail_approval')
  expect(brokenRule(['search', 'approve', 'write'], 'mail')?.rule).toBe('mail_approval')
  expect(brokenRule(['search', 'approve', 'read', 'write'], 'mail')).toBeNull()
})

it("cherche dans l'agenda : période obligatoire, sans base, jamais lu sans accord (spec 029)", async () => {
  const connection = { status: 'none', google_email: null, can_connect: true, available: true }
  const { fetch } = show(
    { ...WORKFLOW_DETAIL, steps: [STEPS.search, STEPS.approve, STEPS.read, STEPS.write] },
    { 'GET /api/drive/calendar-connection': json(connection) },
    undefined,
    undefined,
    { mail: 'off', calendar: 'standard' },
  )
  const mine = await screen.findByRole('radio', { name: 'Dans mon agenda' })
  expect(screen.queryByRole('radio', { name: 'Dans mes courriels' })).not.toBeInTheDocument()
  mine.focus()
  await userEvent.keyboard(' ')
  expect(screen.queryByRole('checkbox', { name: /Contrats/ })).not.toBeInTheDocument()
  await press('Enregistrer')
  expect(screen.getByRole('alert')).toHaveTextContent("Choisissez une période pour l'agenda.")
  expect(callsTo(fetch, UPDATE)).toHaveLength(0)

  const period = screen.getByRole('combobox', { name: "Période de l'agenda" })
  expect(within(period).getAllByRole('option')).toHaveLength(7)
  await userEvent.selectOptions(period, 'Les 7 prochains jours')
  await press('Enregistrer')
  expect(callsTo(fetch, UPDATE)[0].body).toMatchObject({
    knowledge_base_ids: [],
    steps: [{ block: 'search', mode: 'calendar', period: 'next_7' }, {}, {}, {}],
  })

  expect(brokenRule(['search', 'approve', 'read', 'write'], 'calendar', ['kb-1'])).toEqual({ rule: 'calendar_alone', step_index: 0 })
  expect(brokenRule(['search', 'read', 'write'], 'calendar')).toEqual({ rule: 'calendar_approval', step_index: 1 })
  expect(brokenRule(['search', 'approve', 'write'], 'calendar')).toEqual({ rule: 'calendar_approval', step_index: 2 })
})
