import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type DriveFolder,
  type DriveMount,
  type KnowledgeBasePermission,
  setCsrfToken,
} from '../../lib/api'
import { LIMIT_LABELS } from '../../lib/drive'
import { OpenMyDriveProvider } from '../../lib/driveNavigation'
import { SUSPENSION_MESSAGES, messageFor } from '../../lib/errors'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import {
  DRIVE_FOLDER,
  DRIVE_MOUNT,
  DRIVE_MOUNT_SUSPENDED,
  HOSTILE_NAME,
  SHARED_DRIVE,
  driveMounts,
} from '../../test/fixtures'
import { DriveMountsSection } from './DriveMountsSection'

const MOUNTS_PATH = '/api/knowledge-bases/kb-contrats/drive-mounts'
const LIST = `GET ${MOUNTS_PATH}`
const SYNC = `POST ${MOUNTS_PATH}/${DRIVE_MOUNT.id}/sync`
const UNMOUNT = `DELETE ${MOUNTS_PATH}/${DRIVE_MOUNT.id}`
const TAKE_OVER = `POST ${MOUNTS_PATH}/${DRIVE_MOUNT_SUSPENDED.id}/takeover`

const READER: KnowledgeBasePermission[] = ['kb:read']
const EDITOR: KnowledgeBasePermission[] = ['kb:read', 'kb:write']

const SYNCING: DriveMount = {
  ...DRIVE_MOUNT,
  status: 'syncing',
  last_success_at: null,
  counts: { indexed: 1, pending: 3, error: 0, ignored: {} },
}
const SYNCING_OTHER: DriveMount = { ...SYNCING, id: 'm-projets', folder_name: 'Projets' }

function renderSection(permissions = EDITOR, openMyDrive: (() => void) | null = null) {
  return render(
    <OpenMyDriveProvider value={openMyDrive}>
      <DriveMountsSection orgId="org-acme" kbId="kb-contrats" permissions={permissions} />
    </OpenMyDriveProvider>,
  )
}

const mount = (name: string) => screen.findByRole('listitem', { name })
const actions = (within_: HTMLElement) =>
  within(within_)
    .queryAllByRole('button')
    .map((b) => b.textContent)

/** Lets the pending fetches and React updates settle, `ms` of fake time later. */
async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  vi.useRealTimers()
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('DriveMountsSection : liste', () => {
  it("liste : titulaire, statut, date, compteurs, raison et date de suppression d'un suspendu", async () => {
    const delayed: DriveMount = {
      ...DRIVE_MOUNT,
      id: 'm-retarde',
      folder_name: 'Archives',
      status: 'delayed',
      retry_at: '2026-12-16T04:00:00Z',
      limit_reached: 'files',
      counts: {
        indexed: 12,
        pending: 0,
        error: 2,
        ignored: { unsupported_format: 3, file_too_large: 1 },
      },
    }
    const spy = mockFetch({
      [LIST]: json(driveMounts(DRIVE_MOUNT, SYNCING_OTHER, delayed, DRIVE_MOUNT_SUSPENDED)),
    })
    renderSection(READER)
    expect(screen.getByText('Chargement des dossiers Drive…')).toBeInTheDocument()

    const upToDate = await mount('Contrats partagés')
    expect(upToDate).toHaveTextContent('Titulaire : Carole')
    expect(upToDate).toHaveTextContent('Statut : À jour')
    expect(within(upToDate).getByText(/^Dernière synchronisation réussie/)).toHaveTextContent(
      /16\/12\/2026/,
    )
    expect(upToDate).toHaveTextContent('Indexés : 4 · En attente : 0 · En erreur : 0 · Ignorés : 0')
    expect(upToDate).not.toHaveTextContent(/Suspendu|supprimé|Nouvel essai/)

    const syncing = await mount('Projets')
    expect(syncing).toHaveTextContent('Statut : Synchronisation en cours')
    expect(syncing).toHaveTextContent('Jamais synchronisé')
    expect(syncing).toHaveTextContent('En attente : 3')

    const late = await mount('Archives')
    expect(late).toHaveTextContent('Statut : Retardé')
    expect(late).toHaveTextContent(/Nouvel essai prévu le 16\/12\/2026/)
    expect(late).toHaveTextContent(
      'En erreur : 2 · Ignorés : 4 (format non pris en charge : 3, trop volumineux : 1)',
    )
    expect(late).toHaveTextContent(LIMIT_LABELS.files)

    const suspended = await mount('Notes Eve')
    expect(suspended).toHaveTextContent('Titulaire : Eve')
    expect(suspended).toHaveTextContent('Statut : Suspendu')
    expect(suspended).toHaveTextContent(SUSPENSION_MESSAGES.holder_connection_unusable)
    expect(suspended).toHaveTextContent(
      'Sans reprise, ce branchement et ses documents seront supprimés le 15 janvier 2027.',
    )
    expect(callsTo(spy, LIST)[0].headers.get('X-Organization-Id')).toBe('org-acme')
  })

  it.each(Object.entries(SUSPENSION_MESSAGES))(
    'message propre à chaque raison [%s]',
    async (reason, message) => {
      const suspended = { ...DRIVE_MOUNT_SUSPENDED, suspension_reason: reason }
      mockFetch({ [LIST]: json({ mounts: [suspended], max_mounts: 10 }) })
      renderSection(READER)
      expect(await mount('Notes Eve')).toHaveTextContent(message)
    },
  )

  it('aucun dossier ; liste illisible', async () => {
    mockFetch({ [LIST]: [json(driveMounts()), apiError(503, 'network_error')] })
    const { unmount } = renderSection(READER)
    expect(await screen.findByText('Aucun dossier branché.')).toBeInTheDocument()
    unmount()
    renderSection(READER)
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('network_error'))
  })

  it('mise à jour sans recharger', async () => {
    vi.useFakeTimers()
    const spy = mockFetch({
      [LIST]: [
        json(driveMounts(SYNCING)),
        apiError(503, 'http_error'),
        // Delayed, but documents are still waiting: read again too.
        json(driveMounts({ ...SYNCING, status: 'delayed' })),
        json(driveMounts(DRIVE_MOUNT)),
      ],
    })
    const { unmount } = renderSection()
    await advance(0)
    const item = () => screen.getByRole('listitem', { name: 'Contrats partagés' })
    expect(item()).toHaveTextContent('Statut : Synchronisation en cours')

    await advance(2_999)
    expect(callsTo(spy, LIST)).toHaveLength(1)
    // A passing failure keeps what is shown, says so, and tries again 3 s later.
    await advance(1)
    expect(callsTo(spy, LIST)).toHaveLength(2)
    expect(item()).toHaveTextContent('Statut : Synchronisation en cours')
    expect(screen.getByRole('alert')).toHaveTextContent(/ne peut pas être mis à jour/)

    await advance(3_000)
    expect(item()).toHaveTextContent('Statut : Retardé')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await advance(3_000)
    expect(item()).toHaveTextContent('Statut : À jour')
    expect(item()).toHaveTextContent('Indexés : 4')

    // Nothing in progress: no more requests.
    await advance(30_000)
    expect(callsTo(spy, LIST)).toHaveLength(4)
    unmount()
  })

  it('rafraîchissement arrêté en quittant, ou quand la base n’est plus lisible', async () => {
    vi.useFakeTimers()
    const spy = mockFetch({
      [LIST]: [
        json(driveMounts(SYNCING)),
        json(driveMounts(SYNCING)),
        json(driveMounts(SYNCING)),
        apiError(404, 'knowledge_base_not_found'),
      ],
    })
    const { unmount } = renderSection()
    await advance(0)
    await advance(3_000)
    expect(callsTo(spy, LIST)).toHaveLength(2)
    unmount()
    await advance(30_000)
    expect(callsTo(spy, LIST)).toHaveLength(2)

    renderSection()
    await advance(0)
    await advance(3_000)
    expect(screen.getByRole('alert')).toHaveTextContent(messageFor('knowledge_base_not_found'))
    await advance(30_000)
    expect(callsTo(spy, LIST)).toHaveLength(4)
  })

  it('noms piégés en texte brut, aucune requête', async () => {
    const hostile: DriveMount = {
      ...DRIVE_MOUNT,
      folder_name: HOSTILE_NAME,
      holder: { user_id: 'u-x', name: HOSTILE_NAME },
    }
    const spy = mockFetch({ [LIST]: json(driveMounts(hostile)) })
    const { container } = renderSection()

    const item = await mount(HOSTILE_NAME)
    expect(within(item).getByRole('heading')).toHaveTextContent(HOSTILE_NAME)
    expect(item).toHaveTextContent(`Titulaire : ${HOSTILE_NAME}`)
    await userEvent.click(within(item).getByRole('button', { name: /^Débrancher/ }))
    expect(screen.getByRole('alertdialog')).toHaveTextContent(HOSTILE_NAME)
    expect(container.querySelector('script, img, a')).toBeNull()
    expect(spy).toHaveBeenCalledOnce()
  })
})

describe('DriveMountsSection : actions', () => {
  it('Lecteur : aucune action', async () => {
    mockFetch({ [LIST]: json(driveMounts(DRIVE_MOUNT, DRIVE_MOUNT_SUSPENDED)) })
    renderSection(READER)

    expect(actions(await mount('Contrats partagés'))).not.toEqual(
      expect.arrayContaining([expect.stringMatching(/Resynchroniser|Reprendre|Débrancher/)]),
    )
    expect(
      screen.queryByRole('button', { name: /Brancher|Débrancher|Resynchroniser|Reprendre/ }),
    ).not.toBeInTheDocument()
  })

  it('resynchroniser : demandée, déjà en attente, trop tôt, suspendue entre-temps', async () => {
    const spy = mockFetch({
      [LIST]: json(driveMounts(DRIVE_MOUNT)),
      [SYNC]: [
        json({ status: 'requested' }, 202),
        json({ status: 'already_pending' }, 202),
        json({ code: 'drive_sync_too_soon', message: 'Raw.', retry_after_seconds: 540 }, 429),
        json({ code: 'drive_mount_suspended', message: 'Raw.', reason: 'holder_not_editor' }, 409),
      ],
    })
    renderSection()
    const button = await screen.findByRole('button', { name: 'Resynchroniser Contrats partagés' })

    await userEvent.click(button)
    expect(await screen.findByText('Synchronisation demandée.')).toHaveAttribute('role', 'status')
    expect(callsTo(spy, LIST)).toHaveLength(2)
    await userEvent.click(button)
    expect(
      await screen.findByText('Une synchronisation est déjà demandée ou en cours.'),
    ).toBeInTheDocument()
    await userEvent.click(button)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Vous pourrez relancer la synchronisation dans 9 min.',
    )
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    await userEvent.click(button)
    expect(await screen.findByText(SUSPENSION_MESSAGES.holder_not_editor)).toBeInTheDocument()
  })

  it('reprendre un branchement suspendu, seulement lui', async () => {
    const openMyDrive = vi.fn()
    const taken: DriveMount = {
      ...DRIVE_MOUNT,
      id: DRIVE_MOUNT_SUSPENDED.id,
      folder_name: 'Notes Eve',
    }
    mockFetch({
      [LIST]: [
        json(driveMounts(DRIVE_MOUNT, DRIVE_MOUNT_SUSPENDED)),
        json(driveMounts(DRIVE_MOUNT, DRIVE_MOUNT_SUSPENDED)),
        json(driveMounts(DRIVE_MOUNT, taken)),
      ],
      [TAKE_OVER]: [apiError(409, 'drive_not_connected'), json(taken)],
    })
    renderSection(EDITOR, openMyDrive)
    expect(actions(await mount('Contrats partagés'))).toEqual(
      expect.arrayContaining(['Resynchroniser', 'Débrancher']),
    )
    expect(screen.queryByRole('button', { name: /^Resynchroniser Notes/ })).not.toBeInTheDocument()

    const takeOver = screen.getByRole('button', { name: 'Reprendre Notes Eve' })
    await userEvent.click(takeOver)
    // Asked to connect: direct access to Mon Drive.
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('drive_not_connected'))
    await userEvent.click(screen.getByRole('button', { name: 'Ouvrir Mon Drive' }))
    expect(openMyDrive).toHaveBeenCalledOnce()

    await userEvent.click(takeOver)
    expect(
      await screen.findByText('Vous êtes maintenant titulaire de ce branchement.'),
    ).toBeInTheDocument()
    expect(await mount('Notes Eve')).toHaveTextContent('Titulaire : Carole')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('débrancher avec confirmation, au clavier', async () => {
    const spy = mockFetch({
      [LIST]: [json(driveMounts(DRIVE_MOUNT)), json(driveMounts())],
      [UNMOUNT]: noContent(),
    })
    renderSection()
    const unmountButton = await screen.findByRole('button', { name: 'Débrancher Contrats partagés' })
    unmountButton.focus()
    await userEvent.keyboard('{Enter}')

    const dialog = screen.getByRole('alertdialog', { name: 'Débrancher Contrats partagés' })
    expect(dialog).toHaveAccessibleDescription(
      /documents venus de ce dossier seront supprimés définitivement de cette base.*Rien n'est modifié dans Drive/,
    )
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(unmountButton).toHaveFocus()
    expect(callsTo(spy, UNMOUNT)).toHaveLength(0)

    await userEvent.keyboard('{Enter}')
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer le débranchement' }))

    expect(await screen.findByText('Aucun dossier branché.')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Le dossier est débranché.')
    expect(screen.getByRole('heading', { name: 'Dossiers Drive' })).toHaveFocus()
    expect(callsTo(spy, UNMOUNT)[0].headers.get('X-CSRF-Token')).toBe('csrf-carole')
  })

  it('un branchement déjà retiré : message, et la liste est relue', async () => {
    mockFetch({
      [LIST]: [json(driveMounts(DRIVE_MOUNT)), json(driveMounts())],
      [SYNC]: apiError(404, 'drive_mount_not_found'),
    })
    renderSection()
    await userEvent.click(await screen.findByRole('button', { name: /^Resynchroniser/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('drive_mount_not_found'))
    expect(screen.getByText('Aucun dossier branché.')).toBeInTheDocument()
  })
})

const FOLDERS = 'GET /api/drive/folders'
const MOUNT_IT = `POST ${MOUNTS_PATH}`
const NOTES: DriveFolder = { id: '1FolderNotesDeCarole', name: 'Notes', kind: 'folder' }
const ARCHIVES: DriveFolder = { id: '1FolderArchives2025', name: 'Archives', kind: 'folder' }

/** Carole's Drive, by place. */
const myFolders: Handler = (call) => {
  const place = call.query.get('id') ?? call.query.get('location') ?? ''
  const folders: Record<string, DriveFolder[]> = {
    my_drive: [DRIVE_FOLDER, NOTES],
    shared_with_me: [],
    shared_drives: [SHARED_DRIVE],
    [DRIVE_FOLDER.id]: [ARCHIVES],
    [SHARED_DRIVE.id]: [NOTES],
  }
  return json({ folders: folders[place] })(call)
}

async function openDialog(routes: Parameters<typeof mockFetch>[0] = {}) {
  const spy = mockFetch({ [LIST]: json(driveMounts()), [FOLDERS]: myFolders, ...routes })
  const view = renderSection()
  await userEvent.click(await screen.findByRole('button', { name: 'Brancher un dossier' }))
  const dialog = screen.getByRole('dialog', { name: 'Brancher un dossier Drive' })
  return { spy, dialog, ...view }
}

const folderNames = () =>
  within(screen.getByRole('list', { name: 'Dossiers' }))
    .getAllByRole('listitem')
    .map((li) => li.firstChild?.textContent)

describe('DriveMountsSection : brancher un dossier', () => {
  it('avertissement avant la confirmation', async () => {
    const { spy, dialog } = await openDialog()
    await userEvent.click(
      await within(dialog).findByRole('button', { name: 'Choisir Contrats partagés' }),
    )

    // FR-12: the three facts, before anything is sent.
    expect(dialog).toHaveTextContent('Dossier choisi : Contrats partagés')
    expect(dialog).toHaveTextContent('Le nom du dossier sera visible par tous les membres de la base.')
    expect(dialog).toHaveTextContent(
      'Chaque fichier ne sera lisible que par les membres de la base qui peuvent aussi l\'ouvrir dans Drive.',
    )
    expect(dialog).toHaveTextContent(
      'Pour partager un fichier avec toute la base, déposez-le dans la base.',
    )
    expect(within(dialog).getByRole('button', { name: 'Brancher ce dossier' })).toBeInTheDocument()
    expect(callsTo(spy, MOUNT_IT)).toHaveLength(0)

    // Another choice, then giving up: still nothing sent, the focus goes back to the button.
    await userEvent.click(within(dialog).getByRole('button', { name: 'Choisir un autre dossier' }))
    expect(folderNames()).toEqual(['Contrats partagés', 'Notes'])
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Brancher un dossier' })).toHaveFocus()
    expect(callsTo(spy, MOUNT_IT)).toHaveLength(0)
  })

  it('branchement avec avertissement puis mise à jour sans recharger', async () => {
    const { spy, dialog } = await openDialog({
      [LIST]: [json(driveMounts()), json(driveMounts(SYNCING)), json(driveMounts(DRIVE_MOUNT))],
      [MOUNT_IT]: json(SYNCING, 201),
    })
    // Real time goes on (user-event needs it); the 3 s of the refresh are skipped below.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    await userEvent.click(
      await within(dialog).findByRole('button', { name: 'Choisir Contrats partagés' }),
    )
    await userEvent.click(within(dialog).getByRole('button', { name: 'Brancher ce dossier' }))

    await vi.waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const [created] = callsTo(spy, MOUNT_IT)
    expect(created.body).toEqual({ folder_id: DRIVE_FOLDER.id })
    expect(created.headers.get('X-CSRF-Token')).toBe('csrf-carole')
    expect(screen.getByRole('status')).toHaveTextContent('Le dossier est branché.')
    expect(screen.getByRole('button', { name: 'Brancher un dossier' })).toHaveFocus()
    const item = () => screen.getByRole('listitem', { name: 'Contrats partagés' })
    expect(item()).toHaveTextContent('Titulaire : Carole')
    expect(item()).toHaveTextContent('Statut : Synchronisation en cours')
    expect(item()).toHaveTextContent('Indexés : 1 · En attente : 3')

    await advance(3_000)
    expect(item()).toHaveTextContent('Statut : À jour')
    expect(item()).toHaveTextContent('Indexés : 4 · En attente : 0')
  })

  it('sélecteur au clavier : Mon Drive, Partagés avec moi, Drives partagés', async () => {
    const { spy, dialog } = await openDialog()
    const inDialog = within(dialog)
    expect(inDialog.getByRole('heading', { name: 'Brancher un dossier Drive' })).toHaveFocus()
    await inDialog.findByRole('button', { name: 'Ouvrir Notes' })

    await userEvent.tab()
    expect(inDialog.getByRole('button', { name: 'Mon Drive' })).toHaveFocus()
    expect(inDialog.getByRole('button', { name: 'Mon Drive' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.tab()
    expect(inDialog.getByRole('button', { name: 'Partagés avec moi' })).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(await inDialog.findByText('Aucun dossier ici.')).toBeInTheDocument()

    inDialog.getByRole('button', { name: 'Partagés avec moi' }).focus()
    await userEvent.tab()
    await userEvent.keyboard('{Enter}')
    // A whole shared drive is opened, never chosen (FR-13).
    const openShared = await inDialog.findByRole('button', { name: 'Ouvrir Service juridique' })
    expect(inDialog.queryByRole('button', { name: /^Choisir / })).not.toBeInTheDocument()
    openShared.focus()
    await userEvent.keyboard('{Enter}')
    expect(await inDialog.findByRole('button', { name: 'Choisir Notes' })).toBeInTheDocument()
    const here = inDialog.getByText('Drives partagés › Service juridique')
    expect(here).toHaveFocus()

    await userEvent.tab()
    expect(inDialog.getByRole('button', { name: 'Dossier parent' })).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(await inDialog.findByRole('button', { name: 'Ouvrir Service juridique' })).toBeVisible()

    expect(callsTo(spy, FOLDERS).map((c) => Object.fromEntries(c.query))).toEqual([
      { location: 'my_drive' },
      { location: 'shared_with_me' },
      { location: 'shared_drives' },
      { location: 'folder', id: SHARED_DRIVE.id },
      { location: 'shared_drives' },
    ])
    expect(callsTo(spy, FOLDERS).every((c) => !c.headers.has('X-Organization-Id'))).toBe(true)
  })

  it('lien ou identifiant collé : seul un identifiant au motif `DriveId` est extrait', async () => {
    const { spy, dialog } = await openDialog({ [MOUNT_IT]: json(DRIVE_MOUNT, 201) })
    const field = within(dialog).getByLabelText("Ou collez le lien ou l'identifiant d'un dossier")

    for (const bad of [
      'https://attaquant.example/drive/folders/1FolderContratsPartages',
      'https://drive.google.com/drive/folders/..%2F..%2Fsecret',
      'Contrats partagés',
    ]) {
      await userEvent.clear(field)
      await userEvent.click(field)
      await userEvent.paste(bad)
      await userEvent.keyboard('{Enter}')
      expect(within(dialog).getByRole('alert')).toHaveTextContent(
        "Ce texte n'est ni le lien ni l'identifiant d'un dossier Drive.",
      )
      expect(
        within(dialog).queryByRole('button', { name: 'Brancher ce dossier' }),
      ).not.toBeInTheDocument()
    }

    await userEvent.clear(field)
    await userEvent.click(field)
    await userEvent.paste(`https://drive.google.com/drive/u/0/folders/${DRIVE_FOLDER.id}?usp=sharing`)
    await userEvent.keyboard('{Enter}')
    expect(dialog).toHaveTextContent('Dossier choisi : celui du lien collé')
    expect(dialog).toHaveTextContent('Le nom du dossier sera visible par tous les membres de la base.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Brancher ce dossier' }))
    await vi.waitFor(() => expect(callsTo(spy, MOUNT_IT)).toHaveLength(1))
    expect(callsTo(spy, MOUNT_IT)[0].body).toEqual({ folder_id: DRIVE_FOLDER.id })
  })

  it('refus affichés : dossier introuvable, racine, recouvrement, limite', async () => {
    const codes = [
      [404, 'drive_folder_not_found'],
      [422, 'drive_root_not_allowed'],
      [409, 'drive_mount_overlap'],
      [409, 'drive_mount_limit'],
      [503, 'drive_unreachable'],
    ] as const
    const { dialog } = await openDialog({
      [MOUNT_IT]: codes.map(([status, code]) => apiError(status, code)),
    })
    await userEvent.click(
      await within(dialog).findByRole('button', { name: 'Choisir Contrats partagés' }),
    )
    for (const [, code] of codes) {
      await userEvent.click(within(dialog).getByRole('button', { name: 'Brancher ce dossier' }))
      expect(await within(dialog).findByText(messageFor(code))).toHaveAttribute('role', 'alert')
    }
    // The limit is already reached: mounting is not offered.
    vi.restoreAllMocks()
    mockFetch({ [LIST]: json({ mounts: [DRIVE_MOUNT], max_mounts: 1 }) })
    renderSection()
    expect(await screen.findByText(messageFor('drive_mount_limit'))).toBeInTheDocument()
  })

  it.each(['drive_not_connected', 'drive_reconnect_required'])(
    'Drive inutilisable : message et accès à Mon Drive [%s]',
    async (code) => {
      const openMyDrive = vi.fn()
      mockFetch({ [LIST]: json(driveMounts()), [FOLDERS]: apiError(409, code) })
      renderSection(EDITOR, openMyDrive)
      await userEvent.click(await screen.findByRole('button', { name: 'Brancher un dossier' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(messageFor(code))
      await userEvent.click(screen.getByRole('button', { name: 'Ouvrir Mon Drive' }))
      expect(openMyDrive).toHaveBeenCalledOnce()
    },
  )

  it('noms piégés en texte brut dans le sélecteur et la confirmation', async () => {
    const hostile: DriveFolder = { ...DRIVE_FOLDER, name: HOSTILE_NAME }
    const { spy, dialog, container } = await openDialog({ [FOLDERS]: json({ folders: [hostile] }) })
    await within(dialog).findByText(HOSTILE_NAME)

    const [open, choose] = within(within(dialog).getByRole('listitem')).getAllByRole('button')
    await userEvent.click(open)
    expect(within(dialog).getByText(`Mon Drive › ${HOSTILE_NAME}`)).toBeInTheDocument()
    expect(choose).toBeDefined()
    const again = await within(dialog).findByRole('listitem')
    await userEvent.click(within(again).getAllByRole('button')[1])
    expect(dialog).toHaveTextContent(`Dossier choisi : ${HOSTILE_NAME}`)
    expect(container.querySelector('script, img, a')).toBeNull()
    expect(spy).toHaveBeenCalledTimes(3)
  })
})
