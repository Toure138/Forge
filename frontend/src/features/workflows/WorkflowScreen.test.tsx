import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { controlledStream } from '../../test/analysis'
import { type Handler, callsTo, json, mockFetch, sse } from '../../test/fetch'
import { AS_MEMBER, KB_CONTRATS, PRICED_GEMINI, USABLE_DEFAULT_ONLY } from '../../test/fixtures'
import { OPTIONS, PROPOSAL, PROPOSALS, PROPOSAL_OPTIONS, outcome } from '../../test/proposal'
import { WorkflowScreen } from './WorkflowScreen'

const NEED = 'Comparer nos contrats.'

function show(proposals: Handler | Handler[]) {
  const fetch = mockFetch({
    [OPTIONS]: json(PROPOSAL_OPTIONS),
    [PROPOSALS]: proposals,
    'GET /api/knowledge-bases': json([KB_CONTRATS]),
    'GET /api/agents/workflow/models': json({ ...USABLE_DEFAULT_ONLY, models: [PRICED_GEMINI] }),
  })
  render(
    <WorkflowScreen
      organization={AS_MEMBER}
      initial={{ screen: 'choose' }}
      onChanged={vi.fn()}
      onClose={vi.fn()}
    />,
  )
  return fetch
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const title = (name: string) => screen.findByRole('heading', { level: 1, name })
const field = () => screen.getByRole('textbox', { name: 'Votre besoin' })
const send = () => screen.findByRole('button', { name: /^Envoyer/ })

afterEach(() => vi.restoreAllMocks())

describe('décrire son besoin (spec 021)', () => {
  it('retour confirmé, besoin gardé, nouvelle proposition (AC-4)', async () => {
    const other = { ...PROPOSAL, name: 'Contrats et durées' }
    const fetch = show([sse(outcome(PROPOSAL)), sse(outcome(other))])
    await userEvent.click(button('Décrire votre besoin'))
    await userEvent.type(field(), NEED)
    await userEvent.click(await send())
    expect(await title(PROPOSAL.name)).toHaveFocus()

    await userEvent.click(button('Retour à votre besoin'))
    await userEvent.click(button('Quitter'))
    expect(await title('Décrire votre besoin')).toHaveFocus()
    expect(field()).toHaveValue(NEED)

    await userEvent.type(field(), ' Et leur durée.')
    await userEvent.click(await send())
    expect(await title(other.name)).toHaveFocus()
    expect(screen.queryByDisplayValue(PROPOSAL.name)).not.toBeInTheDocument()
    expect(callsTo(fetch, PROPOSALS).map((c) => (c.body as { need: string }).need)).toEqual([
      NEED,
      `${NEED} Et leur durée.`,
    ])
    expect(callsTo(fetch, 'POST /api/workflows')).toHaveLength(0)
  })

  it('clavier seul, annonces, focus (AC-17)', async () => {
    const stream = controlledStream()
    show([stream.handler, sse(outcome(PROPOSAL))])
    expect(await title('Créer un workflow')).toHaveFocus()
    await userEvent.tab()
    expect(button('Décrire votre besoin')).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(await title('Décrire votre besoin')).toHaveFocus()
    await send()

    await userEvent.tab()
    expect(screen.getByText('En savoir plus', { exact: false, selector: 'summary' })).toHaveFocus()
    await userEvent.tab()
    expect(field()).toHaveFocus()
    await userEvent.keyboard(NEED)
    await userEvent.tab()
    expect(screen.getByRole('combobox', { name: 'Modèle' })).toHaveFocus()
    await userEvent.tab()
    expect(await send()).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(screen.getByText(/^Votre proposition se prépare\./)).toHaveAttribute('role', 'status')
    expect(await send()).toHaveFocus()

    await userEvent.tab()
    expect(button('Arrêter')).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(screen.getByText(/^Demande arrêtée\./)).toHaveAttribute('role', 'status')
    expect(await send()).toHaveFocus()

    await userEvent.keyboard('{Enter}')
    expect(await title(PROPOSAL.name)).toHaveFocus()
    await userEvent.tab({ shift: true }) // « Créer » comes after the title, the way back before it
    expect(button('Retour à votre besoin')).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(button('Rester')).toHaveFocus()
    await userEvent.tab({ shift: true })
    await userEvent.keyboard('{Enter}')
    expect(await title('Décrire votre besoin')).toHaveFocus()
    expect(field()).toHaveValue(NEED)
  })
})
