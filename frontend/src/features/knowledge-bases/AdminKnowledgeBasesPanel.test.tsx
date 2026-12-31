import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type KnowledgeBaseAdminItem,
  type KnowledgeBaseMember,
  type KnowledgeBaseSummary,
  setCsrfToken,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { AS_ADMIN, AS_MEMBER, BOB } from '../../test/fixtures'
import { AdminKnowledgeBasesPanel } from './AdminKnowledgeBasesPanel'
import { KnowledgeBasesPanel } from './KnowledgeBasesPanel'

const kbMember = (
  name: string,
  role: KnowledgeBaseMember['role'],
  added_as_admin_at: string | null = null,
): KnowledgeBaseMember => ({
  user_id: `u-${name.toLowerCase()}`,
  name,
  email: `${name.toLowerCase()}@acme.test`,
  role,
  added_as_admin_at,
})

const CONTRATS: KnowledgeBaseAdminItem = {
  id: 'kb-contrats',
  name: 'Contrats',
  level: 'standard',
  members: [kbMember('Carole', 'owner'), kbMember('Eve', 'reader')],
  document_count: 12,
  size_bytes: 5_242_880,
  created_at: '2026-12-01T09:00:00Z',
  ownerless: false,
  drive_mounts: { count: 0, statuses: { up_to_date: 0, syncing: 0, delayed: 0, suspended: 0 } },
}
/** Its only Owner left the organization (FR-9). */
const ARCHIVES: KnowledgeBaseAdminItem = {
  id: 'kb-archives',
  name: 'Archives',
  level: 'confidential',
  members: [kbMember('Eve', 'editor')],
  document_count: 3,
  size_bytes: 2_400_000,
  created_at: '2026-11-15T09:00:00Z',
  ownerless: true,
  drive_mounts: { count: 0, statuses: { up_to_date: 0, syncing: 0, delayed: 0, suspended: 0 } },
}
const BOB_IN_ARCHIVES: KnowledgeBaseMember = {
  ...kbMember('Bob', 'reader', '2026-12-09T10:00:00Z'),
  email: BOB.email,
}
const BOB_USER = { id: BOB.user_id, email: BOB.email }
const MY_BASES: KnowledgeBaseSummary[] = []

/** Bob, Admin of Acme: `knowledge_bases:administer`, member of no base. */
function renderAdmin(onChanged = vi.fn()) {
  render(<AdminKnowledgeBasesPanel orgId="org-acme" currentUser={BOB_USER} onChanged={onChanged} />)
  return onChanged
}

const base = (name: string) =>
  within(screen.getByRole('list', { name: "Toutes les bases de l'organisation" })).getByRole(
    'listitem',
    { name },
  )

beforeEach(() => setCsrfToken('csrf-bob'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('AdminKnowledgeBasesPanel', () => {
  it('nombre et statuts des branchements, aucun nom', async () => {
    // AC-17 (FR-16). Were the server to send a name by mistake, it would not be shown either.
    const mounted = {
      ...CONTRATS,
      drive_mounts: {
        count: 4,
        statuses: { up_to_date: 2, syncing: 0, delayed: 1, suspended: 1 },
        folder_names: ['Licenciements 2026'],
        mounts: [{ folder_name: 'Licenciements 2026', holder: { name: 'Titulaire secret' } }],
      },
    }
    const one = {
      ...ARCHIVES,
      drive_mounts: {
        count: 1,
        statuses: { up_to_date: 0, syncing: 1, delayed: 0, suspended: 0 },
      },
    }
    const none = { ...CONTRATS, id: 'kb-rh', name: 'RH' }
    mockFetch({ 'GET /api/knowledge-bases/administration': json([mounted, one, none]) })
    renderAdmin()

    expect(await screen.findByRole('listitem', { name: 'Contrats' })).toHaveTextContent(
      'Dossiers Drive branchés : 4 (À jour : 2, Retardé : 1, Suspendu : 1)',
    )
    expect(base('Archives')).toHaveTextContent(
      'Dossiers Drive branchés : 1 (Synchronisation en cours : 1)',
    )
    expect(within(base('RH')).getByText('Dossiers Drive branchés : 0')).toBeInTheDocument()
    expect(document.body.innerHTML).not.toMatch(/Licenciements|secret/)
    // Managing is neither mounting nor reading: no action on the folders is offered here.
    expect(
      screen.queryByRole('button', { name: /Brancher|Resynchroniser|Reprendre|fichiers/ }),
    ).not.toBeInTheDocument()
  })

  it('toutes les bases, badge sans propriétaire, aucun nom de document', async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases/administration': json([CONTRATS, ARCHIVES]),
    })
    renderAdmin()

    expect(screen.getByText('Chargement de toutes les bases…')).toBeInTheDocument()
    const contrats = await screen.findByRole('listitem', { name: 'Contrats' })
    expect(contrats).toHaveTextContent('Standard')
    expect(contrats).toHaveTextContent('12 documents')
    expect(contrats).toHaveTextContent('5 Mo')
    expect(contrats).toHaveTextContent('Créée le 1 décembre 2026')
    expect(within(contrats).queryByText('Sans propriétaire')).not.toBeInTheDocument()
    const contratsMembers = within(contrats).getByRole('list', { name: 'Membres de Contrats' })
    expect(within(contratsMembers).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Carole · carole@acme.test · Propriétaire de base',
      'Eve · eve@acme.test · Lecteur',
    ])

    const archives = base('Archives')
    expect(within(archives).getByText('Sans propriétaire')).toBeInTheDocument()
    expect(archives).toHaveTextContent('Confidentiel')
    expect(archives).toHaveTextContent('3 documents')
    expect(archives).toHaveTextContent('2,3 Mo')

    // Metadata only (FR-10): no document, no way to read the content of a base from here.
    expect(callsTo(spy, 'GET /api/knowledge-bases/administration')[0].headers.get(
      'X-Organization-Id',
    )).toBe('org-acme')
    expect(spy).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(screen.queryByText(/\.pdf|\.docx/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Ouvrir|Documents|Rechercher/ })).not.toBeInTheDocument()
  })

  it("avertissement avant de s'ajouter : visible par tous les membres et inscrit au journal", async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases/administration': [
        json([CONTRATS, ARCHIVES]),
        json([CONTRATS, { ...ARCHIVES, members: [...ARCHIVES.members, BOB_IN_ARCHIVES] }]),
      ],
      'POST /api/knowledge-bases/kb-archives/members': json(BOB_IN_ARCHIVES, 201),
    })
    const onChanged = renderAdmin()
    await screen.findByRole('listitem', { name: 'Archives' })

    await userEvent.click(
      within(base('Archives')).getByRole('button', { name: "M'ajouter à la base Archives" }),
    )

    // The warning comes BEFORE anything is sent.
    const warning = within(base('Archives')).getByRole('alertdialog', {
      name: "M'ajouter à la base Archives",
    })
    expect(warning).toHaveTextContent(
      'Votre ajout sera visible par tous les membres de la base et inscrit au journal.',
    )
    expect(callsTo(spy, 'POST /api/knowledge-bases/kb-archives/members')).toHaveLength(0)
    const role = within(warning).getByRole('combobox', { name: 'Mon rôle dans la base' })
    expect(within(role).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Lecteur',
      'Éditeur',
      'Propriétaire de base',
    ])
    expect(role).toHaveValue('reader')

    // Cancel: nothing sent.
    await userEvent.click(within(warning).getByRole('button', { name: 'Annuler' }))
    expect(within(base('Archives')).queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(callsTo(spy, 'POST /api/knowledge-bases/kb-archives/members')).toHaveLength(0)

    await userEvent.click(
      within(base('Archives')).getByRole('button', { name: "M'ajouter à la base Archives" }),
    )
    await userEvent.selectOptions(
      within(base('Archives')).getByRole('combobox', { name: 'Mon rôle dans la base' }),
      'Lecteur',
    )
    await userEvent.click(
      within(base('Archives')).getByRole('button', { name: 'Confirmer mon ajout' }),
    )

    // Listed with the mention (FR-12), and no more offered once a member.
    expect(
      await within(base('Archives')).findByText(/s'est ajouté en tant qu'administrateur le/),
    ).toBeInTheDocument()
    const [add] = callsTo(spy, 'POST /api/knowledge-bases/kb-archives/members')
    expect(add.body).toEqual({ email: 'bob@acme.test', role: 'reader' })
    expect(add.headers.get('X-CSRF-Token')).toBe('csrf-bob')
    expect(add.headers.get('X-Organization-Id')).toBe('org-acme')
    expect(
      within(base('Archives')).queryByRole('button', { name: "M'ajouter à la base Archives" }),
    ).not.toBeInTheDocument()
    expect(onChanged).toHaveBeenCalledTimes(1)
  })

  it('suppression avec confirmation explicite', async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases/administration': [json([CONTRATS, ARCHIVES]), json([CONTRATS])],
      'DELETE /api/knowledge-bases/kb-archives': noContent(),
    })
    const onChanged = renderAdmin()
    await screen.findByRole('listitem', { name: 'Archives' })

    await userEvent.click(
      within(base('Archives')).getByRole('button', { name: 'Supprimer la base Archives' }),
    )
    const confirm = within(base('Archives')).getByRole('alertdialog', {
      name: 'Supprimer la base Archives',
    })
    expect(confirm).toHaveTextContent(
      'La base « Archives », ses 3 documents, leurs originaux et leurs passages seront supprimés définitivement.',
    )
    expect(callsTo(spy, 'DELETE /api/knowledge-bases/kb-archives')).toHaveLength(0)
    await userEvent.click(within(confirm).getByRole('button', { name: 'Annuler' }))
    expect(callsTo(spy, 'DELETE /api/knowledge-bases/kb-archives')).toHaveLength(0)

    await userEvent.click(
      within(base('Archives')).getByRole('button', { name: 'Supprimer la base Archives' }),
    )
    await userEvent.click(
      within(base('Archives')).getByRole('button', { name: 'Confirmer la suppression' }),
    )

    expect(await screen.findByRole('status')).toHaveTextContent('Base « Archives » supprimée.')
    expect(screen.queryByRole('listitem', { name: 'Archives' })).not.toBeInTheDocument()
    expect(base('Contrats')).toBeInTheDocument()
    expect(callsTo(spy, 'DELETE /api/knowledge-bases/kb-archives')[0].headers.get(
      'X-CSRF-Token',
    )).toBe('csrf-bob')
    expect(onChanged).toHaveBeenCalledTimes(1)
  })

  it('désigner un Propriétaire de base', async () => {
    const eveOwner = { ...ARCHIVES.members[0], role: 'owner' as const }
    const alice = kbMember('Alice', 'owner')
    const spy = mockFetch({
      'GET /api/knowledge-bases/administration': [
        json([CONTRATS, ARCHIVES]),
        json([CONTRATS, { ...ARCHIVES, members: [eveOwner], ownerless: false }]),
        json([
          { ...CONTRATS, members: [...CONTRATS.members, alice] },
          { ...ARCHIVES, members: [eveOwner], ownerless: false },
        ]),
      ],
      // Eve is already a member of Archives: her role changes.
      'PUT /api/knowledge-bases/kb-archives/members/u-eve': json(eveOwner),
      // Alice is not a member of Contrats: she is added as its Owner.
      'POST /api/knowledge-bases/kb-contrats/members': [
        apiError(422, 'member_not_eligible'),
        json(alice, 201),
      ],
    })
    renderAdmin()
    await screen.findByRole('listitem', { name: 'Archives' })

    await userEvent.type(
      within(base('Archives')).getByRole('textbox', {
        name: 'Email du Propriétaire de base à désigner',
      }),
      ' EVE@acme.test ',
    )
    await userEvent.click(
      within(base('Archives')).getByRole('button', { name: 'Désigner Propriétaire de base' }),
    )

    await vi.waitFor(() =>
      expect(within(base('Archives')).queryByText('Sans propriétaire')).not.toBeInTheDocument(),
    )
    expect(callsTo(spy, 'PUT /api/knowledge-bases/kb-archives/members/u-eve')[0].body).toEqual({
      role: 'owner',
    })
    expect(screen.getByRole('status')).toHaveTextContent(
      'eve@acme.test est Propriétaire de base de « Archives ».',
    )

    // A person who may not join the base: the server's refusal, translated (FR-6).
    const email = within(base('Contrats')).getByRole('textbox', {
      name: 'Email du Propriétaire de base à désigner',
    })
    await userEvent.type(email, 'dave@acme.test')
    await userEvent.click(
      within(base('Contrats')).getByRole('button', { name: 'Désigner Propriétaire de base' }),
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('member_not_eligible'))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()

    await userEvent.clear(email)
    await userEvent.type(email, 'alice@acme.test')
    await userEvent.click(
      within(base('Contrats')).getByRole('button', { name: 'Désigner Propriétaire de base' }),
    )
    expect(
      await within(base('Contrats')).findByText('Alice · alice@acme.test · Propriétaire de base'),
    ).toBeInTheDocument()
    expect(callsTo(spy, 'POST /api/knowledge-bases/kb-contrats/members')[1].body).toEqual({
      email: 'alice@acme.test',
      role: 'owner',
    })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('se désigner soi-même : même avertissement', async () => {
    const bobOwner = { ...BOB_IN_ARCHIVES, role: 'owner' as const }
    const spy = mockFetch({
      'GET /api/knowledge-bases/administration': [
        json([ARCHIVES]),
        json([{ ...ARCHIVES, members: [...ARCHIVES.members, bobOwner], ownerless: false }]),
      ],
      'POST /api/knowledge-bases/kb-archives/members': json(bobOwner, 201),
    })
    renderAdmin()
    await screen.findByRole('listitem', { name: 'Archives' })

    await userEvent.type(
      within(base('Archives')).getByRole('textbox', {
        name: 'Email du Propriétaire de base à désigner',
      }),
      'Bob@Acme.test',
    )
    await userEvent.click(
      within(base('Archives')).getByRole('button', { name: 'Désigner Propriétaire de base' }),
    )
    expect(within(base('Archives')).getByRole('alertdialog')).toHaveTextContent(
      'Votre ajout sera visible par tous les membres de la base et inscrit au journal.',
    )
    expect(callsTo(spy, 'POST /api/knowledge-bases/kb-archives/members')).toHaveLength(0)

    await userEvent.click(
      within(base('Archives')).getByRole('button', { name: 'Confirmer mon ajout' }),
    )
    await vi.waitFor(() =>
      expect(callsTo(spy, 'POST /api/knowledge-bases/kb-archives/members')).toHaveLength(1),
    )
    expect(callsTo(spy, 'POST /api/knowledge-bases/kb-archives/members')[0].body).toEqual({
      email: 'bob@acme.test',
      role: 'owner',
    })
  })

  it('changer le niveau', async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases/administration': [
        json([CONTRATS, ARCHIVES]),
        json([{ ...CONTRATS, level: 'confidential' }, ARCHIVES]),
      ],
      'PUT /api/knowledge-bases/kb-contrats/level': json({ ...CONTRATS, level: 'confidential' }),
    })
    const onChanged = renderAdmin()
    await screen.findByRole('listitem', { name: 'Contrats' })

    const select = within(base('Contrats')).getByRole('combobox', { name: 'Niveau de Contrats' })
    expect(select).toHaveValue('standard')
    const change = within(base('Contrats')).getByRole('button', {
      name: 'Changer le niveau de Contrats',
    })
    expect(change).toBeDisabled()

    await userEvent.selectOptions(select, 'Confidentiel')
    await userEvent.click(change)

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Niveau de « Contrats » : Confidentiel.',
    )
    expect(callsTo(spy, 'PUT /api/knowledge-bases/kb-contrats/level')[0].body).toEqual({
      level: 'confidential',
    })
    expect(within(base('Contrats')).getByRole('combobox', { name: 'Niveau de Contrats' })).toHaveValue(
      'confidential',
    )
    expect(onChanged).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['permission_denied', 403],
    ['knowledge_base_not_found', 404],
  ])('refus du serveur : message propre au code [%s]', async (code, status) => {
    mockFetch({
      'GET /api/knowledge-bases/administration': json([CONTRATS]),
      'PUT /api/knowledge-bases/kb-contrats/level': apiError(status, code),
    })
    renderAdmin()
    await screen.findByRole('listitem', { name: 'Contrats' })

    await userEvent.selectOptions(
      within(base('Contrats')).getByRole('combobox', { name: 'Niveau de Contrats' }),
      'Confidentiel',
    )
    await userEvent.click(
      within(base('Contrats')).getByRole('button', { name: 'Changer le niveau de Contrats' }),
    )

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor(code))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
  })

  it('état vide et erreur de chargement', async () => {
    mockFetch({ 'GET /api/knowledge-bases/administration': json([]) })
    const { unmount } = render(
      <AdminKnowledgeBasesPanel orgId="org-acme" currentUser={BOB_USER} onChanged={vi.fn()} />,
    )
    expect(
      await screen.findByText("Aucune base dans l'organisation pour l'instant."),
    ).toBeInTheDocument()
    unmount()
    vi.restoreAllMocks()

    mockFetch({ 'GET /api/knowledge-bases/administration': apiError(403, 'permission_denied') })
    renderAdmin()
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('permission_denied'))
  })

  it('absent sans knowledge_bases:administer', async () => {
    // Carole, Member: her bases only, no administration view and no request for it.
    const spy = mockFetch({ 'GET /api/knowledge-bases': json(MY_BASES) })
    const { unmount } = render(
      <KnowledgeBasesPanel organization={AS_MEMBER} currentUser={BOB_USER} />,
    )
    await screen.findByText("Aucune base pour l'instant.")
    expect(
      screen.queryByRole('heading', { name: "Toutes les bases de l'organisation" }),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Gestion' })).not.toBeInTheDocument()
    expect(callsTo(spy, 'GET /api/knowledge-bases/administration')).toHaveLength(0)
    unmount()
    vi.restoreAllMocks()

    // Bob, Admin: both; adding himself reloads his own bases too.
    const archives: KnowledgeBaseSummary = {
      id: ARCHIVES.id,
      name: ARCHIVES.name,
      level: ARCHIVES.level,
      my_role: 'reader',
      document_count: 3,
    }
    const adminSpy = mockFetch({
      'GET /api/knowledge-bases': [json(MY_BASES), json([archives])],
      'GET /api/knowledge-bases/administration': [
        json([ARCHIVES]),
        json([{ ...ARCHIVES, members: [...ARCHIVES.members, BOB_IN_ARCHIVES] }]),
      ],
      'POST /api/knowledge-bases/kb-archives/members': json(BOB_IN_ARCHIVES, 201),
    })
    render(<KnowledgeBasesPanel organization={AS_ADMIN} currentUser={BOB_USER} />)
    await userEvent.click(screen.getByRole('button', { name: 'Gestion' }))
    expect(
      await screen.findByRole('heading', { name: "Toutes les bases de l'organisation" }),
    ).toBeInTheDocument()
    await userEvent.click(
      await screen.findByRole('button', { name: "M'ajouter à la base Archives" }),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer mon ajout' }))

    await userEvent.click(screen.getByRole('button', { name: 'Mes bases' }))
    const mine = await screen.findByRole('table', { name: 'Mes bases' })
    expect(within(mine).getByRole('row', { name: /Archives/ })).toHaveTextContent('Lecteur')
    expect(callsTo(adminSpy, 'GET /api/knowledge-bases')).toHaveLength(2)
  })
})
