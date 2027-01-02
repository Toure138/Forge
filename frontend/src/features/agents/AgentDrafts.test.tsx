/** Drafts, versions, trial and copies of an agent, on the screen of its owner (spec 015). */
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ConfiguredAgentDetail } from '../../lib/api'
import {
  type Handler,
  apiError,
  calls,
  callsTo,
  json,
  mockFetch,
  noContent,
  sse,
} from '../../test/fetch'
import {
  HOSTILE_NAME,
  JURIDIQUE_DETAIL,
  KB_CONTRATS,
  KB_RH,
  LOST_BASE_ID,
  MEMBER_PERMISSIONS,
  OPUS_MODEL,
  USABLE_DEFAULT_ONLY,
  withDraft,
} from '../../test/fixtures'
import { AgentForm } from './AgentForm'

const ONE = `/api/configured-agents/${JURIDIQUE_DETAIL.id}`
const SAVE = `PUT ${ONE}/draft`
const DISCARD = `DELETE ${ONE}/draft`
const PUBLISH = `POST ${ONE}/publish`
const TRY = `POST ${ONE}/draft/stream`
const RESTART = `DELETE ${ONE}/draft/trial`
const DUPLICATE = `POST ${ONE}/duplicate`
const VERSIONS = `GET ${ONE}/versions`
const QUESTION = 'Quel préavis ?'

const DRAFT = withDraft({ instructions: 'Sois bref.', suggested_questions: [QUESTION] })
const PUBLISHED = { ...JURIDIQUE_DETAIL, version: 4, instructions: 'Sois bref.' }
const REVISION = DRAFT.draft?.revision

function show(agent: ConfiguredAgentDetail, routes: Record<string, Handler | Handler[]> = {}) {
  const fetch = mockFetch({
    'GET /api/agents/rag/models': json(USABLE_DEFAULT_ONLY),
    'GET /api/knowledge-bases': json([KB_CONTRATS, KB_RH]),
    ...routes,
  })
  const onClose = vi.fn()
  const onChat = vi.fn()
  render(
    <AgentForm
      orgId="org-acme"
      agent={agent}
      ownerName="Carole"
      permissions={MEMBER_PERMISSIONS}
      onChanged={vi.fn()}
      onClose={onClose}
      onChat={onChat}
    />,
  )
  return { fetch, onClose, onChat }
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const choose = async (name: string) => {
  await userEvent.click(button('Autres actions'))
  await userEvent.click(button(name))
}
const name = () => screen.getByRole('textbox', { name: /^Nom/ })

afterEach(() => vi.restoreAllMocks())

describe('brouillon', () => {
  it('enregistrer garde un brouillon, publier le donne à tous (AC-1, AC-3)', async () => {
    const { fetch, onChat } = show(JURIDIQUE_DETAIL, {
      [SAVE]: json(withDraft({ name: 'Juridique 2' })),
      [PUBLISH]: json({ ...PUBLISHED, name: 'Juridique 2' }),
    })
    // Nothing to save: it is there to be used.
    expect(screen.queryByRole('button', { name: 'Publier' })).not.toBeInTheDocument()
    await userEvent.click(button('Discuter'))
    expect(onChat).toHaveBeenCalledWith(JURIDIQUE_DETAIL.id)

    await userEvent.type(name(), ' 2')
    await userEvent.click(button('Enregistrer'))
    expect(await screen.findByText('Brouillon enregistré.')).toHaveAttribute('role', 'status')
    expect(screen.getByText('Brouillon non publié')).toBeInTheDocument()
    expect(callsTo(fetch, SAVE).map((c) => c.body)).toEqual([
      {
        version: 3,
        revision: null,
        name: 'Juridique 2',
        description: JURIDIQUE_DETAIL.description,
        instructions: JURIDIQUE_DETAIL.instructions,
        default_model_id: null,
        knowledge_base_ids: [KB_CONTRATS.id, LOST_BASE_ID],
        suggested_questions: [],
      },
    ])
    expect(callsTo(fetch, PUBLISH)).toHaveLength(0)

    await userEvent.click(button('Publier'))
    expect(await screen.findByText('Version 4 publiée.')).toHaveAttribute('role', 'status')
    expect(callsTo(fetch, PUBLISH)[0].body).toEqual({ version: 3, revision: REVISION })
    expect(callsTo(fetch, SAVE)).toHaveLength(1)
    expect(screen.queryByText(/Brouillon non publié/)).not.toBeInTheDocument()
  })

  it('un brouillon déjà enregistré s’ouvre à la place de la version publiée', () => {
    show(withDraft({ name: 'Autre nom' }))
    expect(name()).toHaveValue('Autre nom')
    expect(screen.getByText('Brouillon non publié')).toBeInTheDocument()
    expect(button('Publier')).toBeEnabled()
  })

  it('publier enregistre d’abord ce qui est saisi', async () => {
    const { fetch } = show(DRAFT, { [SAVE]: json(DRAFT), [PUBLISH]: json(PUBLISHED) })
    await userEvent.type(name(), ' 2')
    await userEvent.click(button('Publier'))
    await screen.findByText('Version 4 publiée.')
    const writes = calls(fetch).filter((c) => c.method !== 'GET')
    expect(writes.map((c) => `${c.method} ${c.path}`)).toEqual([SAVE, PUBLISH])
  })

  it.each([
    [409, 'nothing_to_publish', 'Aucun changement à publier.', null],
    [403, 'model_not_allowed', "Ce modèle n'est pas autorisé dans votre organisation.", 'Bases et modèle'],
    [404, 'knowledge_base_not_found', /introuvable/, 'Bases et modèle'],
  ])('publication refusée : %i %s, le brouillon reste (AC-3)', async (status, code, text, step) => {
    show(DRAFT, { [PUBLISH]: apiError(status, code) })
    await userEvent.click(button('Publier'))
    expect(await screen.findByRole('alert')).toHaveTextContent(text)
    expect(screen.getByText('Brouillon non publié')).toBeInTheDocument()
    if (step !== null) expect(button(step)).toHaveAttribute('aria-pressed', 'true')
  })

  it('modifié ailleurs : refusé, puis rechargé (AC-5)', async () => {
    const { fetch } = show(DRAFT, {
      [SAVE]: apiError(409, 'draft_changed'),
      [`GET ${ONE}`]: json(withDraft({ name: 'Depuis un autre onglet' })),
    })
    await userEvent.type(name(), ' 2')
    await userEvent.click(button('Enregistrer'))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Ce brouillon a été modifié ailleurs. Rechargez-le avant de continuer.',
    )
    expect(name()).toHaveValue('Juridique 2')
    await userEvent.click(button('Recharger'))
    await waitFor(() => expect(name()).toHaveValue('Depuis un autre onglet'))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(callsTo(fetch, SAVE)).toHaveLength(1)
  })

  it('« … » propose de supprimer, après confirmation (spec 058, AC-11)', async () => {
    const { fetch, onClose } = show(DRAFT, { [`DELETE ${ONE}`]: noContent() })
    await userEvent.click(button('Instructions'))
    await choose('Supprimer')
    await userEvent.click(button('Garder'))
    await userEvent.click(button('Instructions'))
    await userEvent.click(button('Présentation'))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(callsTo(fetch, `DELETE ${ONE}`)).toHaveLength(0)

    await choose('Supprimer')
    await userEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Supprimer' }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(callsTo(fetch, `DELETE ${ONE}`)).toHaveLength(1)
  })

  it('abandonner demande d’abord, au clavier (AC-6, AC-20)', async () => {
    const { fetch } = show(DRAFT, { [DISCARD]: noContent(), [`GET ${ONE}`]: json(JURIDIQUE_DETAIL) })
    button('Autres actions').focus()
    await userEvent.keyboard('{Enter}')
    expect(button('Essayer le brouillon')).toHaveFocus()
    button('Abandonner le brouillon').focus()
    await userEvent.keyboard('{Enter}')
    const asked = screen.getByRole('alertdialog', { name: 'Abandonner ce brouillon ?' })
    expect(asked).toHaveTextContent('Vos modifications non publiées seront perdues.')
    await userEvent.keyboard('{Escape}')
    expect(button('Autres actions')).toHaveFocus()
    expect(callsTo(fetch, DISCARD)).toHaveLength(0)

    await choose('Abandonner le brouillon')
    await userEvent.click(button('Abandonner'))
    expect(await screen.findByText('Brouillon abandonné.')).toBeInTheDocument()
    await userEvent.click(button('Instructions'))
    expect(screen.getByRole('textbox', { name: /^Instructions/ })).toHaveValue(
      JURIDIQUE_DETAIL.instructions,
    )
    expect(button('Discuter')).toBeInTheDocument()
  })
})

describe('questions suggérées (AC-12)', () => {
  const add = () => screen.queryByRole('button', { name: 'Ajouter une question' })

  it('quatre au plus, visibles dans l’aperçu, les vides oubliées', async () => {
    const { fetch } = show(JURIDIQUE_DETAIL, { [SAVE]: json(DRAFT) })
    expect(
      screen.getByText("Ces questions sont visibles par toutes les personnes qui utilisent l'assistant."),
    ).toBeInTheDocument()
    await userEvent.click(button('Ajouter une question'))
    expect(screen.getByRole('textbox', { name: 'Question 1' })).toHaveFocus()
    await userEvent.keyboard(` ${QUESTION} `)
    for (let i = 0; i < 3; i++) await userEvent.click(button('Ajouter une question'))
    expect(add()).toBeNull()
    await userEvent.click(button('Retirer la question 4'))
    expect(add()).toHaveFocus()

    const preview = screen.getByRole('complementary', { name: 'Aperçu' })
    expect(within(preview).getByText(QUESTION)).toBeInTheDocument()
    await userEvent.click(button('Enregistrer'))
    await screen.findByText('Brouillon enregistré.')
    expect(callsTo(fetch, SAVE)[0].body).toMatchObject({ suggested_questions: [QUESTION] })
  })

  it('deux questions identiques : dit à sa place, rien n’est envoyé', async () => {
    const { fetch } = show(withDraft({ suggested_questions: [QUESTION] }))
    await userEvent.click(button('Ajouter une question'))
    await userEvent.keyboard(QUESTION)
    await userEvent.click(button('Enregistrer'))
    expect(screen.getByRole('alert')).toHaveTextContent('Deux questions sont identiques.')
    expect(callsTo(fetch, SAVE)).toHaveLength(0)
  })
})

describe('essai (AC-7)', () => {
  const ev = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`
  const model = { id: OPUS_MODEL.id, display_name: OPUS_MODEL.display_name, provider: 'anthropic' }
  const answered = sse(
    ev('metadata', { thread_id: 'th-1', model }) +
      ev('final', { text: 'Trois mois.', outcome: 'answered', citations: [], message_id: 'm-1' }) +
      ev('done', {}),
  )
  const BANNER = 'Essai du brouillon : visible par vous seul, non conservé.'

  it('enregistre, répond avec le brouillon, sans fichier, et recommence', async () => {
    const { fetch } = show(DRAFT, {
      [SAVE]: json(DRAFT),
      [`GET ${ONE}/draft/models`]: json(USABLE_DEFAULT_ONLY),
      [TRY]: answered,
      [RESTART]: noContent(),
    })
    await userEvent.type(name(), ' 2')
    await choose('Essayer le brouillon')
    expect(await screen.findByText(BANNER)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Essai' })).toHaveFocus()
    expect(callsTo(fetch, SAVE)).toHaveLength(1)

    await userEvent.click(button(QUESTION))
    expect(screen.getByLabelText('Message')).toHaveValue(QUESTION)
    expect(callsTo(fetch, TRY)).toHaveLength(0)
    await waitFor(() => expect(button('Envoyer')).toBeEnabled())
    await userEvent.click(button('Envoyer'))
    expect(await screen.findByText('Trois mois.')).toBeInTheDocument()
    expect(callsTo(fetch, TRY)[0].body).toEqual({ message: QUESTION, model_id: OPUS_MODEL.id })
    expect(screen.getByText(BANNER)).toBeInTheDocument()
    expect(screen.queryByLabelText(/fichier/)).not.toBeInTheDocument()

    await userEvent.click(button("Recommencer l'essai"))
    expect(screen.queryByText('Trois mois.')).not.toBeInTheDocument()
    await waitFor(() => expect(callsTo(fetch, RESTART)).toHaveLength(1))

    await userEvent.click(button("Retour à l'assistant"))
    expect(screen.getByRole('heading', { level: 1, name: 'Juridique' })).toHaveFocus()
  })

  it('sans brouillon, rien à essayer ni à abandonner', async () => {
    show(JURIDIQUE_DETAIL)
    await userEvent.click(button('Autres actions'))
    expect(screen.queryByRole('button', { name: /brouillon/ })).not.toBeInTheDocument()
  })
})

describe('versions (AC-10, AC-11)', () => {
  const item = (number: number, more = {}) => ({
    number,
    published_at: '2026-12-20T09:00:00Z',
    changed_fields: ['instructions', 'suggested_questions'],
    is_published: number === 3,
    ...more,
  })
  const old = {
    ...item(1),
    name: 'Ancien nom',
    description: '',
    instructions: HOSTILE_NAME,
    default_model_id: 'openai:ancien',
    knowledge_bases: [
      { id: KB_CONTRATS.id, name: 'Contrats', deleted: false },
      { id: LOST_BASE_ID, name: null, deleted: false },
      { id: 'kb-gone', name: null, deleted: true },
    ],
    suggested_questions: [HOSTILE_NAME],
  }
  const routes = {
    [VERSIONS]: json([item(3), item(1)]),
    [`GET ${ONE}/versions/3`]: json({ ...old, ...item(3) }),
    [`GET ${ONE}/versions/1`]: json(old),
  }
  const RESTORE = `POST ${ONE}/versions/1/restore`
  const pane = () => screen.getByRole('complementary', { name: 'Contenu de la version' })
  const open = async () => {
    await choose('Versions')
    await userEvent.click(await screen.findByRole('button', { name: /^Version 1/ }))
    await within(pane()).findByText('Ancien nom')
  }

  it('les liste et les ouvre en lecture seule ; la publiée ne se supprime pas', async () => {
    show(JURIDIQUE_DETAIL, routes)
    await choose('Versions')
    expect(await screen.findByRole('button', { name: /^Version 3 Publiée/ })).toHaveTextContent(
      'instructions, questions suggérées',
    )
    await within(pane()).findByText('Ancien nom')
    expect(within(pane()).queryByRole('button', { name: /Supprimer|Revenir/ })).toBeNull()

    await userEvent.click(button(/^Version 1/))
    await within(pane()).findByRole('button', { name: 'Supprimer' })
    for (const text of ['Contrats', 'base non accessible', 'base supprimée', 'openai:ancien']) {
      expect(within(pane()).getByText(text)).toBeInTheDocument()
    }
    expect(within(pane()).getAllByText(HOSTILE_NAME)).toHaveLength(2)
    expect(document.querySelector('script, img, a[href]')).toBeNull()
    expect(document.body).not.toHaveTextContent(LOST_BASE_ID)
  })

  it('en supprime une ancienne après confirmation', async () => {
    const { fetch } = show(JURIDIQUE_DETAIL, {
      ...routes,
      [VERSIONS]: [json([item(3), item(1)]), json([item(3)])],
      [`DELETE ${ONE}/versions/1`]: noContent(),
    })
    await open()
    await userEvent.click(button('Supprimer'))
    const asked = screen.getByRole('alertdialog', {
      name: 'Supprimer définitivement la version 1 ?',
    })
    await userEvent.click(within(asked).getByRole('button', { name: 'Supprimer' }))
    expect(await screen.findByText('Version 1 supprimée.')).toHaveAttribute('role', 'status')
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Version 1/ })).toBeNull())
    expect(callsTo(fetch, `DELETE ${ONE}/versions/1`)).toHaveLength(1)
    expect(screen.getByRole('heading', { name: 'Versions' })).toHaveFocus()
  })

  it('y revenir remplace le brouillon après confirmation, et compte les bases perdues', async () => {
    const restored = withDraft({ name: 'Ancien nom' })
    const { fetch } = show(DRAFT, {
      ...routes,
      [RESTORE]: json({ agent: restored, left_out: 2 }),
    })
    await open()
    await userEvent.click(button('Revenir à cette version'))
    expect(callsTo(fetch, RESTORE)).toHaveLength(0)
    const asked = screen.getByRole('alertdialog', {
      name: 'Remplacer votre brouillon par la version 1 ?',
    })
    await userEvent.click(within(asked).getByRole('button', { name: 'Remplacer' }))

    expect(
      await screen.findByText(
        "Version 1 reprise dans votre brouillon. 2 bases n'ont pas été reprises.",
      ),
    ).toHaveAttribute('role', 'status')
    expect(callsTo(fetch, RESTORE)[0].body).toEqual({ version: 3, revision: REVISION })
    expect(name()).toHaveValue('Ancien nom')
    expect(callsTo(fetch, PUBLISH)).toHaveLength(0)
  })

  it('sans brouillon, y revient aussitôt ; un refus est dit', async () => {
    show(JURIDIQUE_DETAIL, { ...routes, [RESTORE]: apiError(409, 'no_knowledge_base_left') })
    await open()
    await userEvent.click(button('Revenir à cette version'))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Vous ne pouvez plus lire aucune de ses bases.',
    )
  })
})

describe('duplication (AC-14, AC-15)', () => {
  const copy = {
    agent: { ...JURIDIQUE_DETAIL, id: 'copy', name: 'Juridique (copie)', version: 1 },
    left_out: 1,
    default_model_dropped: true,
  }
  const SAID =
    "« Juridique (copie) » est créé. 1 base n'a pas été reprise. Le modèle par défaut n'a pas été repris."

  it('revient à la liste et dit ce qui manque à la copie', async () => {
    const { onClose } = show(JURIDIQUE_DETAIL, { [DUPLICATE]: json(copy, 201) })
    await choose('Dupliquer')
    await waitFor(() => expect(onClose).toHaveBeenCalledWith(SAID))
  })

  it('ne perd pas ce qui est saisi', async () => {
    const { onClose } = show(JURIDIQUE_DETAIL, { [DUPLICATE]: json(copy, 201) })
    await userEvent.type(name(), ' 2')
    await choose('Dupliquer')
    expect(await screen.findByText(SAID)).toBeInTheDocument()
    expect(name()).toHaveValue('Juridique 2')
    expect(onClose).not.toHaveBeenCalled()
  })
})
