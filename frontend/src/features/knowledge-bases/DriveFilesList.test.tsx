import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DriveFile } from '../../lib/api'
import { OpenMyDriveProvider } from '../../lib/driveNavigation'
import {
  CITATION_STATUS_MESSAGES,
  GENERIC_ERROR,
  SKIP_REASON_MESSAGES,
  messageFor,
} from '../../lib/errors'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import {
  DRIVE_FILE,
  DRIVE_FILE_ID,
  DRIVE_MOUNT,
  HOSTILE_NAME,
  driveFiles,
  driveMounts,
} from '../../test/fixtures'
import { DriveMountsSection } from './DriveMountsSection'

const BASE = '/api/knowledge-bases/kb-contrats'
const MOUNTS = `GET ${BASE}/drive-mounts`
const FILES = `GET ${BASE}/drive-mounts/${DRIVE_MOUNT.id}/files`
const LINK = `GET ${BASE}/documents/${DRIVE_FILE.document_id}/drive-link`

const file = (n: number, more: Partial<DriveFile> = {}): DriveFile => ({
  ...DRIVE_FILE,
  item_id: `item-${n}`,
  document_id: `doc-${n}`,
  name: `Fichier ${n}.pdf`,
  ...more,
})

/** Opens the files of « Contrats partagés », in the section of the base, as a base Editor. */
async function openFiles(routes: Parameters<typeof mockFetch>[0], openMyDrive = vi.fn()) {
  const spy = mockFetch({ [MOUNTS]: json(driveMounts(DRIVE_MOUNT)), ...routes })
  const view = render(
    <OpenMyDriveProvider value={openMyDrive}>
      <DriveMountsSection
        orgId="org-acme"
        kbId="kb-contrats"
        permissions={['kb:read', 'kb:write']}
      />
    </OpenMyDriveProvider>,
  )
  const toggle = await screen.findByRole('button', {
    name: 'Voir les fichiers de Contrats partagés',
  })
  // Nothing is asked before: each page is checked live in Drive.
  expect(callsTo(spy, FILES)).toHaveLength(0)
  await userEvent.click(toggle)
  return { spy, openMyDrive, ...view }
}

const table = () => screen.findByRole('table', { name: 'Fichiers de Contrats partagés' })
const rows = (t: HTMLElement) =>
  within(t)
    .getAllByRole('row')
    .slice(1)
    .map((r) =>
      within(r)
        .getAllByRole('cell')
        .slice(0, 3)
        .map((c) => c.textContent),
    )

afterEach(() => vi.restoreAllMocks())

describe('DriveFilesList', () => {
  it('20 par page, chemin et statut', async () => {
    const first = [
      file(1, { path: ['Contrats partagés', 'Archives'] }),
      file(2, { status: 'processing' }),
      file(3, { status: 'error', error_reason: 'no_text' }),
      file(4, { status: 'ignored', document_id: null, skip_reason: 'file_too_large' }),
    ]
    const { spy } = await openFiles({
      [FILES]: [
        json(driveFiles(first, { next_offset: 20 })),
        // No file of this page is mine to open: the server still advances by the page read.
        json(driveFiles([], { next_offset: 40 })),
        json(driveFiles(first, { next_offset: 20 })),
      ],
    })

    expect(rows(await table())).toEqual([
      ['Fichier 1.pdf', 'Contrats partagés › Archives', 'Indexé'],
      ['Fichier 2.pdf', 'Contrats partagés', 'En cours'],
      ['Fichier 3.pdf', 'Contrats partagés', 'En erreurAucun texte exploitable'],
      ['Fichier 4.pdf', 'Contrats partagés', `Ignoré${SKIP_REASON_MESSAGES.file_too_large}`],
    ])
    expect(screen.getByRole('button', { name: 'Fichiers précédents' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Fichiers suivants' }))
    expect(await screen.findByText('Aucun fichier à afficher ici.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Fichiers suivants' })).toBeEnabled()
    await userEvent.click(screen.getByRole('button', { name: 'Fichiers précédents' }))
    await table()

    expect(callsTo(spy, FILES).map((c) => Object.fromEntries(c.query))).toEqual([
      { offset: '0', limit: '20' },
      { offset: '20', limit: '20' },
      { offset: '0', limit: '20' },
    ])
    expect(callsTo(spy, FILES)[0].headers.get('X-Organization-Id')).toBe('org-acme')
  })

  it('ce qui est affiché ne dit jamais que des fichiers ont été laissés de côté', async () => {
    // The same rule is said to everyone, whatever the page holds: whole, partly mine, or empty.
    const texts: (string | null)[] = []
    for (const files of [[file(1)], []]) {
      const { container, unmount } = await openFiles({ [FILES]: json(driveFiles(files)) })
      await screen.findByText(
        'Seuls les fichiers que vous pouvez ouvrir dans Drive apparaissent ici.',
      )
      texts.push(container.textContent)
      unmount()
      vi.restoreAllMocks()
    }
    for (const text of texts) expect(text).not.toMatch(/exclu|masqu|caché|autres fichiers/i)
  })

  it('aucune action supprimer ; comment retirer un fichier est expliqué', async () => {
    await openFiles({ [FILES]: json(driveFiles([file(1)])) })
    const buttons = within(await table()).getAllByRole('button')
    expect(buttons.map((b) => b.textContent)).toEqual(['Ouvrir dans Drive'])
    expect(screen.queryByRole('button', { name: /Supprimer|Télécharger/ })).not.toBeInTheDocument()
    expect(
      screen.getByText(
        'Pour retirer un fichier de la base, retirez-le du dossier dans Drive puis resynchronisez, ou débranchez le dossier.',
      ),
    ).toBeInTheDocument()
  })

  it("lien construit sur l'adresse fixe de Drive", async () => {
    const { spy, container } = await openFiles({
      [FILES]: json(driveFiles([DRIVE_FILE])),
      [LINK]: json({ status: 'available', file_id: DRIVE_FILE_ID }),
    })
    await table()
    expect(container.querySelector('a')).toBeNull()

    await userEvent.click(
      screen.getByRole('button', { name: 'Ouvrir Contrat-cadre.pdf dans Drive' }),
    )
    const link = await screen.findByRole('link', {
      name: 'Accéder à Contrat-cadre.pdf dans Drive (nouvel onglet)',
    })
    expect(link).toHaveAttribute('href', `https://drive.google.com/open?id=${DRIVE_FILE_ID}`)
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(link).toHaveAttribute('referrerpolicy', 'no-referrer')
    expect(link).toHaveFocus()
    expect(callsTo(spy, LINK)[0].headers.get('X-Organization-Id')).toBe('org-acme')
    expect(container.querySelectorAll('a')).toHaveLength(1)
  })

  it.each([
    ['access_removed', { status: 'access_removed', file_id: null }, CITATION_STATUS_MESSAGES.access_removed],
    ['document_deleted', { status: 'document_deleted', file_id: null }, CITATION_STATUS_MESSAGES.document_deleted],
    // Never expected from the server: the status decides, then the pattern (AC-48).
    ['identifiant malgré le refus', { status: 'access_removed', file_id: DRIVE_FILE_ID }, CITATION_STATUS_MESSAGES.access_removed],
    ['adresse complète', { status: 'available', file_id: 'https://attaquant.example/x' }, GENERIC_ERROR],
    ['identifiant absent', { status: 'available', file_id: null }, GENERIC_ERROR],
    ['identifiant non textuel', { status: 'available', file_id: 12345678901 }, GENERIC_ERROR],
  ])('accès retiré ou réponse malformée : aucun lien [%s]', async (_name, answer, message) => {
    const { container } = await openFiles({
      [FILES]: json(driveFiles([DRIVE_FILE])),
      [LINK]: json(answer),
    })
    await userEvent.click(await screen.findByRole('button', { name: /^Ouvrir Contrat-cadre/ }))

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(container.querySelector('a')).toBeNull()
    expect(container.innerHTML).not.toContain('attaquant.example')
    expect(container.innerHTML).not.toContain(DRIVE_FILE_ID)
  })

  it('document disparu : message, aucun lien ; fichier ignoré : aucune ouverture', async () => {
    const ignored = file(9, {
      status: 'ignored',
      document_id: null,
      skip_reason: 'unsupported_format',
    })
    const { container } = await openFiles({
      [FILES]: json(driveFiles([DRIVE_FILE, ignored])),
      [LINK]: apiError(404, 'document_not_found'),
    })
    await table()
    expect(screen.getAllByRole('button', { name: /^Ouvrir .* dans Drive$/ })).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: /^Ouvrir Contrat-cadre/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('document_not_found'))
    expect(container.querySelector('a')).toBeNull()
  })

  it.each([
    ['drive_not_connected', true],
    ['drive_reconnect_required', true],
    ['drive_unreachable', false],
    ['drive_unavailable', false],
  ] as const)('sans connexion utilisable : aucun nom, la raison [%s]', async (notice, opens) => {
    const { openMyDrive } = await openFiles({
      [FILES]: json(driveFiles([], { drive_notice: notice })),
    })
    expect(await screen.findByText(messageFor(notice))).toHaveAttribute('role', 'status')
    expect(screen.queryByText('Aucun fichier à afficher ici.')).not.toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    const button = screen.queryByRole('button', { name: 'Ouvrir Mon Drive' })
    expect(button !== null).toBe(opens)
    if (button !== null) await userEvent.click(button)
    expect(openMyDrive).toHaveBeenCalledTimes(opens ? 1 : 0)
  })

  it('liste relue quand le branchement change ; erreur propre au cas', async () => {
    const { spy } = await openFiles({
      [MOUNTS]: [
        json(driveMounts(DRIVE_MOUNT)),
        json(driveMounts({ ...DRIVE_MOUNT, counts: { ...DRIVE_MOUNT.counts, indexed: 5 } })),
      ],
      [FILES]: [json(driveFiles([file(1)])), apiError(404, 'drive_mount_not_found')],
      [`POST ${BASE}/drive-mounts/${DRIVE_MOUNT.id}/sync`]: json({ status: 'requested' }, 202),
    })
    await table()
    await userEvent.click(screen.getByRole('button', { name: /^Resynchroniser/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('drive_mount_not_found'))
    expect(callsTo(spy, FILES)).toHaveLength(2)

    await userEvent.click(screen.getByRole('button', { name: /^Fermer les fichiers/ }))
    expect(screen.queryByText(messageFor('drive_mount_not_found'))).not.toBeInTheDocument()
  })

  it('noms piégés en texte brut', async () => {
    const hostile: DriveFile = {
      ...DRIVE_FILE,
      name: HOSTILE_NAME,
      path: ['Contrats partagés', HOSTILE_NAME],
    }
    const { spy, container } = await openFiles({
      [FILES]: json(driveFiles([hostile])),
      [LINK]: json({ status: 'available', file_id: DRIVE_FILE_ID }),
    })
    expect(rows(await table())[0].slice(0, 2)).toEqual([
      HOSTILE_NAME,
      `Contrats partagés › ${HOSTILE_NAME}`,
    ])
    await userEvent.click(within(await table()).getByRole('button'))
    await screen.findByRole('link')

    expect(container.querySelector('script, img')).toBeNull()
    // The only link is ours, on the address of Drive.
    expect([...container.querySelectorAll('a')].map((a) => a.href)).toEqual([
      `https://drive.google.com/open?id=${DRIVE_FILE_ID}`,
    ])
    expect(spy).toHaveBeenCalledTimes(3)
  })
})
