import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { KnowledgeBaseSummary } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { KnowledgeBasePicker } from './KnowledgeBasePicker'

const ORG = 'org-acme'
const LIST = 'GET /api/knowledge-bases'

const base = (
  id: string,
  name: string,
  extra: Partial<KnowledgeBaseSummary> = {},
): KnowledgeBaseSummary => ({
  id,
  name,
  level: 'standard',
  my_role: 'reader',
  document_count: 3,
  ...extra,
})

const RH = base('kb-rh', 'RH', { level: 'confidential', my_role: 'owner' })
const CONTRATS = base('kb-contrats', 'Contrats', { my_role: 'editor' })
/** Eleven bases Alice is a member of: one more than a conversation may use. */
const ELEVEN = [RH, CONTRATS, ...Array.from({ length: 9 }, (_, i) => base(`kb-${i + 3}`, `Base ${i + 3}`))]

/** The picker as the chat uses it: my bases, and the choice of the next conversation. */
function Harness({ disabled = false }: { disabled?: boolean }) {
  const { state } = useKnowledgeBases(ORG)
  const [selected, setSelected] = useState<string[]>([])
  return (
    <div>
      <KnowledgeBasePicker
        state={state}
        selected={selected}
        onChange={setSelected}
        disabled={disabled}
      />
      <output aria-label="Choix">{selected.join(',')}</output>
    </div>
  )
}

const group = () => screen.getByRole('group', { name: 'Bases de la conversation' })
const box = (name: RegExp) => within(group()).getByRole('checkbox', { name })
const choice = () => screen.getByRole('status', { name: 'Choix' })

afterEach(() => vi.restoreAllMocks())

describe('KnowledgeBasePicker', () => {
  it('seules les bases lisibles, 1 à 10, au clavier', async () => {
    // Only my bases (FR-4): every one is readable by its member; the administration list (every
    // base of the organization) is never asked for: the guard fails the test on any other request.
    const spy = mockFetch({ [LIST]: json(ELEVEN) })
    render(<Harness />)

    expect(screen.getByText('Chargement des bases…')).toBeInTheDocument()
    await screen.findByRole('group', { name: 'Bases de la conversation' })
    const boxes = within(group()).getAllByRole('checkbox')
    expect(boxes).toHaveLength(11)
    expect(box(/^RH/)).toHaveAccessibleName('RH (Confidentiel)')
    expect(box(/^Contrats/)).toHaveAccessibleName('Contrats (Standard)')
    expect(boxes.every((b) => !(b as HTMLInputElement).checked)).toBe(true)
    expect(screen.getByText('Choisissez au moins une base.')).toBeInTheDocument()
    expect(callsTo(spy, LIST)[0].headers.get('X-Organization-Id')).toBe(ORG)

    // Keyboard: Tab to the first base, Space to choose it, Tab to the next one.
    await userEvent.tab()
    expect(box(/^RH/)).toHaveFocus()
    await userEvent.keyboard(' ')
    expect(box(/^RH/)).toBeChecked()
    expect(choice()).toHaveTextContent('kb-rh')
    expect(screen.queryByText('Choisissez au moins une base.')).not.toBeInTheDocument()
    await userEvent.tab()
    expect(box(/^Contrats/)).toHaveFocus()
    await userEvent.keyboard(' ')
    expect(choice()).toHaveTextContent('kb-rh,kb-contrats')

    // Ten at most: the eleventh cannot be chosen until another one is left out.
    for (let i = 3; i <= 10; i += 1) await userEvent.click(box(new RegExp(`^Base ${i} `)))
    expect(within(group()).getAllByRole('checkbox', { checked: true })).toHaveLength(10)
    expect(box(/^Base 11/)).toBeDisabled()
    expect(screen.getByText('10 bases au plus par conversation.')).toBeInTheDocument()
    await userEvent.click(box(/^Base 11/))
    expect(box(/^Base 11/)).not.toBeChecked()

    await userEvent.click(box(/^RH/))
    expect(box(/^Base 11/)).toBeEnabled()
    await userEvent.click(box(/^Base 11/))
    expect(box(/^Base 11/)).toBeChecked()
    expect(choice()).not.toHaveTextContent('kb-rh')
    expect(spy).toHaveBeenCalledTimes(1)
  })

  it('aucune base : message', async () => {
    mockFetch({ [LIST]: json([]) })
    render(<Harness />)

    expect(
      await screen.findByText(
        "Vous n'êtes membre d'aucune base de connaissances. Créez-en une ou demandez à y être ajouté.",
      ),
    ).toBeInTheDocument()
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })

  it('erreur : message propre au code', async () => {
    mockFetch({ [LIST]: apiError(403, 'permission_denied') })
    render(<Harness />)

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('permission_denied'))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
  })

  it('désactivé pendant un envoi', async () => {
    mockFetch({ [LIST]: json([RH, CONTRATS]) })
    render(<Harness disabled />)

    await screen.findByRole('group', { name: 'Bases de la conversation' })
    for (const b of within(group()).getAllByRole('checkbox')) expect(b).toBeDisabled()
  })
})
