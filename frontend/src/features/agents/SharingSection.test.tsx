import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ConfiguredAgentDetail } from '../../lib/api'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { CAROLE, DAVE, HOSTILE_NAME, JURIDIQUE_DETAIL } from '../../test/fixtures'
import { AgentSharing } from './AgentSharing'

const AGENT = `/api/configured-agents/${JURIDIQUE_DETAIL.id}`
const SHARE = `POST ${AGENT}/shares`
const UNSHARE = `DELETE ${AGENT}/shares/${DAVE.user_id}`
const REMINDER = 'Partager cet assistant ne donne accès à aucune de ses bases.'

function show(
  routes: Record<string, Handler | Handler[]> = {},
  agent: ConfiguredAgentDetail = JURIDIQUE_DETAIL,
) {
  const fetch = mockFetch(routes)
  function Section() {
    const [shown, setShown] = useState(agent)
    return (
      <AgentSharing
        orgId="org-acme"
        agent={shown}
        onChange={(shared) => setShown((current) => ({ ...current, ...shared }))}
      />
    )
  }
  render(<Section />)
  return fetch
}

const address = () => screen.getByRole('textbox', { name: 'Ajouter une personne' })
const add = async (email: string) => {
  await userEvent.clear(address())
  await userEvent.type(address(), `${email}{Enter}`)
}
const people = () => screen.getByRole('list', { name: 'Personnes ajoutées' })

afterEach(() => vi.restoreAllMocks())

describe('SharingSection', () => {
  it('rappelle toujours que les bases ne sont pas partagées (FR-8)', () => {
    show({}, { ...JURIDIQUE_DETAIL, shares: [] })
    expect(screen.getByText(REMINDER)).toBeInTheDocument()
  })

  it('partage avec l’organisation sans les Invités, puis le retire (AC-4)', async () => {
    const fetch = show({
      [`PATCH ${AGENT}`]: [
        json({ ...JURIDIQUE_DETAIL, shared_with_organization: true }),
        json(JURIDIQUE_DETAIL),
      ],
    })
    const everyone = screen.getByRole('checkbox', { name: /Toute l'organisation.*Sauf les Invités/ })
    expect(everyone).not.toBeChecked()

    await userEvent.click(everyone)
    await vi.waitFor(() => expect(everyone).toBeChecked())
    await userEvent.click(everyone)
    await vi.waitFor(() => expect(everyone).not.toBeChecked())

    expect(callsTo(fetch, `PATCH ${AGENT}`).map((c) => c.body)).toEqual([
      { shared_with_organization: true },
      { shared_with_organization: false },
    ])
  })

  it('un refus laisse la portée affichée telle qu’elle est sur le serveur', async () => {
    show({ [`PATCH ${AGENT}`]: apiError(404, 'agent_not_found') })
    const everyone = screen.getByRole('checkbox', { name: /Toute l'organisation/ })

    await userEvent.click(everyone)

    expect(await screen.findByRole('alert')).toHaveTextContent("Cet assistant n'est plus disponible.")
    expect(everyone).not.toBeChecked()
  })

  it('ajoute une personne par son adresse, puis la retire (AC-4)', async () => {
    const share = { user_id: CAROLE.user_id, name: CAROLE.name, email: CAROLE.email }
    const fetch = show({ [SHARE]: json(share, 201), [UNSHARE]: noContent() })

    await add('  Carole@acme.test ')

    expect(await screen.findByText('Carole peut utiliser cet assistant.')).toBeInTheDocument()
    expect(within(people()).getByText('carole@acme.test')).toBeInTheDocument()
    expect(address()).toHaveValue('')
    expect(callsTo(fetch, SHARE)[0].body).toEqual({ email: 'Carole@acme.test' })

    await userEvent.click(screen.getByRole('button', { name: 'Retirer Dave (dave@acme.test)' }))
    expect(await screen.findByText('Dave ne peut plus utiliser cet assistant.')).toBeInTheDocument()
    expect(within(people()).queryByText('Dave')).not.toBeInTheDocument()
    // The button is gone with the person: the focus is not lost.
    expect(address()).toHaveFocus()
  })

  it('ne dit pas que l’accès finit si toute l’organisation l’a encore', async () => {
    show(
      { [UNSHARE]: noContent() },
      { ...JURIDIQUE_DETAIL, shared_with_organization: true, shares: [DAVE] },
    )
    await userEvent.click(screen.getByRole('button', { name: /^Retirer Dave/ }))
    expect(
      await screen.findByText(
        "Dave n'est plus dans la liste. Le partage avec toute l'organisation ne change pas.",
      ),
    ).toBeInTheDocument()
  })

  it('même message, exactement, pour une personne inconnue et d’une autre organisation (AC-5)', async () => {
    // Whatever the server says in `message`, only the code is read.
    show({
      [SHARE]: [
        apiError(422, 'person_not_eligible', 'Unknown person.'),
        apiError(422, 'person_not_eligible', 'Gina belongs to Globex.'),
      ],
    })

    await add('inconnue@nulle-part.test')
    const unknown = (await screen.findByRole('alert')).outerHTML
    await userEvent.clear(address())
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await add('gina@globex.test')
    const foreign = (await screen.findByRole('alert')).outerHTML

    expect(foreign).toBe(unknown)
    expect(foreign).not.toMatch(/gina|globex|inconnue/i)
    expect(within(people()).getAllByRole('listitem')).toHaveLength(1)
  })

  it('la réponse d’un changement de portée est près de la portée, jamais sous l’adresse refusée', async () => {
    show({
      [SHARE]: apiError(422, 'person_not_eligible'),
      [`PATCH ${AGENT}`]: json({ ...JURIDIQUE_DETAIL, shared_with_organization: true }),
    })
    const everyone = screen.getByRole('checkbox', { name: /Toute l'organisation/ })
    await add('gina@globex.test')
    expect(address()).toHaveAccessibleDescription((await screen.findByRole('alert')).textContent)

    await userEvent.click(everyone)

    const said = "Toute l'organisation peut utiliser cet assistant, sauf les Invités."
    const status = await screen.findByRole('status') // the only one
    expect(status).toHaveTextContent(said)
    expect(status.compareDocumentPosition(address())).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(everyone).toHaveAccessibleDescription(said)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(address()).toHaveValue('gina@globex.test')
    expect(address()).not.toHaveAccessibleDescription()
  })

  it('une personne déjà ajoutée est signalée', async () => {
    show({ [SHARE]: apiError(409, 'agent_already_shared') })
    await add('dave@acme.test')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Cette personne a déjà accès à cet assistant.',
    )
  })

  it('un partage déjà retiré ailleurs disparaît de la liste', async () => {
    show({ [UNSHARE]: apiError(404, 'share_not_found') })
    await userEvent.click(screen.getByRole('button', { name: /^Retirer Dave/ }))
    expect(await screen.findByText('Aucune personne ajoutée.')).toBeInTheDocument()
  })

  it('un nom piégé reste du texte brut', () => {
    show(
      {},
      { ...JURIDIQUE_DETAIL, shares: [{ user_id: 'u-x', name: HOSTILE_NAME, email: 'x@x.test' }] },
    )
    expect(screen.getByText(HOSTILE_NAME)).toBeInTheDocument()
    expect(document.querySelector('script, img, a')).toBeNull()
  })
})
