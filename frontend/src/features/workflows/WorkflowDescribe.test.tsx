import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { messageFor } from '../../lib/errors'
import { controlledStream, ev } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, jsonResponse, mockFetch, sse } from '../../test/fetch'
import { MY_LIMIT_REACHED } from '../../test/fixtures'
import {
  GEMINI,
  METADATA,
  OPTIONS,
  OPUS,
  PROPOSAL,
  PROPOSALS,
  PROPOSAL_OPTIONS,
  outcome,
} from '../../test/proposal'
import { type Need, WorkflowDescribe } from './WorkflowDescribe'

const NEED = 'Comparer le préavis de nos contrats.'

function show(routes: Record<string, Handler | Handler[]> = {}, text = '') {
  const fetch = mockFetch({
    [OPTIONS]: json(PROPOSAL_OPTIONS),
    [PROPOSALS]: sse(outcome(PROPOSAL)),
    ...routes,
  })
  const on = { onProposal: vi.fn(), onExamples: vi.fn(), onBlank: vi.fn() }
  function Screen() {
    const [need, setNeed] = useState<Need>({ text, modelId: null })
    return (
      <WorkflowDescribe
        orgId="org-acme"
        need={need}
        canManageSpending={false}
        onNeed={setNeed}
        {...on}
      />
    )
  }
  return { fetch, ...on, ...render(<Screen />) }
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const field = () => screen.getByRole('textbox', { name: 'Votre besoin' })
const send = () => screen.findByRole('button', { name: /^Envoyer/ })

afterEach(() => vi.restoreAllMocks())

describe('avant l’envoi (AC-1)', () => {
  it('modèle, coût et avertissements, rien pendant la saisie', async () => {
    const { fetch, onProposal } = show()
    expect(await send()).toHaveAccessibleName(expect.stringMatching(/^Envoyer \(0,34\s\$ au plus\)$/))
    expect(field()).toHaveAccessibleDescription(/^Exemple : Je veux comparer nos contrats/)
    const model = screen.getByRole('combobox', { name: 'Modèle' })
    expect(model).toHaveDisplayValue('Gemini 3.8 Flash · Google')
    expect(model).toHaveAccessibleDescription('Votre texte sera envoyé à Google.')
    for (const text of [
      "N'écrivez rien de secret ici.",
      "Rien n'est enregistré ni lancé sans vous.",
      "Coût maximal : 0,34 $. La demande est payée même si vous n'obtenez aucune proposition",
    ]) {
      expect(document.body).toHaveTextContent(text)
    }

    await userEvent.type(field(), `  ${NEED} `)
    await userEvent.selectOptions(model, OPUS.id)
    expect(model).toHaveAccessibleDescription('Votre texte sera envoyé à Anthropic.')
    expect(callsTo(fetch, PROPOSALS)).toHaveLength(0)

    await userEvent.click(button(/^Envoyer \(0,91\s\$ au plus\)$/))
    await waitFor(() => expect(onProposal).toHaveBeenCalledExactlyOnceWith(PROPOSAL))
    expect(callsTo(fetch, PROPOSALS).map((call) => call.body)).toEqual([
      { need: NEED, model_id: OPUS.id, max_cost_usd: 0.91 },
    ])
  })

  it('texte vide ou trop long : aucun appel, saisie intacte', async () => {
    const { fetch } = show()
    await userEvent.click(await send())
    expect(field()).toHaveFocus()
    expect(field()).toHaveAccessibleDescription(/Décrivez votre besoin\./)

    const long = 'a'.repeat(4001)
    await userEvent.click(field())
    await userEvent.paste(long)
    await userEvent.click(await send())
    expect(field()).toHaveValue(long)
    expect(field()).toHaveAccessibleDescription(/Raccourcissez votre texte\./)
    expect(callsTo(fetch, PROPOSALS)).toHaveLength(0)
  })

  it('sans modèle par défaut utilisable, aucun autre n’est pris à sa place (FR-4)', async () => {
    const { fetch } = show({ [OPTIONS]: json({ ...PROPOSAL_OPTIONS, default_model_id: null }) }, NEED)
    await userEvent.click(await send())
    const model = screen.getByRole('combobox', { name: 'Modèle' })
    expect(model).toHaveFocus()
    expect(model).toHaveAccessibleDescription(/Choisissez un modèle\./)
    expect(callsTo(fetch, PROPOSALS)).toHaveLength(0)
  })
})

describe('sans proposition (AC-5)', () => {
  it.each([
    [
      'précisions',
      { outcome: 'precisions', precisions: ['Quels documents ?', '<b>Quel</b> résultat ?'] },
      'Précisez votre besoin',
      ['Quels documents ?', '<b>Quel</b> résultat ?'],
    ],
    [
      'impossible',
      { outcome: 'impossible', reason: 'Aucune étape ne réserve un train. [Site](https://x.example)' },
      'Ce besoin ne peut pas devenir un workflow',
      ['Aucune étape ne réserve un train. [Site](https://x.example)'],
    ],
  ])('%s : le dit, garde le besoin et offre deux autres départs', async (_, final, title, texts) => {
    const { onProposal, onExamples, onBlank } = show({ [PROPOSALS]: sse(outcome(final)) }, NEED)
    await userEvent.click(await send())

    expect(await screen.findByRole('heading', { name: title })).toHaveFocus()
    const answer = screen.getByRole('region', { name: title })
    expect(answer).toHaveTextContent("Écrit par un modèle d'IA, qui peut se tromper.")
    for (const text of texts) expect(within(answer).getByText(text)).toBeVisible()
    expect(answer.querySelector('a, b, img')).toBeNull()
    expect(field()).toHaveValue(NEED)
    expect(onProposal).not.toHaveBeenCalled()

    await userEvent.click(button('Voir les exemples'))
    await userEvent.click(button('Partir de zéro'))
    expect(onExamples).toHaveBeenCalledOnce()
    expect(onBlank).toHaveBeenCalledOnce()
  })

  it.each<[string, Handler, string]>([
    [
      'budget',
      () =>
        jsonResponse(
          { code: 'spending_limit_reached', detail: 'Raw.', spending: MY_LIMIT_REACHED },
          409,
        ),
      messageFor('spending_limit_reached', { purpose: 'proposal', spending: MY_LIMIT_REACHED }),
    ],
    [
      '50 workflows',
      apiError(409, 'too_many_workflows'),
      messageFor('too_many_workflows'),
    ],
    [
      'réponse rejetée',
      sse(METADATA + ev('error', { code: 'proposal_rejected', message: 'Raw.' }) + ev('done')),
      messageFor('proposal_rejected'),
    ],
    [
      'coupure pendant la demande',
      sse(METADATA),
      messageFor('agent_error', { purpose: 'proposal' }),
    ],
  ])('refus, %s : besoin gardé, message, autres départs', async (_, handler, message) => {
    show({ [PROPOSALS]: handler }, NEED)
    await userEvent.click(await send())
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toBe(message)
    expect(alert).toHaveFocus()
    expect(field()).toHaveValue(NEED)
    expect(button('Voir les exemples')).toBeVisible()
    expect(button('Partir de zéro')).toBeVisible()

    // Correcting the text keeps the focus where it is typed.
    await userEvent.type(field(), ' bis')
    expect(field()).toHaveFocus()
  })

  it('coût changé : le nouveau montant est lu avant un nouvel envoi', async () => {
    const dearer = { ...PROPOSAL_OPTIONS, models: [{ model: GEMINI, max_cost_usd: 0.5 }] }
    const { fetch } = show(
      {
        [OPTIONS]: [json(PROPOSAL_OPTIONS), json(dearer)],
        [PROPOSALS]: apiError(409, 'proposal_cost_changed'),
      },
      NEED,
    )
    await userEvent.click(await send())
    expect(await screen.findByRole('button', { name: /^Envoyer \(0,50\s\$ au plus\)$/ })).toBeVisible()
    expect(callsTo(fetch, PROPOSALS)).toHaveLength(1)
  })

  it('modèle retiré : il faut en choisir un autre (FR-4)', async () => {
    const left = { models: [{ model: OPUS, max_cost_usd: 0.91 }], default_model_id: OPUS.id }
    show(
      {
        [OPTIONS]: [json(PROPOSAL_OPTIONS), json(left)],
        [PROPOSALS]: apiError(409, 'model_not_allowed'),
      },
      NEED,
    )
    await userEvent.click(await send())
    expect(await screen.findByRole('button', { name: 'Envoyer' })).toBeVisible()
    expect(screen.getByRole('combobox')).toHaveDisplayValue('Choisissez un modèle')
  })
})

describe('arrêter (AC-15)', () => {
  it('annonce l’attente, puis l’arrêt ; ce qui arrive ensuite ne s’affiche pas', async () => {
    const stream = controlledStream()
    const { fetch, onProposal } = show({ [PROPOSALS]: stream.handler }, NEED)
    await userEvent.click(await send())
    expect(screen.getByText(/^Votre proposition se prépare\./)).toHaveAttribute('role', 'status')
    await userEvent.click(await send()) // a second click asks nothing more
    expect(callsTo(fetch, PROPOSALS)).toHaveLength(1)

    await userEvent.click(button('Arrêter'))
    expect(callsTo(fetch, PROPOSALS)[0].signal?.aborted).toBe(true)
    expect(screen.getByText(/^Demande arrêtée\./)).toHaveAttribute('role', 'status')
    expect(await send()).toHaveFocus()
    expect(field()).toHaveValue(NEED)
    expect(field()).toBeEnabled()
    await act(async () => {})
    expect(onProposal).not.toHaveBeenCalled()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('quitter l’écran arrête la demande', async () => {
    const stream = controlledStream()
    const { fetch, unmount } = show({ [PROPOSALS]: stream.handler }, NEED)
    await userEvent.click(await send())
    await waitFor(() => expect(callsTo(fetch, PROPOSALS)).toHaveLength(1))
    unmount()
    expect(callsTo(fetch, PROPOSALS)[0].signal?.aborted).toBe(true)
  })
})
