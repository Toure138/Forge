import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type KnowledgeBaseDetail,
  type KnowledgeBaseSummary,
  setCsrfToken,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { apiError, callsTo, json, jsonResponse, mockFetch } from '../../test/fetch'
import { AS_MEMBER, CAROLE } from '../../test/fixtures'
import { KnowledgeBasesPanel } from './KnowledgeBasesPanel'

const CONTRATS: KnowledgeBaseSummary = {
  id: 'kb-contrats',
  name: 'Contrats',
  level: 'standard',
  my_role: 'owner',
  document_count: 12,
}
const RH: KnowledgeBaseSummary = {
  id: 'kb-rh',
  name: 'Ressources humaines',
  level: 'confidential',
  my_role: 'reader',
  document_count: 0,
}
const CREATED: KnowledgeBaseDetail = {
  id: 'kb-fournisseurs',
  name: 'Fournisseurs',
  level: 'confidential',
  my_role: 'owner',
  document_count: 0,
  created_at: '2026-12-09T10:00:00Z',
  permissions: ['kb:manage', 'kb:read', 'kb:write'],
}
const CURRENT_USER = { id: CAROLE.user_id, email: CAROLE.email }

/** Carole, Member of Acme: `knowledge_bases:use` without `knowledge_bases:administer`. */
function renderPanel() {
  return render(<KnowledgeBasesPanel organization={AS_MEMBER} currentUser={CURRENT_USER} />)
}

const myBases = () => screen.getByRole('table', { name: 'Mes bases' })
const row = (name: string) => within(myBases()).getByRole('row', { name: new RegExp(name) })

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('KnowledgeBasesPanel', () => {
  it('s’ouvre sur la base demandée (spec 040)', async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases': json([CONTRATS]),
      'GET /api/knowledge-bases/kb-contrats': apiError(404, 'knowledge_base_not_found'),
    })
    render(
      <KnowledgeBasesPanel
        organization={AS_MEMBER}
        currentUser={CURRENT_USER}
        initialBaseId="kb-contrats"
      />,
    )
    await waitFor(() =>
      expect(callsTo(spy, 'GET /api/knowledge-bases/kb-contrats')).not.toHaveLength(0),
    )
  })

  it('mes bases avec rôle, niveau et nombre de documents', async () => {
    const spy = mockFetch({ 'GET /api/knowledge-bases': json([CONTRATS, RH]) })
    renderPanel()

    expect(screen.getByText('Chargement des bases…')).toBeInTheDocument()
    await screen.findByRole('table', { name: 'Mes bases' })
    const headers = within(myBases())
      .getAllByRole('columnheader')
      .map((h) => h.textContent)
    expect(headers).toEqual(['Nom', 'Mon rôle', 'Niveau', 'Documents'])
    expect(within(row('Contrats')).getAllByRole('cell').map((c) => c.textContent)).toEqual([
      'Contrats',
      'Propriétaire de base',
      'Standard',
      '12',
    ])
    expect(
      within(row('Ressources humaines'))
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual(['Ressources humaines', 'Lecteur', 'Confidentiel', '0'])
    const [list] = callsTo(spy, 'GET /api/knowledge-bases')
    expect(list.headers.get('X-Organization-Id')).toBe('org-acme')
    // Without `knowledge_bases:administer`: no administration view, no request for it.
    expect(
      screen.queryByRole('heading', { name: "Toutes les bases de l'organisation" }),
    ).not.toBeInTheDocument()
    expect(callsTo(spy, 'GET /api/knowledge-bases/administration')).toHaveLength(0)
  })

  it('niveau à choisir, aucun présélectionné, envoi bloqué sans niveau', async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases': json([CONTRATS]),
      'POST /api/knowledge-bases': json(CREATED, 201),
      'GET /api/knowledge-bases/kb-fournisseurs': json(CREATED),
      'GET /api/knowledge-bases/kb-fournisseurs/documents': json([]),
      'GET /api/knowledge-bases/kb-fournisseurs/members': json([]),
      'GET /api/knowledge-bases/kb-fournisseurs/drive-mounts': json([]),
    })
    renderPanel()
    await screen.findByRole('table', { name: 'Mes bases' })
    // Spec 046 (FR-6): the list first, the form on demand.
    expect(screen.queryByLabelText('Nom de la base')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Créer une base' }))
    expect(screen.getByLabelText('Nom de la base')).toHaveFocus()

    const level = screen.getByRole('group', { name: 'Niveau' })
    const standard = within(level).getByRole('radio', { name: /Standard/ })
    const confidential = within(level).getByRole('radio', { name: /Confidentiel/ })
    expect(standard).not.toBeChecked()
    expect(confidential).not.toBeChecked()

    // No name, no level: nothing is sent.
    await userEvent.click(screen.getByRole('button', { name: 'Créer la base' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Donnez un nom à la base.')

    // A name but no level: still nothing is sent (FR-55, AC-1).
    await userEvent.type(screen.getByLabelText('Nom de la base'), '  Fournisseurs ')
    await userEvent.click(screen.getByRole('button', { name: 'Créer la base' }))
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Choisissez le niveau de la base : standard ou confidentiel.',
    )
    expect(standard).not.toBeChecked()
    expect(confidential).not.toBeChecked()
    expect(callsTo(spy, 'POST /api/knowledge-bases')).toHaveLength(0)

    await userEvent.click(confidential)
    await userEvent.click(screen.getByRole('button', { name: 'Créer la base' }))

    // Its own screen at once: a new base needs documents.
    expect(await screen.findByRole('button', { name: 'Retour à mes bases' })).toBeInTheDocument()
    const [create] = callsTo(spy, 'POST /api/knowledge-bases')
    expect(create.body).toEqual({ name: 'Fournisseurs', level: 'confidential' })
    expect(create.headers.get('X-CSRF-Token')).toBe('csrf-carole')
    expect(create.headers.get('X-Organization-Id')).toBe('org-acme')
    expect(callsTo(spy, 'GET /api/knowledge-bases/kb-fournisseurs')).not.toHaveLength(0)
  })

  it('renoncer à créer : le formulaire se ferme, et revient sans niveau choisi', async () => {
    mockFetch({ 'GET /api/knowledge-bases': json([CONTRATS]) })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Créer une base' }))
    await userEvent.click(screen.getByRole('radio', { name: /Standard/ }))
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByLabelText('Nom de la base')).not.toBeInTheDocument()
    const again = screen.getByRole('button', { name: 'Créer une base' })
    await waitFor(() => expect(again).toHaveFocus())
    await userEvent.click(again)
    for (const radio of screen.getAllByRole('radio')) expect(radio).not.toBeChecked()
  })

  it('niveau choisi au clavier', async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases': json([]),
      'POST /api/knowledge-bases': json({ ...CREATED, level: 'standard' }, 201),
      'GET /api/knowledge-bases/kb-fournisseurs': json({ ...CREATED, level: 'standard' }),
      'GET /api/knowledge-bases/kb-fournisseurs/documents': json([]),
      'GET /api/knowledge-bases/kb-fournisseurs/members': json([]),
      'GET /api/knowledge-bases/kb-fournisseurs/drive-mounts': json([]),
    })
    renderPanel()
    await screen.findByText("Aucune base pour l'instant.")

    await userEvent.click(screen.getByLabelText('Nom de la base'))
    await userEvent.keyboard('Fournisseurs')
    await userEvent.tab()
    // No radio is checked: Tab enters the group on its first radio, Space checks it.
    const standard = screen.getByRole('radio', { name: /Standard/ })
    expect(standard).toHaveFocus()
    expect(standard).not.toBeChecked()
    await userEvent.keyboard(' ')
    expect(standard).toBeChecked()
    await userEvent.keyboard('{Enter}')

    expect(await screen.findByRole('button', { name: 'Retour à mes bases' })).toBeInTheDocument()
    expect(callsTo(spy, 'POST /api/knowledge-bases')[0].body).toEqual({
      name: 'Fournisseurs',
      level: 'standard',
    })
  })

  it('état vide', async () => {
    mockFetch({ 'GET /api/knowledge-bases': json([]) })
    renderPanel()

    expect(await screen.findByText("Aucune base pour l'instant.")).toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'Mes bases' })).not.toBeInTheDocument()
    // Creating one stays possible.
    expect(screen.getByRole('button', { name: 'Créer la base' })).toBeInTheDocument()
  })

  it.each([
    ['permission_denied', 403],
    ['organization_not_found', 404],
    ['csrf_failed', 403],
  ])('erreur : message propre au code [liste, %s]', async (code, status) => {
    mockFetch({ 'GET /api/knowledge-bases': apiError(status, code) })
    renderPanel()

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor(code))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'Mes bases' })).not.toBeInTheDocument()
  })

  it.each([
    ['permission_denied', apiError(403, 'permission_denied')],
    // FastAPI's own 422 (no `code`): read as `validation_error`.
    ['validation_error', () => jsonResponse({ detail: [{ msg: 'x' }] }, 422)],
    ['network_error', () => Promise.reject(new TypeError('Failed to fetch'))],
  ] as const)('erreur : message propre au code [création, %s]', async (code, handler) => {
    const spy = mockFetch({
      'GET /api/knowledge-bases': json([CONTRATS]),
      'POST /api/knowledge-bases': handler,
    })
    renderPanel()
    await screen.findByRole('table', { name: 'Mes bases' })
    await userEvent.click(screen.getByRole('button', { name: 'Créer une base' }))

    await userEvent.type(screen.getByLabelText('Nom de la base'), 'Fournisseurs')
    await userEvent.click(screen.getByRole('radio', { name: /Standard/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Créer la base' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor(code))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(callsTo(spy, 'POST /api/knowledge-bases')).toHaveLength(1)
    // Nothing was created; what was typed and chosen is kept for a new try.
    expect(within(myBases()).getAllByRole('row')).toHaveLength(2)
    expect(screen.getByLabelText('Nom de la base')).toHaveValue('Fournisseurs')
    expect(screen.getByRole('radio', { name: /Standard/ })).toBeChecked()
  })

  it('base name shown as plain text', async () => {
    const hostile = { ...CONTRATS, name: '<img src=x onerror=alert(1)> ![x](https://evil.test/x.png)' }
    mockFetch({ 'GET /api/knowledge-bases': json([hostile]) })
    const { container } = renderPanel()

    expect(await screen.findByText(hostile.name)).toBeInTheDocument()
    expect(container.querySelector('img, a, script')).toBeNull()
  })
})
