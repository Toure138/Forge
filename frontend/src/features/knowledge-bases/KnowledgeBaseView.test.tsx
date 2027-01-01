import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type Document,
  type DocumentPage,
  type KnowledgeBaseDetail,
  type KnowledgeBaseMember,
  type KnowledgeBasePermission,
  type KnowledgeBaseSummary,
  setCsrfToken,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { type FetchCall, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { AS_MEMBER, CAROLE, DRIVE_MOUNT, driveMounts } from '../../test/fixtures'
import { KnowledgeBaseView } from './KnowledgeBaseView'
import { KnowledgeBasesPanel } from './KnowledgeBasesPanel'

const CONTRATS: KnowledgeBaseDetail = {
  id: 'kb-contrats',
  name: 'Contrats',
  level: 'standard',
  my_role: 'owner',
  document_count: 2,
  created_at: '2026-12-01T09:00:00Z',
  permissions: ['kb:manage', 'kb:read', 'kb:write'],
}

const doc = (id: string, name: string, status: Document['status']): Document => ({
  id,
  name,
  media_type: 'pdf',
  size_bytes: 10_000,
  status,
  error_reason: null,
  page_count: null,
  created_at: '2026-12-09T10:00:00Z',
  indexed_at: status === 'indexed' ? '2026-12-09T10:01:00Z' : null,
  source: 'upload',
})

const pageOf = (items: Document[]): DocumentPage => {
  const counts = { pending: 0, processing: 0, indexed: 0, error: 0 }
  for (const item of items) counts[item.status] += 1
  return { items, next_before: null, counts }
}

const page = (statuses: [Document['status'], Document['status']]): DocumentPage =>
  pageOf([doc('doc-a', 'Contrat-A.pdf', statuses[0]), doc('doc-b', 'Contrat-B.pdf', statuses[1])])

const MEMBER = (name: string, role: KnowledgeBaseMember['role']): KnowledgeBaseMember => ({
  user_id: `u-${name.toLowerCase()}`,
  name,
  email: `${name.toLowerCase()}@acme.test`,
  role,
  added_as_admin_at: null,
})
const KB_MEMBERS = [MEMBER('Alice', 'owner'), MEMBER('Carole', 'editor'), MEMBER('Eve', 'reader')]

const BASE = 'GET /api/knowledge-bases/kb-contrats'
const LIST = 'GET /api/knowledge-bases/kb-contrats/documents'
const MEMBERS = 'GET /api/knowledge-bases/kb-contrats/members'
const MOUNTS = 'GET /api/knowledge-bases/kb-contrats/drive-mounts'
const UPLOAD = 'POST /api/knowledge-bases/kb-contrats/documents'

const LEAVE_WARNING =
  'Des dépôts sont en cours. Quitter maintenant annule les fichiers qui ne sont pas encore envoyés.'

const pdf = (name: string) => new File(['%PDF-1.7'], name, { type: 'application/pdf' })

/** A transfer that never ends, aborted like a real `fetch` when its signal is. */
function neverAnswered(call: FetchCall): Promise<Response> {
  return new Promise<Response>((_resolve, reject) => {
    call.signal?.addEventListener('abort', () =>
      reject(new DOMException('The operation was aborted.', 'AbortError')),
    )
  })
}

const resultTexts = () =>
  within(screen.getByRole('list', { name: 'Résultat du dépôt' }))
    .getAllByRole('listitem')
    .map((li) => li.textContent)

/** Lets the pending fetches and React updates settle, `ms` of fake time later. */
async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

const statusOf = (name: string) =>
  within(screen.getByRole('row', { name: new RegExp(name) })).getAllByRole('cell')[3].textContent

function renderView() {
  const onBack = vi.fn()
  const onGone = vi.fn()
  const onLeft = vi.fn()
  const view = render(
    <KnowledgeBaseView
      orgId="org-acme"
      kbId="kb-contrats"
      currentUserId={CAROLE.user_id}
      onBack={onBack}
      onGone={onGone}
      onLeft={onLeft}
      onDeleted={vi.fn()}
    />,
  )
  return { ...view, onBack, onGone, onLeft }
}

/** The base as seen with these permissions (the role shown decides nothing). */
const as = (
  permissions: KnowledgeBasePermission[],
  my_role: KnowledgeBaseDetail['my_role'],
): KnowledgeBaseDetail => ({ ...CONTRATS, my_role, permissions })

const READER: KnowledgeBasePermission[] = ['kb:read']
const EDITOR: KnowledgeBasePermission[] = ['kb:read', 'kb:write']

/** The three views (spec 046, FR-7). */
const show = (view: 'Documents' | 'Recherche' | 'Membres et niveau') =>
  userEvent.click(screen.getByRole('button', { name: view }))

/** All the views stay mounted: those not shown are hidden. */
const hidden = true

/** What is offered on the screen of a base, in any view, read from its roles and labels. */
function offered() {
  return {
    upload: screen.queryByRole('region', { name: 'Zone de dépôt', hidden }) !== null,
    filePicker: screen.queryByLabelText('Choisir des fichiers') !== null,
    deletion: screen.queryAllByRole('button', { name: /^Supprimer /, hidden }).length > 0,
    addMember: screen.queryByRole('form', { name: 'Ajouter un membre', hidden }) !== null,
    memberRoles: screen.queryAllByRole('combobox', { name: /^Rôle de /, hidden }).length > 0,
    memberRemoval: screen.queryAllByRole('button', { name: /^Retirer /, hidden }).length > 0,
    level: screen.queryByLabelText('Nouveau niveau') !== null,
    search: screen.queryByRole('search', { name: 'Recherche directe', hidden }) !== null,
    driveActions:
      screen.queryAllByRole('button', { name: /^(Brancher|Débrancher|Resynchroniser) /, hidden }).length > 0,
  }
}

async function openView(base: KnowledgeBaseDetail, routes: Parameters<typeof mockFetch>[0] = {}) {
  const spy = mockFetch({
    [BASE]: json(base),
    [LIST]: json(page(['indexed', 'indexed'])),
    [MOUNTS]: json(driveMounts(DRIVE_MOUNT)),
    [MEMBERS]: json(KB_MEMBERS),
    ...routes,
  })
  const view = renderView()
  await screen.findByRole('table', { name: 'Documents' })
  await screen.findByRole('table', { name: 'Membres de la base', hidden })
  await screen.findByRole('listitem', { name: 'Contrats partagés' })
  return { ...view, spy }
}

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  vi.useRealTimers()
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('KnowledgeBaseView', () => {
  it('statuts mis à jour sans recharger', async () => {
    vi.useFakeTimers()
    const spy = mockFetch({
      [BASE]: json(CONTRATS),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
      [LIST]: [
        json(page(['pending', 'pending'])),
        json(page(['processing', 'pending'])),
        json(page(['indexed', 'processing'])),
        json(page(['indexed', 'indexed'])),
      ],
    })
    renderView()
    await advance(0)

    expect(screen.getByRole('heading', { name: 'Contrats' })).toBeInTheDocument()
    expect(statusOf('Contrat-A')).toBe('En attente')
    expect(callsTo(spy, LIST)).toHaveLength(1)

    // Every 3 s while a document is `pending` or `processing`, without any action.
    await advance(2_999)
    expect(callsTo(spy, LIST)).toHaveLength(1)
    await advance(1)
    expect(callsTo(spy, LIST)).toHaveLength(2)
    expect(statusOf('Contrat-A')).toBe('En cours')
    expect(statusOf('Contrat-B')).toBe('En attente')

    await advance(3_000)
    expect(callsTo(spy, LIST)).toHaveLength(3)
    expect(statusOf('Contrat-A')).toBe('Prêt')
    expect(statusOf('Contrat-B')).toBe('En cours')

    await advance(3_000)
    expect(callsTo(spy, LIST)).toHaveLength(4)
    expect(statusOf('Contrat-B')).toBe('Prêt')
    expect(screen.getByRole('status', { name: 'Statuts des documents' })).toHaveTextContent(
      'Prêt : 2',
    )

    // Everything is indexed: no more requests.
    await advance(30_000)
    expect(callsTo(spy, LIST)).toHaveLength(4)
    expect(callsTo(spy, BASE)).toHaveLength(1)
    expect(callsTo(spy, MEMBERS)).toHaveLength(1)
  })

  it('rafraîchissement arrêté en quittant la base', async () => {
    vi.useFakeTimers()
    const spy = mockFetch({
      [BASE]: json(CONTRATS),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
      [LIST]: json(page(['pending', 'indexed'])),
    })
    const { unmount } = renderView()
    await advance(0)
    await advance(3_000)
    expect(callsTo(spy, LIST)).toHaveLength(2)

    unmount()
    await advance(30_000)
    expect(callsTo(spy, LIST)).toHaveLength(2)
  })

  it('une erreur passagère ne coupe pas le rafraîchissement', async () => {
    vi.useFakeTimers()
    const spy = mockFetch({
      [BASE]: json(CONTRATS),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
      [LIST]: [
        json(page(['pending', 'indexed'])),
        apiError(503, 'http_error'),
        json(page(['indexed', 'indexed'])),
      ],
    })
    renderView()
    await advance(0)
    await advance(3_000)

    // The last statuses stay shown, with a notice; the next refresh comes 3 s later.
    expect(statusOf('Contrat-A')).toBe('En attente')
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Les statuts ne peuvent pas être mis à jour pour le moment.',
    )
    await advance(3_000)
    expect(callsTo(spy, LIST)).toHaveLength(3)
    expect(statusOf('Contrat-A')).toBe('Prêt')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await advance(30_000)
    expect(callsTo(spy, LIST)).toHaveLength(3)
  })

  it('Lectrice : ni dépôt, ni suppression, ni gestion des membres, recherche proposée', async () => {
    const { spy } = await openView(as(READER, 'reader'))

    expect(screen.getByRole('heading', { name: 'Contrats' })).toBeInTheDocument()
    expect(offered()).toEqual({
      upload: false,
      filePicker: false,
      deletion: false,
      addMember: false,
      memberRoles: false,
      memberRemoval: false,
      level: false,
      search: true,
      driveActions: false,
    })
    // She still sees the documents, their statuses, the members and the level.
    expect(statusOf('Contrat-A')).toBe('Prêt')
    await show('Membres et niveau')
    expect(screen.getByRole('table', { name: 'Membres de la base' })).toHaveTextContent('Eve')
    expect(screen.getByRole('region', { name: 'Niveau' })).toHaveTextContent(
      'Niveau actuel : Standard',
    )
    expect(callsTo(spy, BASE)).toHaveLength(1)
  })

  it('selon les permissions de la base, jamais selon le rôle affiché', async () => {
    // A role that says « owner » with the permissions of a Reader: the permissions decide.
    await openView(as(READER, 'owner'))
    expect(offered()).toEqual({
      upload: false,
      filePicker: false,
      deletion: false,
      addMember: false,
      memberRoles: false,
      memberRemoval: false,
      level: false,
      search: true,
      driveActions: false,
    })
  })

  it('Éditrice : dépôt et suppression, pas de gestion', async () => {
    await openView(as(EDITOR, 'editor'))

    expect(offered()).toEqual({
      upload: true,
      filePicker: true,
      deletion: true,
      addMember: false,
      memberRoles: false,
      memberRemoval: false,
      level: false,
      search: true,
      driveActions: true,
    })
    expect(screen.getByText('Mon rôle : Éditeur')).toBeInTheDocument()
  })

  it('Propriétaire de base : tout est proposé', async () => {
    await openView(CONTRATS)

    expect(offered()).toEqual({
      upload: true,
      filePicker: true,
      deletion: true,
      addMember: true,
      memberRoles: true,
      memberRemoval: true,
      level: true,
      search: true,
      driveActions: true,
    })
  })

  it('après un dépôt, la liste des documents est relue', async () => {
    const created = doc('doc-c', 'Contrat-C.pdf', 'pending')
    const spy = mockFetch({
      [BASE]: json(as(EDITOR, 'editor')),
      [LIST]: [
        json(page(['indexed', 'indexed'])),
        json(pageOf([created, ...page(['indexed', 'indexed']).items])),
      ],
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
      'POST /api/knowledge-bases/kb-contrats/documents': json(created, 201),
    })
    renderView()
    await screen.findByRole('table', { name: 'Documents' })
    expect(callsTo(spy, LIST)).toHaveLength(1)

    await userEvent.upload(
      screen.getByLabelText('Choisir des fichiers'),
      new File(['%PDF-1.7'], 'Contrat-C.pdf', { type: 'application/pdf' }),
    )

    expect(await screen.findByRole('row', { name: /Contrat-C\.pdf/ })).toBeInTheDocument()
    expect(statusOf('Contrat-C')).toBe('En attente')
    expect(callsTo(spy, 'POST /api/knowledge-bases/kb-contrats/documents')).toHaveLength(1)
    expect(callsTo(spy, LIST)).toHaveLength(2)
    expect(callsTo(spy, LIST)[1].query.has('before')).toBe(false)
  })

  it('la recherche porte sur cette base', async () => {
    const { spy } = await openView(as(READER, 'reader'), {
      'POST /api/knowledge-bases/search': json({ drive_notice: null, hits: [] }),
    })

    await show('Recherche')
    await userEvent.type(screen.getByLabelText('Rechercher dans les documents'), 'préavis')
    await userEvent.click(screen.getByRole('button', { name: 'Rechercher' }))

    await vi.waitFor(() =>
      expect(screen.getByRole('status', { name: 'Recherche' })).toHaveTextContent(
        'Aucun passage ne correspond à votre recherche.',
      ),
    )
    expect(callsTo(spy, 'POST /api/knowledge-bases/search')[0].body).toEqual({
      query: 'préavis',
      knowledge_base_ids: ['kb-contrats'],
    })
  })

  it('nom de base piégé affiché en texte brut, aucune requête', async () => {
    const name = '<img src=x onerror=alert(1)> ![x](https://evil.test/pixel.png)'
    const { container, spy } = await openView({ ...as(READER, 'reader'), name })

    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent(name)
    expect(container.querySelector('img, a, script, iframe, object, embed')).toBeNull()
    expect(spy).toHaveBeenCalledTimes(4) // the base, its documents, Drive folders and members
  })

  it("erreur à l'ouverture : message propre au code, retour possible", async () => {
    mockFetch({ [BASE]: apiError(503, 'http_error') })
    const { onBack, onGone } = renderView()

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('http_error'))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'Documents' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retour à mes bases' }))
    expect(onBack).toHaveBeenCalledTimes(1)
    expect(onGone).not.toHaveBeenCalled()
  })
})

describe('KnowledgeBasesPanel → KnowledgeBaseView', () => {
  const SUMMARY = (base: KnowledgeBaseDetail): KnowledgeBaseSummary => ({
    id: base.id,
    name: base.name,
    level: base.level,
    my_role: base.my_role,
    document_count: base.document_count,
  })
  const RH: KnowledgeBaseSummary = {
    id: 'kb-rh',
    name: 'RH',
    level: 'confidential',
    my_role: 'reader',
    document_count: 0,
  }

  function renderPanel() {
    return render(
      <KnowledgeBasesPanel
        organization={AS_MEMBER}
        currentUser={{ id: CAROLE.user_id, email: CAROLE.email }}
      />,
    )
  }

  it("ouverture d'une base depuis la liste, retour", async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases': json([SUMMARY(CONTRATS), RH]),
      [BASE]: json(CONTRATS),
      [LIST]: json(page(['indexed', 'indexed'])),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
    })
    renderPanel()
    await screen.findByRole('table', { name: 'Mes bases' })
    expect(callsTo(spy, BASE)).toHaveLength(0)

    await userEvent.click(screen.getByRole('button', { name: 'Contrats' }))

    // The screen of the base replaces the list; its heading takes the focus.
    const heading = await screen.findByRole('heading', { name: 'Contrats' })
    expect(heading).toHaveFocus()
    expect(screen.queryByRole('table', { name: 'Mes bases' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Créer la base' })).not.toBeInTheDocument()
    expect(await screen.findByRole('table', { name: 'Documents' })).toBeInTheDocument()
    expect(callsTo(spy, BASE)[0].headers.get('X-Organization-Id')).toBe('org-acme')

    await userEvent.click(screen.getByRole('button', { name: 'Retour à mes bases' }))

    expect(await screen.findByRole('table', { name: 'Mes bases' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Contrats' })).not.toBeInTheDocument()
    // My bases are read again (counts may have changed), the focus is back on the base left.
    await vi.waitFor(() => expect(callsTo(spy, 'GET /api/knowledge-bases')).toHaveLength(2))
    expect(screen.getByRole('button', { name: 'Contrats' })).toHaveFocus()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('base devenue inexistante : message, retour à la liste', async () => {
    // Deleted while open: the next action finds it gone, the screen goes back to my bases.
    const spy = mockFetch({
      'GET /api/knowledge-bases': [json([SUMMARY(CONTRATS), RH]), json([RH])],
      [BASE]: [json(CONTRATS), apiError(404, 'knowledge_base_not_found')],
      [LIST]: json(page(['indexed', 'indexed'])),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: [json(KB_MEMBERS), apiError(404, 'knowledge_base_not_found')],
      'DELETE /api/knowledge-bases/kb-contrats/members/u-eve': apiError(
        404,
        'knowledge_base_not_found',
      ),
    })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Contrats' }))
    await screen.findByRole('heading', { name: 'Contrats' })
    await show('Membres et niveau')
    await screen.findByRole('table', { name: 'Membres de la base' })

    await userEvent.click(screen.getByRole('button', { name: 'Retirer Eve de la base' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer le retrait' }))

    expect(await screen.findByRole('table', { name: 'Mes bases' })).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(messageFor('knowledge_base_not_found'))
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Contrats' })).not.toBeInTheDocument()
    await vi.waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Contrats' })).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('button', { name: 'RH' })).toBeInTheDocument()
    expect(callsTo(spy, BASE)).toHaveLength(2)

    // Opening another base clears the message.
    vi.restoreAllMocks()
    mockFetch({
      'GET /api/knowledge-bases/kb-rh': json({
        ...RH,
        created_at: '2026-12-01T09:00:00Z',
        permissions: ['kb:read'],
      }),
      'GET /api/knowledge-bases/kb-rh/documents': json(pageOf([])),
      'GET /api/knowledge-bases/kb-rh/members': json(KB_MEMBERS),
      'GET /api/knowledge-bases/kb-rh/drive-mounts': json(driveMounts()),
      'GET /api/knowledge-bases': json([RH]),
    })
    await userEvent.click(screen.getByRole('button', { name: 'RH' }))
    expect(await screen.findByRole('heading', { name: 'RH' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await screen.findByText('Aucun document dans cette base.')
    await userEvent.click(screen.getByRole('button', { name: 'Retour à mes bases' }))
    expect(await screen.findByRole('table', { name: 'Mes bases' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('Retour à mes bases pendant un transfert : confirmation, Rester garde la vue, Quitter revient à la liste', async () => {
    // T083: three files, two on their way, one queued.
    const spy = mockFetch({
      'GET /api/knowledge-bases': json([SUMMARY(CONTRATS), RH]),
      [BASE]: json(CONTRATS),
      [LIST]: json(page(['indexed', 'indexed'])),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
      [UPLOAD]: (call) => neverAnswered(call),
    })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Contrats' }))
    await screen.findByRole('table', { name: 'Documents' })
    await userEvent.upload(screen.getByLabelText('Choisir des fichiers'), [
      pdf('a.pdf'),
      pdf('b.pdf'),
      pdf('c.pdf'),
    ])
    await vi.waitFor(() => expect(callsTo(spy, UPLOAD)).toHaveLength(2))

    // Spec 046 (FR-7, AC-5): another view cancels nothing, and the way out still asks.
    await show('Recherche')
    expect(screen.queryByRole('region', { name: 'Zone de dépôt' })).not.toBeInTheDocument()
    await show('Documents')
    expect(callsTo(spy, UPLOAD).every((c) => c.signal?.aborted === false)).toBe(true)
    expect(resultTexts()).toHaveLength(3)
    await show('Membres et niveau')

    const back = screen.getByRole('button', { name: 'Retour à mes bases' })
    await userEvent.click(back)

    const dialog = screen.getByRole('alertdialog', { name: 'Dépôts en cours' })
    expect(dialog).toHaveAccessibleDescription(LEAVE_WARNING)
    expect(dialog).toHaveTextContent(LEAVE_WARNING)
    // « Rester » is the default: it has the focus.
    expect(within(dialog).getByRole('button', { name: 'Rester' })).toHaveFocus()
    expect(within(dialog).getByRole('button', { name: 'Quitter quand même' })).toBeInTheDocument()

    await userEvent.click(within(dialog).getByRole('button', { name: 'Rester' }))

    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Contrats' })).toBeInTheDocument()
    expect(back).toHaveFocus()
    expect(callsTo(spy, UPLOAD).every((c) => c.signal?.aborted === false)).toBe(true)
    await show('Documents')
    expect(resultTexts()).toContain("c.pdf : en attente d'envoi.")

    await userEvent.click(back)
    await userEvent.click(screen.getByRole('button', { name: 'Quitter quand même' }))

    expect(await screen.findByRole('table', { name: 'Mes bases' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Contrats' })).not.toBeInTheDocument()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    // The transfers in progress are cancelled, the queued file is never sent.
    expect(callsTo(spy, UPLOAD).map((c) => c.signal?.aborted)).toEqual([true, true])
    expect(callsTo(spy, UPLOAD)).toHaveLength(2)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('Échap = Rester, focus rendu au bouton', async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases': json([SUMMARY(CONTRATS), RH]),
      [BASE]: json(CONTRATS),
      [LIST]: json(page(['indexed', 'indexed'])),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
      [UPLOAD]: (call) => neverAnswered(call),
    })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Contrats' }))
    await screen.findByRole('table', { name: 'Documents' })
    await userEvent.upload(screen.getByLabelText('Choisir des fichiers'), [pdf('a.pdf')])
    await vi.waitFor(() => expect(callsTo(spy, UPLOAD)).toHaveLength(1))

    const back = screen.getByRole('button', { name: 'Retour à mes bases' })
    back.focus()
    await userEvent.keyboard('{Enter}')
    expect(screen.getByRole('button', { name: 'Rester' })).toHaveFocus()

    await userEvent.keyboard('{Escape}')

    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Contrats' })).toBeInTheDocument()
    expect(back).toHaveFocus()
    expect(callsTo(spy, UPLOAD)[0].signal?.aborted).toBe(false)
  })

  it('aucune confirmation sans transfert en cours', async () => {
    const created = doc('doc-c', 'Contrat-C.pdf', 'pending')
    mockFetch({
      'GET /api/knowledge-bases': json([SUMMARY(CONTRATS), RH]),
      [BASE]: json(CONTRATS),
      [LIST]: json(page(['indexed', 'indexed'])),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
      [UPLOAD]: json(created, 201),
    })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Contrats' }))
    await screen.findByRole('table', { name: 'Documents' })
    // An upload over: the files are with the server, nothing to lose.
    await userEvent.upload(screen.getByLabelText('Choisir des fichiers'), [pdf('Contrat-C.pdf')])
    await screen.findByRole('status', { name: 'Bilan du dépôt' })

    await userEvent.click(screen.getByRole('button', { name: 'Retour à mes bases' }))

    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(await screen.findByRole('table', { name: 'Mes bases' })).toBeInTheDocument()
  })

  it('qui gère la base la renomme et la supprime, après confirmation (FR-3)', async () => {
    const spy = mockFetch({
      'GET /api/knowledge-bases': [json([SUMMARY(CONTRATS), RH]), json([RH])],
      [BASE]: [json(CONTRATS), json({ ...CONTRATS, name: 'Baux' })],
      [LIST]: json(page(['indexed', 'indexed'])),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
      'PATCH /api/knowledge-bases/kb-contrats': json({ ...CONTRATS, name: 'Baux' }),
      'DELETE /api/knowledge-bases/kb-contrats': noContent(),
    })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Contrats' }))
    await screen.findByRole('heading', { name: 'Contrats' })
    await show('Membres et niveau')
    const name = screen.getByLabelText('Nom de la base')
    await userEvent.clear(name)
    await userEvent.type(name, ' Baux ')
    await userEvent.click(screen.getByRole('button', { name: 'Renommer' }))
    expect(await screen.findByRole('heading', { name: 'Baux' })).toBeInTheDocument()
    expect(callsTo(spy, 'PATCH /api/knowledge-bases/kb-contrats')[0].body).toEqual({ name: 'Baux' })

    await userEvent.click(screen.getByRole('button', { name: 'Supprimer la base' }))
    expect(callsTo(spy, 'DELETE /api/knowledge-bases/kb-contrats')).toHaveLength(0)
    const confirm = screen.getByRole('alertdialog', { name: 'Supprimer la base Baux' })
    await userEvent.click(within(confirm).getByRole('button', { name: 'Confirmer la suppression' }))
    expect(await screen.findByText('Base « Baux » supprimée.')).toBeInTheDocument()
    expect(callsTo(spy, 'DELETE /api/knowledge-bases/kb-contrats')).toHaveLength(1)
  })

  it('sans kb:manage, ni nom à changer, ni suppression', async () => {
    mockFetch({
      [BASE]: json(as(EDITOR, 'editor')),
      [LIST]: json(page(['indexed', 'indexed'])),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json(KB_MEMBERS),
    })
    renderView()
    await screen.findByRole('heading', { name: 'Contrats' })
    await show('Membres et niveau')
    expect(screen.queryByRole('region', { name: 'Réglages de la base' })).not.toBeInTheDocument()
  })

  it("après retrait de soi : liste et message dédié, sans message d'erreur", async () => {
    // T084: Carole, one of the two Owners of « Contrats », removes her own membership.
    const spy = mockFetch({
      'GET /api/knowledge-bases': [json([SUMMARY(CONTRATS), RH]), json([RH])],
      [BASE]: json(CONTRATS),
      [LIST]: json(page(['indexed', 'indexed'])),
      [MOUNTS]: json(driveMounts()),
      [MEMBERS]: json([MEMBER('Alice', 'owner'), MEMBER('Carole', 'owner')]),
      'DELETE /api/knowledge-bases/kb-contrats/members/u-carole': noContent(),
    })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Contrats' }))
    await screen.findByRole('heading', { name: 'Contrats' })
    await show('Membres et niveau')
    await screen.findByRole('table', { name: 'Membres de la base' })

    await userEvent.click(screen.getByRole('button', { name: 'Retirer Carole de la base' }))
    const confirm = screen.getByRole('alertdialog', { name: 'Quitter la base Contrats' })
    expect(confirm).toHaveTextContent(
      "Vous allez quitter la base « Contrats ». Vous n'y aurez plus accès, sauf si un Propriétaire de base vous y ajoute à nouveau.",
    )
    await userEvent.click(within(confirm).getByRole('button', { name: 'Quitter la base' }))

    expect(await screen.findByRole('table', { name: 'Mes bases' })).toBeInTheDocument()
    expect(screen.getByRole('status', { name: 'Base quittée' })).toHaveTextContent(
      'Vous avez quitté la base « Contrats ».',
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByText(messageFor('not_a_knowledge_base_member'))).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Contrats' })).not.toBeInTheDocument()
    await vi.waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Contrats' })).not.toBeInTheDocument(),
    )
    // Neither the base nor its members are read again after leaving it.
    expect(callsTo(spy, BASE)).toHaveLength(1)
    expect(callsTo(spy, MEMBERS)).toHaveLength(1)

    // Opening another base clears the message.
    vi.restoreAllMocks()
    mockFetch({
      'GET /api/knowledge-bases/kb-rh': json({
        ...RH,
        created_at: '2026-12-01T09:00:00Z',
        permissions: ['kb:read'],
      }),
      'GET /api/knowledge-bases/kb-rh/documents': json(pageOf([])),
      'GET /api/knowledge-bases/kb-rh/members': json(KB_MEMBERS),
      'GET /api/knowledge-bases/kb-rh/drive-mounts': json(driveMounts()),
      'GET /api/knowledge-bases': json([RH]),
    })
    await userEvent.click(screen.getByRole('button', { name: 'RH' }))
    await screen.findByText('Aucun document dans cette base.')
    await userEvent.click(screen.getByRole('button', { name: 'Retour à mes bases' }))
    expect(await screen.findByRole('table', { name: 'Mes bases' })).toBeInTheDocument()
    expect(screen.queryByRole('status', { name: 'Base quittée' })).not.toBeInTheDocument()
  })

  it("base introuvable à l'ouverture : message, retour à la liste", async () => {
    mockFetch({
      'GET /api/knowledge-bases': [json([SUMMARY(CONTRATS), RH]), json([RH])],
      [BASE]: apiError(404, 'knowledge_base_not_found'),
    })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Contrats' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      messageFor('knowledge_base_not_found'),
    )
    expect(screen.getByRole('table', { name: 'Mes bases' })).toBeInTheDocument()
    await vi.waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Contrats' })).not.toBeInTheDocument(),
    )
  })
})
