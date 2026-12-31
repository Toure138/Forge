import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type KnowledgeBaseDetail,
  type KnowledgeBaseLevel,
  type KnowledgeBaseMember,
  type KnowledgeBasePermission,
  setCsrfToken,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatDate } from '../../lib/format'
import { apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { MembersSection } from './MembersSection'

const ALICE: KnowledgeBaseMember = {
  user_id: 'u-alice',
  name: 'Alice',
  email: 'alice@acme.test',
  role: 'owner',
  added_as_admin_at: null,
}
/** AC-17: Bob, Admin of Acme, added himself as a Reader of the base. */
const BOB: KnowledgeBaseMember = {
  user_id: 'u-bob',
  name: 'Bob',
  email: 'bob@acme.test',
  role: 'reader',
  added_as_admin_at: '2026-12-03T10:00:00Z',
}
const CAROLE: KnowledgeBaseMember = {
  user_id: 'u-carole',
  name: 'Carole',
  email: 'carole@acme.test',
  role: 'editor',
  added_as_admin_at: null,
}
const ERIN: KnowledgeBaseMember = {
  user_id: 'u-erin',
  name: 'Erin',
  email: 'erin@acme.test',
  role: 'editor',
  added_as_admin_at: null,
}

const BASE = '/api/knowledge-bases/kb-rh'
const MEMBERS = `GET ${BASE}/members`
const OWNER: KnowledgeBasePermission[] = ['kb:manage', 'kb:read', 'kb:write']
const EDITOR: KnowledgeBasePermission[] = ['kb:read', 'kb:write']
const READER: KnowledgeBasePermission[] = ['kb:read']

const DETAIL = (level: KnowledgeBaseLevel): KnowledgeBaseDetail => ({
  id: 'kb-rh',
  name: 'RH',
  level,
  my_role: 'owner',
  document_count: 3,
  created_at: '2026-12-01T09:00:00Z',
  permissions: OWNER,
})

/** `me`: the signed-in user; by default someone who is not in the lists of these tests. */
function renderSection(
  permissions: KnowledgeBasePermission[],
  level: KnowledgeBaseLevel = 'standard',
  me = 'u-someone',
) {
  const onChanged = vi.fn()
  const onLeft = vi.fn()
  const view = render(
    <MembersSection
      orgId="org-acme"
      kbId="kb-rh"
      baseName="RH"
      level={level}
      permissions={permissions}
      currentUserId={me}
      onChanged={onChanged}
      onLeft={onLeft}
    />,
  )
  return { ...view, onChanged, onLeft }
}

const SELF_WARNING =
  "Vous allez quitter la base « RH ». Vous n'y aurez plus accès, sauf si un Propriétaire de base vous y ajoute à nouveau."


const table = () => screen.getByRole('table', { name: 'Membres de la base' })
const row = (name: string) => within(table()).getByRole('row', { name: new RegExp(name) })
const levelSection = () => screen.getByRole('region', { name: 'Niveau' })

beforeEach(() => setCsrfToken('csrf-alice'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('MembersSection', () => {
  it("mention s'est ajouté en tant qu'administrateur le …", async () => {
    const spy = mockFetch({ [MEMBERS]: json([ALICE, BOB]) })
    renderSection(READER)

    expect(screen.getByText('Chargement des membres…')).toBeInTheDocument()
    await screen.findByRole('table', { name: 'Membres de la base' })
    // AC-17: « Bob — Lecteur — s'est ajouté en tant qu'administrateur », with the date.
    expect(row('Bob')).toHaveTextContent('Bob')
    expect(row('Bob')).toHaveTextContent('bob@acme.test')
    expect(row('Bob')).toHaveTextContent('Lecteur')
    expect(row('Bob')).toHaveTextContent(
      `s'est ajouté en tant qu'administrateur le ${formatDate(BOB.added_as_admin_at ?? '')}`,
    )
    expect(row('Alice')).toHaveTextContent('Propriétaire de base')
    expect(row('Alice')).not.toHaveTextContent('administrateur')
    const [list] = callsTo(spy, MEMBERS)
    expect(list.headers.get('X-Organization-Id')).toBe('org-acme')
  })

  it('ajout par email, changement de rôle, retrait, selon les permissions de la base', async () => {
    const spy = mockFetch({
      [MEMBERS]: [
        json([ALICE, BOB, CAROLE]),
        json([ALICE, BOB, CAROLE, ERIN]),
        json([ALICE, { ...BOB, role: 'editor' }, CAROLE, ERIN]),
        json([ALICE, { ...BOB, role: 'editor' }, ERIN]),
      ],
      [`POST ${BASE}/members`]: json(ERIN, 201),
      [`PUT ${BASE}/members/u-bob`]: json({ ...BOB, role: 'editor' }),
      [`DELETE ${BASE}/members/u-carole`]: noContent(),
    })
    const { onChanged } = renderSection(OWNER)
    await screen.findByRole('table', { name: 'Membres de la base' })

    // Add by email: nothing is sent without an address.
    const add = screen.getByRole('form', { name: 'Ajouter un membre' })
    await userEvent.click(within(add).getByRole('button', { name: 'Ajouter à la base' }))
    expect(screen.getByRole('alert')).toHaveTextContent(
      "Saisissez l'adresse email de la personne à ajouter.",
    )
    expect(callsTo(spy, `POST ${BASE}/members`)).toHaveLength(0)

    const role = within(add).getByLabelText('Rôle dans la base')
    // Least access by default.
    expect(role).toHaveValue('reader')
    await userEvent.type(within(add).getByLabelText('Email de la personne à ajouter'), ' Erin@Acme.test ')
    await userEvent.selectOptions(role, 'editor')
    await userEvent.click(within(add).getByRole('button', { name: 'Ajouter à la base' }))

    expect(await within(table()).findByRole('row', { name: /Erin/ })).toBeInTheDocument()
    const [post] = callsTo(spy, `POST ${BASE}/members`)
    expect(post.body).toEqual({ email: 'erin@acme.test', role: 'editor' })
    expect(post.headers.get('X-CSRF-Token')).toBe('csrf-alice')
    expect(post.headers.get('X-Organization-Id')).toBe('org-acme')
    expect(screen.getByRole('status', { name: 'Membres' })).toHaveTextContent(
      'erin@acme.test a été ajouté à la base.',
    )
    expect(within(add).getByLabelText('Email de la personne à ajouter')).toHaveValue('')
    expect(onChanged).toHaveBeenCalledTimes(1)

    // Change of role: the button comes with another role (spec 046, FR-9).
    expect(screen.queryByRole('button', { name: /^Changer le rôle/ })).not.toBeInTheDocument()
    await userEvent.selectOptions(within(row('Bob')).getByLabelText('Rôle de Bob'), 'editor')
    await userEvent.click(within(row('Bob')).getByRole('button', { name: 'Changer le rôle de Bob' }))

    await vi.waitFor(() => expect(row('Bob')).toHaveTextContent('Bob'))
    await vi.waitFor(() => expect(callsTo(spy, MEMBERS)).toHaveLength(3))
    const [put] = callsTo(spy, `PUT ${BASE}/members/u-bob`)
    expect(put.body).toEqual({ role: 'editor' })
    expect(put.headers.get('X-CSRF-Token')).toBe('csrf-alice')
    expect(within(row('Bob')).getByLabelText('Rôle de Bob')).toHaveValue('editor')
    expect(onChanged).toHaveBeenCalledTimes(2)

    // Removal, after an explicit confirmation.
    await userEvent.click(
      within(row('Carole')).getByRole('button', { name: 'Retirer Carole de la base' }),
    )
    const confirm = screen.getByRole('alertdialog', { name: 'Retirer Carole de la base' })
    expect(confirm).toHaveTextContent(
      'Carole perdra immédiatement son accès aux documents de la base.',
    )
    await userEvent.click(within(confirm).getByRole('button', { name: 'Annuler' }))
    expect(callsTo(spy, `DELETE ${BASE}/members/u-carole`)).toHaveLength(0)

    await userEvent.click(screen.getByRole('button', { name: 'Retirer Carole de la base' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer le retrait' }))

    await vi.waitFor(() =>
      expect(within(table()).queryByRole('row', { name: /Carole/ })).not.toBeInTheDocument(),
    )
    const [removal] = callsTo(spy, `DELETE ${BASE}/members/u-carole`)
    expect(removal.headers.get('X-CSRF-Token')).toBe('csrf-alice')
    expect(onChanged).toHaveBeenCalledTimes(3)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it.each([
    ['already_a_member', 409],
    ['member_not_eligible', 422],
  ])("ajout refusé : message propre au code [%s]", async (code, status) => {
    const spy = mockFetch({
      [MEMBERS]: json([ALICE]),
      [`POST ${BASE}/members`]: apiError(status, code),
    })
    const { onChanged } = renderSection(OWNER)
    await screen.findByRole('table', { name: 'Membres de la base' })

    await userEvent.type(screen.getByLabelText('Email de la personne à ajouter'), 'dave@acme.test')
    await userEvent.click(screen.getByRole('button', { name: 'Ajouter à la base' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor(code))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(callsTo(spy, `POST ${BASE}/members`)).toHaveLength(1)
    // What was typed stays, for a new try.
    expect(screen.getByLabelText('Email de la personne à ajouter')).toHaveValue('dave@acme.test')
    expect(onChanged).not.toHaveBeenCalled()
  })

  it("aide de l'ajout : un Invité ne peut être que Lecteur", async () => {
    // Spec 009 (FR-15): said before the refusal, which cannot tell who is a Guest.
    mockFetch({ [MEMBERS]: json([ALICE]) })
    renderSection(OWNER)
    await screen.findByRole('table', { name: 'Membres de la base' })

    expect(screen.getByLabelText('Rôle dans la base')).toHaveAccessibleDescription(
      "Un Invité de l'organisation ne peut être que Lecteur. Il interroge la base avec les assistants partagés avec lui, sans voir la liste des documents ni les télécharger.",
    )
  })

  it('dernier Propriétaire de base : message du refus', async () => {
    const spy = mockFetch({
      [MEMBERS]: json([ALICE, BOB]),
      [`PUT ${BASE}/members/u-alice`]: apiError(409, 'last_knowledge_base_owner'),
      [`DELETE ${BASE}/members/u-alice`]: apiError(409, 'last_knowledge_base_owner'),
    })
    const { onChanged } = renderSection(OWNER)
    await screen.findByRole('table', { name: 'Membres de la base' })

    await userEvent.selectOptions(within(row('Alice')).getByLabelText('Rôle de Alice'), 'editor')
    await userEvent.click(within(row('Alice')).getByRole('button', { name: 'Changer le rôle de Alice' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      messageFor('last_knowledge_base_owner'),
    )
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(callsTo(spy, `PUT ${BASE}/members/u-alice`)[0].body).toEqual({ role: 'editor' })
    // Nothing changed: the list is read again and shows the role kept by the server.
    await vi.waitFor(() => expect(callsTo(spy, MEMBERS)).toHaveLength(2))
    await vi.waitFor(() =>
      expect(within(row('Alice')).getByLabelText('Rôle de Alice')).toHaveValue('owner'),
    )

    await userEvent.click(within(row('Alice')).getByRole('button', { name: 'Retirer Alice de la base' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer le retrait' }))
    await vi.waitFor(() => expect(callsTo(spy, `DELETE ${BASE}/members/u-alice`)).toHaveLength(1))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      messageFor('last_knowledge_base_owner'),
    )
    expect(row('Alice')).toBeInTheDocument()
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('retrait de soi : confirmation propre', async () => {
    // T084: Alice, Owner of the base, removes her own membership (another Owner remains).
    const spy = mockFetch({
      [MEMBERS]: json([ALICE, { ...BOB, role: 'owner' }]),
      [`DELETE ${BASE}/members/u-alice`]: noContent(),
    })
    const { onChanged, onLeft } = renderSection(OWNER, 'standard', 'u-alice')
    await screen.findByRole('table', { name: 'Membres de la base' })

    await userEvent.click(within(row('Alice')).getByRole('button', { name: 'Retirer Alice de la base' }))

    const confirm = screen.getByRole('alertdialog', { name: 'Quitter la base RH' })
    expect(confirm).toHaveTextContent(SELF_WARNING)
    expect(confirm).not.toHaveTextContent('perdra immédiatement son accès')
    await userEvent.click(within(confirm).getByRole('button', { name: 'Annuler' }))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(callsTo(spy, `DELETE ${BASE}/members/u-alice`)).toHaveLength(0)

    await userEvent.click(screen.getByRole('button', { name: 'Retirer Alice de la base' }))
    await userEvent.click(
      within(screen.getByRole('alertdialog', { name: 'Quitter la base RH' })).getByRole('button', {
        name: 'Quitter la base',
      }),
    )

    await vi.waitFor(() => expect(onLeft).toHaveBeenCalledTimes(1))
    const [removal] = callsTo(spy, `DELETE ${BASE}/members/u-alice`)
    expect(removal.headers.get('X-CSRF-Token')).toBe('csrf-alice')
    // The base is no longer mine: nothing of it is read again, no error is shown.
    expect(callsTo(spy, MEMBERS)).toHaveLength(1)
    expect(onChanged).not.toHaveBeenCalled()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('retrait de soi refusé : message du refus, la base reste ouverte', async () => {
    const spy = mockFetch({
      [MEMBERS]: json([ALICE, BOB]),
      [`DELETE ${BASE}/members/u-alice`]: apiError(409, 'last_knowledge_base_owner'),
    })
    const { onChanged, onLeft } = renderSection(OWNER, 'standard', 'u-alice')
    await screen.findByRole('table', { name: 'Membres de la base' })

    await userEvent.click(within(row('Alice')).getByRole('button', { name: 'Retirer Alice de la base' }))
    await userEvent.click(screen.getByRole('button', { name: 'Quitter la base' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      messageFor('last_knowledge_base_owner'),
    )
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    await vi.waitFor(() => expect(callsTo(spy, MEMBERS)).toHaveLength(2))
    expect(row('Alice')).toBeInTheDocument()
    expect(onLeft).not.toHaveBeenCalled()
    expect(onChanged).not.toHaveBeenCalled()
  })

  it("retrait d'un autre membre : inchangé", async () => {
    // Alice is the signed-in user; removing Carole is the usual removal.
    const spy = mockFetch({
      [MEMBERS]: [json([ALICE, CAROLE]), json([ALICE])],
      [`DELETE ${BASE}/members/u-carole`]: noContent(),
    })
    const { onChanged, onLeft } = renderSection(OWNER, 'standard', 'u-alice')
    await screen.findByRole('table', { name: 'Membres de la base' })

    await userEvent.click(
      within(row('Carole')).getByRole('button', { name: 'Retirer Carole de la base' }),
    )
    const confirm = screen.getByRole('alertdialog', { name: 'Retirer Carole de la base' })
    expect(confirm).toHaveTextContent(
      'Carole perdra immédiatement son accès aux documents de la base.',
    )
    expect(confirm).not.toHaveTextContent('Vous allez quitter')
    await userEvent.click(within(confirm).getByRole('button', { name: 'Confirmer le retrait' }))

    await vi.waitFor(() =>
      expect(within(table()).queryByRole('row', { name: /Carole/ })).not.toBeInTheDocument(),
    )
    expect(callsTo(spy, `DELETE ${BASE}/members/u-carole`)).toHaveLength(1)
    expect(callsTo(spy, MEMBERS)).toHaveLength(2)
    expect(screen.getByRole('status', { name: 'Membres' })).toHaveTextContent(
      'Carole a été retiré de la base.',
    )
    expect(onChanged).toHaveBeenCalledTimes(1)
    expect(onLeft).not.toHaveBeenCalled()
  })

  it('changement de niveau confirmé', async () => {
    const spy = mockFetch({
      [MEMBERS]: json([ALICE]),
      [`PUT ${BASE}/level`]: json(DETAIL('confidential')),
    })
    const { onChanged } = renderSection(OWNER, 'standard')
    await screen.findByRole('table', { name: 'Membres de la base' })

    expect(levelSection()).toHaveTextContent('Niveau actuel : Standard')
    const select = within(levelSection()).getByLabelText('Nouveau niveau')
    const change = within(levelSection()).getByRole('button', { name: 'Changer le niveau' })
    expect(change).toBeDisabled()
    await userEvent.selectOptions(select, 'confidential')
    await userEvent.click(change)

    // Nothing is sent before the confirmation, which says what changes.
    const confirm = screen.getByRole('alertdialog', { name: 'Changer le niveau de la base' })
    expect(confirm).toHaveTextContent('Standard → Confidentiel')
    expect(confirm).toHaveTextContent(
      "La base ne pourra plus être interrogée qu'avec les modèles permis pour les bases confidentielles, dès le prochain message de chaque conversation.",
    )
    await userEvent.click(within(confirm).getByRole('button', { name: 'Annuler' }))
    expect(callsTo(spy, `PUT ${BASE}/level`)).toHaveLength(0)
    expect(levelSection()).toHaveTextContent('Niveau actuel : Standard')

    await userEvent.selectOptions(within(levelSection()).getByLabelText('Nouveau niveau'), 'confidential')
    await userEvent.click(within(levelSection()).getByRole('button', { name: 'Changer le niveau' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer le changement' }))

    await vi.waitFor(() =>
      expect(levelSection()).toHaveTextContent('Niveau actuel : Confidentiel'),
    )
    const [put] = callsTo(spy, `PUT ${BASE}/level`)
    expect(put.body).toEqual({ level: 'confidential' })
    expect(put.headers.get('X-CSRF-Token')).toBe('csrf-alice')
    expect(screen.getByRole('status', { name: 'Niveau' })).toHaveTextContent(
      'Niveau de la base : Confidentiel.',
    )
    expect(onChanged).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })

  it('changement de niveau refusé : message propre au code', async () => {
    mockFetch({
      [MEMBERS]: json([ALICE]),
      [`PUT ${BASE}/level`]: apiError(403, 'permission_denied'),
    })
    const { onChanged } = renderSection(OWNER, 'confidential')
    await screen.findByRole('table', { name: 'Membres de la base' })

    await userEvent.selectOptions(within(levelSection()).getByLabelText('Nouveau niveau'), 'standard')
    await userEvent.click(within(levelSection()).getByRole('button', { name: 'Changer le niveau' }))
    const confirm = screen.getByRole('alertdialog', { name: 'Changer le niveau de la base' })
    expect(confirm).toHaveTextContent('Confidentiel → Standard')
    await userEvent.click(within(confirm).getByRole('button', { name: 'Confirmer le changement' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('permission_denied'))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(levelSection()).toHaveTextContent('Niveau actuel : Confidentiel')
    expect(onChanged).not.toHaveBeenCalled()
  })

  it.each([
    ['Lectrice', READER],
    ['Éditrice', EDITOR],
  ])('%s : liste seule', async (_who, permissions) => {
    mockFetch({ [MEMBERS]: json([ALICE, BOB, CAROLE]) })
    renderSection(permissions, 'confidential')
    await screen.findByRole('table', { name: 'Membres de la base' })

    expect(within(table()).getAllByRole('row')).toHaveLength(4)
    expect(row('Carole')).toHaveTextContent('Éditeur')
    // The level is shown, never offered for a change; no management at all.
    expect(levelSection()).toHaveTextContent('Niveau actuel : Confidentiel')
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'Ajouter un membre' })).not.toBeInTheDocument()
  })

  it.each([
    ['knowledge_base_not_found', 404],
    ['not_a_knowledge_base_member', 403],
  ])('liste en erreur : message propre au code [%s]', async (code, status) => {
    mockFetch({ [MEMBERS]: apiError(status, code) })
    renderSection(READER)

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor(code))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'Membres de la base' })).not.toBeInTheDocument()
  })

  it('noms et adresses affichés en texte brut', async () => {
    const hostile = { ...CAROLE, name: '<img src=x onerror=alert(1)>', email: '<b>x</b>@acme.test' }
    mockFetch({ [MEMBERS]: json([hostile]) })
    const { container } = renderSection(OWNER)

    expect(await screen.findByText(hostile.name)).toBeInTheDocument()
    expect(screen.getByText(hostile.email)).toBeInTheDocument()
    expect(container.querySelector('img, a, script, b')).toBeNull()
  })
})
