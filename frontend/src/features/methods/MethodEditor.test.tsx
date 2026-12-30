import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { MethodTexts } from '../../lib/api'
import { METHOD_RULE_MESSAGES } from '../../lib/errors'
import {
  type Handler,
  apiError,
  callsTo,
  json,
  jsonResponse,
  mockFetch,
  noContent,
} from '../../test/fetch'
import { AS_MEMBER, HOSTILE_NAME, KB_CONTRATS, KB_RH } from '../../test/fixtures'
import { CHANGE, CREATE, DRAFT, DRAFT_OF, METHOD, MISSION, ONE, PROPOSE, RELANCES } from '../../test/method'
import type { MethodSource } from './MethodEditor'
import { MethodScreen } from './MethodScreen'

const SHARING = `PUT /api/workflows/${METHOD}/sharing`
const SHARES = `POST /api/workflows/${METHOD}/shares`

function show(routes: Record<string, Handler>, source: MethodSource = { missionId: MISSION }) {
  const fetch = mockFetch({
    'GET /api/knowledge-bases': json([KB_CONTRATS, KB_RH]),
    [DRAFT_OF]: json(DRAFT),
    ...routes,
  })
  render(
    <MethodScreen
      organization={AS_MEMBER}
      initial={{ screen: 'edit', source }}
      onChanged={vi.fn()}
      onLaunched={vi.fn()}
      onClose={vi.fn()}
    />,
  )
  return fetch
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const field = (name: string | RegExp) => screen.getByRole('textbox', { name })
const task = (name: string) => within(screen.getByRole('group', { name }))
const readAgain = () => screen.getByRole('checkbox', { name: /^J'ai relu tous les textes/ })
const fill = async () => {
  await userEvent.type(await screen.findByRole('textbox', { name: 'Nom' }), 'Relances')
}
const addMonth = async () => {
  await userEvent.click(button('Ajouter une question'))
  const added = within(screen.getByRole('group', { name: 'Question à ajouter' }))
  expect(added.getByRole('textbox', { name: 'Mots à remplacer' })).toHaveFocus()
  await userEvent.keyboard('mars')
  await userEvent.tab()
  await userEvent.keyboard('mois')
  await userEvent.tab()
  await userEvent.keyboard('Quel mois ?')
  await userEvent.tab()
  await userEvent.keyboard('{Enter}')
}

afterEach(() => vi.restoreAllMocks())

describe('créer une méthode', () => {
  it('courriels, agenda et outil externe : les textes seuls changent, jamais la forme (spec 044, AC-8)', async () => {
    const [search, write] = DRAFT.tasks
    const call = { ville: 'Lyon en mars', annee: 2026, options: { tri: null, mots: ['mars', 'urgent'] } }
    const fetch = show({
      [DRAFT_OF]: json({
        ...DRAFT,
        tasks: [
          { ...search, capability: 'mail', knowledge_bases: [], words: 'devis mars', recent_days: 30 },
          { ...search, capability: 'calendar', knowledge_bases: [], words: '', period: 'next_7' },
          {
            ...search,
            capability: 'tool',
            knowledge_bases: [],
            tool: { server: `Chantiers ${HOSTILE_NAME}`, host: 'mcp.chantiers.example', name: 'list_sites', kind: 'read', calls: [JSON.stringify(call)] },
          },
          { ...write, after: [0, 1, 2] },
        ],
      }),
      [CREATE]: json(RELANCES, 201),
    })
    await fill()
    const tool = task('3. Utiliser un outil externe')
    expect(tool.getByText('mcp.chantiers.example · Lecture')).toBeVisible()
    expect(tool.queryByRole('textbox', { name: /annee|tri/ })).toBeNull()
    expect(task('2. Lire mon agenda').getByText('Les 7 prochains jours')).toBeVisible()
    expect(task('1. Lire mes courriels').getByText('30 derniers jours')).toBeVisible()
    await addMonth()
    expect(task('1. Lire mes courriels').getByRole('textbox', { name: /^Mots à chercher/ })).toHaveValue('devis {{mois}}')
    expect(tool.getByRole('textbox', { name: /^options › mots › 0/ })).toHaveValue('{{mois}}')
    const second = tool.getByRole('textbox', { name: /^options › mots › 1/ })
    await userEvent.clear(second)
    await userEvent.type(second, 'calme')
    await userEvent.click(readAgain())
    await userEvent.click(button('Créer'))
    await screen.findByText(/^Méthode créée/)
    const { tasks } = callsTo(fetch, CREATE)[0].body as MethodTexts
    expect(tasks.map(({ words }) => words)).toEqual(['devis {{mois}}', '', null, null])
    expect(tasks.map(({ calls }) => calls.map((one) => JSON.parse(one) as unknown))).toEqual([
      [], [],
      [{ ville: 'Lyon en {{mois}}', annee: 2026, options: { tri: null, mots: ['{{mois}}', 'calme'] } }],
      [],
    ])
  })

  it('à la main, au clavier : chaque texte est montré, le mot est remplacé partout, aucun modèle n’est appelé (AC-2, AC-3, AC-10)', async () => {
    const fetch = show({ [CREATE]: json(RELANCES, 201) })
    await fill()
    expect(screen.getByText(/^Un détail privé est remplacé/)).toBeInTheDocument()
    expect(task('2. Rédiger').getByRole('textbox', { name: 'Consigne' })).toHaveValue(
      DRAFT.tasks[1].instructions,
    )
    await addMonth()
    expect(screen.getByRole('heading', { name: 'Ce qui change' })).toHaveFocus()
    expect(field('Question pour {{mois}}')).toHaveValue('Quel mois ?')
    expect(field('Objectif')).toHaveValue('Relancer les impayés de {{mois}}')

    await userEvent.click(button('Créer'))
    expect(readAgain()).toHaveFocus()
    expect(readAgain()).toHaveAccessibleDescription(/^Relisez tous les textes/)
    expect(callsTo(fetch, CREATE)).toHaveLength(0)

    await userEvent.keyboard(' ')
    await userEvent.click(button('Créer'))
    expect(await screen.findByText(/^Méthode créée/)).toHaveAttribute('role', 'status')
    const body = callsTo(fetch, CREATE)[0].body as MethodTexts
    expect(body).toMatchObject({ mission_id: MISSION, confirmed: true, name: 'Relances' })
    expect(body.variables).toEqual([{ name: 'mois', question: 'Quel mois ?' }])
    expect(body.tasks.map((one) => one.instructions)).toEqual([
      'loyer {{mois}}',
      'Écrire à […], sans parler de marsouin',
    ])
    expect(body.tasks.map((one) => one.knowledge_base_ids)).toEqual([[KB_CONTRATS.id], []])
    expect(body.expected_items).toEqual([{ text: 'Les lettres de {{mois}}', form: 'list' }])
    // Neither what a task does, nor what it waits for, has a way out (AC-4).
    expect(Object.keys(body.tasks[0]).sort()).toEqual([
      'calls',
      'expected',
      'instructions',
      'knowledge_base_ids',
      'name',
      'words',
    ])
    expect(callsTo(fetch, PROPOSE)).toHaveLength(0)
  })

  it('les questions du modèle : leur coût d’abord, et rien n’est gardé sans accord (AC-2)', async () => {
    const fetch = show({
      [PROPOSE]: json({
        variables: [
          { value: 'mars', name: 'mois', question: 'Quel mois ?' },
          { value: 'lettre', name: 'texte', question: HOSTILE_NAME },
        ],
      }),
    })
    await fill()
    expect(callsTo(fetch, PROPOSE)).toHaveLength(0)
    await userEvent.click(button(/^Proposer des questions \(0,01/))
    expect(callsTo(fetch, PROPOSE)[0].body).toEqual({ mission_id: MISSION })
    const [month, other] = await screen.findAllByRole('group', { name: 'Question à ajouter' })
    expect(field('Objectif')).toHaveValue(DRAFT.goal)
    expect(within(other).getByRole('textbox', { name: 'Question' })).toHaveValue(HOSTILE_NAME)
    await userEvent.click(within(other).getByRole('button', { name: 'Ignorer' }))
    await userEvent.click(within(month).getByRole('button', { name: 'Remplacer dans les textes' }))
    expect(field('Objectif')).toHaveValue('Relancer les impayés de {{mois}}')
    // Taken back, the words come back.
    await userEvent.click(button('Retirer {{mois}}'))
    expect(field('Objectif')).toHaveValue(DRAFT.goal)
    expect(screen.queryByRole('group', { name: 'Question à ajouter' })).toBeNull()
  })

  it('un refus du serveur garde tout ce qui est écrit, et dit pourquoi', async () => {
    const refused = { code: 'invalid_method', message: 'Raw.', method: { rule: 'address_in_text' } }
    show({ [CREATE]: () => jsonResponse(refused, 422) })
    await fill()
    await userEvent.click(readAgain())
    await userEvent.click(button('Créer'))
    expect(await screen.findByText(METHOD_RULE_MESSAGES.address_in_text)).toHaveFocus()
    expect(field('Nom')).toHaveValue('Relances')
  })

  it('sans modèle permis, ou une mission qui ne convient pas', async () => {
    show({ [DRAFT_OF]: json({ ...DRAFT, help: null }) })
    expect(await screen.findByRole('button', { name: 'Ajouter une question' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Proposer/ })).toBeNull()
  })

  it('une mission incomplète est refusée', async () => {
    show({ [DRAFT_OF]: apiError(409, 'mission_not_reusable') })
    expect(await screen.findByRole('alert')).toHaveTextContent(/Seule une mission complète/)
  })
})

describe('changer et partager', () => {
  it('un texte vide ou une question inconnue est dit à sa place, sans rien envoyer', async () => {
    const fetch = show({ [ONE]: json(RELANCES) }, { methodId: METHOD })
    const goal = await screen.findByRole('textbox', { name: 'Objectif' })
    await userEvent.type(goal, ' et {{{{ville}}')
    await userEvent.click(button('Enregistrer'))
    expect(goal).toHaveFocus()
    expect(goal).toHaveAccessibleDescription("« {{ville}} » n'a pas de question.")
    expect(callsTo(fetch, CHANGE)).toHaveLength(0)
  })

  it('une origine confidentielle demande une confirmation de plus avant tout partage (AC-3)', async () => {
    const eve = { user_id: 'u-eve', name: 'Eve', email: 'eve@acme.test' }
    const fetch = show(
      {
        [ONE]: json({ ...RELANCES, confidential: true }),
        [SHARING]: noContent(),
        [SHARES]: json(eve, 201),
      },
      { methodId: METHOD },
    )
    await userEvent.click(await screen.findByRole('checkbox', { name: /^Toute l'organisation/ }))
    const asked = screen.getByRole('alertdialog', { name: 'Avez-vous relu tous les textes ?' })
    expect(callsTo(fetch, SHARING)).toHaveLength(0)
    await userEvent.click(within(asked).getByRole('button', { name: "J'ai tout relu, partager" }))
    await waitFor(() => expect(callsTo(fetch, SHARING)).toHaveLength(1))
    expect(callsTo(fetch, SHARING)[0].body).toEqual({
      shared_with_organization: true,
      read_again: true,
    })

    await userEvent.type(field('Ajouter une personne'), `${eve.email}{Enter}`)
    await userEvent.click(button("Relire d'abord"))
    expect(callsTo(fetch, SHARES)).toHaveLength(0)
    await userEvent.type(field('Ajouter une personne'), '{Enter}')
    await userEvent.click(button("J'ai tout relu, partager"))
    expect(await screen.findByText('Eve peut lancer cette méthode.')).toBeInTheDocument()
    expect(callsTo(fetch, SHARES)[0].body).toEqual({ email: eve.email, read_again: true })
  })

  it('sinon, le partage est immédiat, et sa demande ne dit rien de plus', async () => {
    const fetch = show({ [ONE]: json(RELANCES), [SHARING]: noContent() }, { methodId: METHOD })
    await userEvent.click(await screen.findByRole('checkbox', { name: /^Toute l'organisation/ }))
    await waitFor(() => expect(callsTo(fetch, SHARING)).toHaveLength(1))
    expect(callsTo(fetch, SHARING)[0].body).toEqual({ shared_with_organization: true })
  })
})
