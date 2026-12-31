import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type DriveConnection, setCsrfToken } from '../../lib/api'
import { DRIVE_RESULT_MESSAGES, messageFor } from '../../lib/errors'
import { apiError, calls, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import {
  DRIVE_CONNECTED,
  DRIVE_GUEST,
  DRIVE_NOT_CONNECTED,
  DRIVE_TO_RENEW,
  HOSTILE_NAME,
} from '../../test/fixtures'
import { MyDrivePanel } from './MyDrivePanel'
import { useDriveConnection } from './useDriveConnection'
import { useDriveResult } from './useDriveResult'

const CONNECTION = 'GET /api/drive/connection'
const AUTHORIZE = 'POST /api/drive/authorizations'
const DISCONNECT = 'DELETE /api/drive/connection'
const EXPORT = 'GET /api/drive/export-connection'
const REMOVE_EXPORT = 'DELETE /api/drive/export-connection'
const NO_EXPORT = json({ status: 'none', google_email: null })
const EXPORT_ACTIVE = json({ status: 'active', google_email: 'carole@acme.test' })

/** Wired like in the application: the connection and the result are given by their hooks. */
function Host() {
  const drive = useDriveConnection()
  const { result, clear } = useDriveResult()
  return <MyDrivePanel drive={drive} result={result} onAction={clear} />
}

async function open(connection: DriveConnection, routes: Parameters<typeof mockFetch>[0] = {}) {
  const spy = mockFetch({ [CONNECTION]: json(connection), [EXPORT]: NO_EXPORT, 'GET /api/drive/mail-connection': json({ status: 'none', google_email: null, can_connect: false, available: false }), 'GET /api/drive/calendar-connection': json({ status: 'none', google_email: null, can_connect: false, available: false }), 'GET /api/drive/mail-sending-connection': json({ status: 'none', google_email: null, can_connect: false, available: false }), ...routes })
  const view = render(<Host />)
  await screen.findByText(/^Statut :/)
  await screen.findByText(/^État :/)
  return { spy, ...view }
}

/** The panel navigates with `window.location.assign`: replaced, jsdom has no navigation. */
function stubNavigation() {
  const assign = vi.fn()
  vi.stubGlobal('location', { ...window.location, assign })
  return assign
}

const actions = () => screen.queryAllByRole('button').map((b) => b.textContent)

beforeEach(() => {
  setCsrfToken('csrf-carole')
  window.history.replaceState(null, '', '/')
})
afterEach(() => {
  setCsrfToken(null)
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  window.history.replaceState(null, '', '/')
})

describe('MyDrivePanel', () => {
  it('connecter puis statut connecté', async () => {
    const assign = stubNavigation()
    const { spy, unmount } = await open(DRIVE_NOT_CONNECTED, { [AUTHORIZE]: noContent() })
    expect(screen.getByText('Statut : Non connecté')).toBeInTheDocument()

    await userEvent.tab()
    expect(screen.getByText(/^ : la connexion de votre Drive$/, { normalizer: (t) => t }).closest('summary')).toHaveFocus()
    await userEvent.tab()
    expect(screen.getByRole('button', { name: 'Connecter mon Drive' })).toHaveFocus()
    await userEvent.keyboard('{Enter}')

    await vi.waitFor(() => expect(assign).toHaveBeenCalledOnce())
    // A fixed address of Forge, after the POST: never an address given by an answer.
    expect(assign).toHaveBeenCalledWith('/api/drive/authorize')
    expect(callsTo(spy, AUTHORIZE)[0].headers.get('X-CSRF-Token')).toBe('csrf-carole')
    expect(calls(spy).every((c) => !c.headers.has('X-Organization-Id'))).toBe(true)

    // Back from Google.
    unmount()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    window.history.replaceState(null, '', '/?drive=connected')
    await open(DRIVE_CONNECTED)
    expect(screen.getByRole('status')).toHaveTextContent(DRIVE_RESULT_MESSAGES.connected)
    expect(screen.getByText('Statut : Connecté')).toBeInTheDocument()
    expect(screen.getByText('Compte Google : carole@acme.test')).toBeInTheDocument()
  })

  it.each([
    ['connecté', DRIVE_CONNECTED, 'Connecté', ['Déconnecter mon Drive']],
    [
      'à renouveler',
      DRIVE_TO_RENEW,
      'À renouveler',
      ['Renouveler la connexion', 'Déconnecter mon Drive'],
    ],
    ['non connecté', DRIVE_NOT_CONNECTED, 'Non connecté', ['Connecter mon Drive']],
  ] as const)('statut, adresse, actions [%s]', async (_name, connection, label, offered) => {
    await open(connection)

    expect(screen.getByText(`Statut : ${label}`)).toBeInTheDocument()
    expect(screen.queryByText('Compte Google : carole@acme.test') !== null).toBe(
      connection.email !== null,
    )
    expect(actions()).toEqual(offered)
  })

  it('avertissements du mode test avant la redirection', async () => {
    const { spy } = await open(DRIVE_NOT_CONNECTED)

    const connect = screen.getByRole('button', { name: 'Connecter mon Drive' })
    // G2: Google's warning screen; G1: the connection lasts a week; read only (FR-2).
    expect(connect).toHaveAccessibleDescription(/Google affichera un avertissement/)
    expect(connect).toHaveAccessibleDescription(/renouveler chaque semaine/)
    expect(connect).toHaveAccessibleDescription(/lecture seule/)
    expect(callsTo(spy, AUTHORIZE)).toHaveLength(0)
  })

  it('confirmation de déconnexion', async () => {
    const { spy } = await open(DRIVE_CONNECTED, {
      [CONNECTION]: [json(DRIVE_CONNECTED), json(DRIVE_NOT_CONNECTED)],
      [DISCONNECT]: noContent(),
    })
    const disconnect = screen.getByRole('button', { name: 'Déconnecter mon Drive' })
    await userEvent.click(disconnect)

    const dialog = screen.getByRole('alertdialog', { name: 'Déconnecter mon Drive' })
    expect(dialog).toHaveAccessibleDescription(
      /ne pourrez plus lire aucun document venu de Drive.*dossiers que vous avez branchés.*suspendus/,
    )
    expect(within(dialog).getByRole('button', { name: 'Annuler' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Déconnecter mon Drive' })).toHaveFocus()
    expect(callsTo(spy, DISCONNECT)).toHaveLength(0)

    await userEvent.keyboard('{Enter}')
    await userEvent.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'Confirmer la déconnexion' })).toHaveFocus()
    await userEvent.keyboard('{Enter}')

    expect(await screen.findByText('Statut : Non connecté')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Votre Drive est déconnecté.')
    expect(screen.queryByText(/carole@acme\.test/)).not.toBeInTheDocument()
    expect(callsTo(spy, DISCONNECT)).toHaveLength(1)
    expect(screen.getByRole('heading', { name: 'Google Drive' })).toHaveFocus()
  })

  it('Invité : pas de connexion proposée', async () => {
    const { unmount } = await open(DRIVE_GUEST)
    expect(actions()).toEqual([])
    expect(screen.getByText(/^Vous ne pouvez pas connecter de Drive/)).toBeInTheDocument()

    // Become a Guest with a connection left: it can still be disconnected (FR-9), not renewed.
    unmount()
    vi.restoreAllMocks()
    await open({ ...DRIVE_TO_RENEW, can_connect: false })
    expect(actions()).toEqual(['Déconnecter mon Drive'])
  })

  it('Drive non disponible', async () => {
    const { unmount } = await open({ ...DRIVE_NOT_CONNECTED, drive_available: false })
    expect(screen.getByText(messageFor('drive_unavailable'))).toBeInTheDocument()
    expect(actions()).toEqual([])

    unmount()
    vi.restoreAllMocks()
    await open({ ...DRIVE_TO_RENEW, drive_available: false })
    expect(actions()).toEqual(['Déconnecter mon Drive'])
  })

  it('refus et pannes : message propre au cas, aucune navigation', async () => {
    const assign = stubNavigation()
    await open(DRIVE_NOT_CONNECTED, {
      [AUTHORIZE]: [apiError(403, 'permission_denied'), apiError(503, 'drive_unavailable')],
    })
    const connect = screen.getByRole('button', { name: 'Connecter mon Drive' })

    await userEvent.click(connect)
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('permission_denied'))
    await userEvent.click(connect)
    expect(await screen.findByText(messageFor('drive_unavailable'))).toBeInTheDocument()
    expect(assign).not.toHaveBeenCalled()
  })

  it('statut illisible : message et nouvel essai', async () => {
    mockFetch({
      [CONNECTION]: [apiError(500, 'http_error'), json(DRIVE_CONNECTED)],
      [EXPORT]: NO_EXPORT,
      'GET /api/drive/mail-connection': json({ status: 'none', google_email: null, can_connect: false, available: false }), 'GET /api/drive/calendar-connection': json({ status: 'none', google_email: null, can_connect: false, available: false }), 'GET /api/drive/mail-sending-connection': json({ status: 'none', google_email: null, can_connect: false, available: false }),
    })
    render(<Host />)
    expect(screen.getByText('Chargement de votre connexion Drive…')).toBeInTheDocument()

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('http_error'))
    await userEvent.click(screen.getByRole('button', { name: 'Réessayer' }))
    expect(await screen.findByText('Statut : Connecté')).toBeInTheDocument()
  })

  it.each(Object.entries(DRIVE_RESULT_MESSAGES))(
    'résultat ?drive=%s lu une fois, région role="status"',
    async (value, message) => {
      window.history.replaceState(null, '', `/?drive=${value}&autre=1`)
      const { unmount } = await open(DRIVE_NOT_CONNECTED)

      expect(screen.getByRole('status')).toHaveTextContent(message)
      // Read once: out of the address, so a reload does not show it again.
      expect(window.location.search).toBe('?autre=1')
      unmount()
      vi.restoreAllMocks()
      await open(DRIVE_NOT_CONNECTED)
      expect(screen.queryByText(message)).not.toBeInTheDocument()
    },
  )

  it.each(['inconnu', 'constructor', encodeURIComponent(HOSTILE_NAME), ''])(
    'résultat hors de la liste fermée ignoré [%s]',
    async (value) => {
      window.history.replaceState(null, '', `/?drive=${value}`)
      await open(DRIVE_NOT_CONNECTED)

      expect(screen.queryByRole('status')).not.toBeInTheDocument()
      expect(window.location.search).toBe('')
    },
  )

  it('adresse piégée en texte brut, aucune requête', async () => {
    const { spy, container } = await open({ ...DRIVE_CONNECTED, email: HOSTILE_NAME })
    expect(screen.getByText(`Compte Google : ${HOSTILE_NAME}`)).toBeInTheDocument()
    expect(container.querySelector('script, img, a')).toBeNull()
    expect(callsTo(spy, CONNECTION)).toHaveLength(1)
  })
})

describe('autorisation d’envoi : affichée, retirée, la connexion Drive reste (spec 022, FR-19, FR-20, AC-12)', () => {
  const exportRow = () =>
    screen.getByRole('region', { name: 'Envoi vers Google Docs et Sheets' })

  it.each([
    ['non donnée', NO_EXPORT, 'État : Non autorisé', []],
    ['donnée', EXPORT_ACTIVE, 'État : Autorisé', ['Retirer']],
    [
      'à renouveler',
      json({ status: 'reconnect_required', google_email: 'carole@acme.test' }),
      'État : À renouveler',
      ['Retirer'],
    ],
  ] as const)('%s : son état et ce qu’on peut en faire', async (_name, answer, label, offered) => {
    await open(DRIVE_CONNECTED, { [EXPORT]: answer })
    const row = exportRow()
    expect(within(row).getByText(label)).toBeInTheDocument()
    expect(row).toHaveTextContent(/n'a accès qu'aux fichiers qu'il crée lui-même/)
    expect(within(row).queryAllByRole('button').map((b) => b.textContent)).toEqual(offered)
  })

  it('retirer : demandé d’abord, retirée, la connexion Drive reste', async () => {
    const { spy } = await open(DRIVE_CONNECTED, {
      [EXPORT]: [EXPORT_ACTIVE, NO_EXPORT],
      [REMOVE_EXPORT]: noContent(),
    })
    const row = exportRow()
    expect(within(row).getByText('Compte Google : carole@acme.test')).toBeInTheDocument()
    await userEvent.click(within(row).getByRole('button', { name: 'Retirer' }))
    const dialog = screen.getByRole('alertdialog', { name: "Retirer l'autorisation d'envoi" })
    expect(dialog).toHaveAccessibleDescription(
      /aussi retirée chez Google.*fichiers déjà créés restent dans votre Drive.*connexion Drive n'est pas touchée/,
    )
    await userEvent.keyboard('{Escape}')
    expect(within(row).getByRole('button', { name: 'Retirer' })).toHaveFocus()
    expect(callsTo(spy, REMOVE_EXPORT)).toHaveLength(0)

    await userEvent.click(within(row).getByRole('button', { name: 'Retirer' }))
    await userEvent.click(screen.getByRole('button', { name: "Confirmer le retrait" }))

    expect(await within(row).findByText('État : Non autorisé')).toBeInTheDocument()
    expect(within(row).getByRole('status')).toHaveTextContent("L'autorisation d'envoi est retirée.")
    expect(callsTo(spy, REMOVE_EXPORT)).toHaveLength(1)
    // The Drive connection stays.
    expect(callsTo(spy, DISCONNECT)).toHaveLength(0)
    expect(screen.getByText('Statut : Connecté')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Déconnecter mon Drive' })).toBeInTheDocument()
  })

  it('Google injoignable : retirée dans Forge quand même, et le message le dit', async () => {
    await open(DRIVE_CONNECTED, {
      [EXPORT]: [EXPORT_ACTIVE, NO_EXPORT],
      [REMOVE_EXPORT]: apiError(503, 'drive_unreachable'),
    })
    const row = exportRow()
    await userEvent.click(within(row).getByRole('button', { name: 'Retirer' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer le retrait' }))
    expect(await within(row).findByRole('alert')).toHaveTextContent(messageFor('drive_unreachable'))
    expect(await within(row).findByText('État : Non autorisé')).toBeInTheDocument()
  })

  it('déconnecter le Drive ne touche pas à l’autorisation d’envoi', async () => {
    const { spy } = await open(DRIVE_CONNECTED, {
      [CONNECTION]: [json(DRIVE_CONNECTED), json(DRIVE_NOT_CONNECTED)],
      [EXPORT]: EXPORT_ACTIVE,
      [DISCONNECT]: noContent(),
    })
    await userEvent.click(screen.getByRole('button', { name: 'Déconnecter mon Drive' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer la déconnexion' }))
    expect(await screen.findByText('Statut : Non connecté')).toBeInTheDocument()
    expect(within(exportRow()).getByText('État : Autorisé')).toBeInTheDocument()
    expect(callsTo(spy, REMOVE_EXPORT)).toHaveLength(0)
  })
})


it('retire seulement l’autorisation de lecture des courriels après confirmation', async () => {
  const absent = { status: 'none', google_email: null, can_connect: true, available: true }
  const active = { ...absent, status: 'active', google_email: 'mail@example.test' }
  const { spy } = await open(DRIVE_CONNECTED, {
    'GET /api/drive/mail-connection': [json(active), json(absent)],
    'DELETE /api/drive/mail-connection': noContent(),
  })
  const row = await screen.findByRole('region', { name: 'Lecture de vos courriels' })
  await userEvent.click(within(row).getByRole('button', { name: 'Retirer la lecture des courriels' }))
  expect(callsTo(spy, 'DELETE /api/drive/mail-connection')).toHaveLength(0)
  await userEvent.click(screen.getByRole('button', { name: 'Confirmer le retrait' }))
  expect(await within(row).findByText('Lecture : Non autorisé')).toBeInTheDocument()
  expect(callsTo(spy, 'DELETE /api/drive/mail-connection')).toHaveLength(1)
  expect(callsTo(spy, 'DELETE /api/drive/connection')).toHaveLength(0)
  expect(callsTo(spy, 'DELETE /api/drive/export-connection')).toHaveLength(0)
})

it("autorise puis retire la lecture de l'agenda, à part de celle des courriels (spec 029)", async () => {
  const none = { status: 'none', google_email: null, can_connect: true, available: true }
  const active = { ...none, status: 'active', google_email: 'agenda@example.test' }
  const { spy } = await open(DRIVE_CONNECTED, {
    'GET /api/drive/calendar-connection': [json(active), json(none)],
    'DELETE /api/drive/calendar-connection': noContent(),
  })
  const row = await screen.findByRole('region', { name: 'Lecture de votre agenda' })
  expect(within(row).getByText('Compte Google : agenda@example.test')).toBeInTheDocument()
  await userEvent.click(within(row).getByRole('button', { name: "Retirer la lecture de l'agenda" }))
  await userEvent.click(screen.getByRole('button', { name: 'Confirmer le retrait' }))
  expect(await within(row).findByRole('button', { name: 'Autoriser la lecture de mon agenda' })).toBeInTheDocument()
  expect(callsTo(spy, 'DELETE /api/drive/calendar-connection')).toHaveLength(1)
  expect(callsTo(spy, 'DELETE /api/drive/mail-connection')).toHaveLength(0)
})

it("retire l'envoi de courriels sans toucher à la lecture (spec 041, AC-1)", async () => {
  const none = { status: 'none', google_email: null, can_connect: true, available: true }
  const active = { ...none, status: 'active', google_email: 'carole@example.test' }
  const { spy } = await open(DRIVE_CONNECTED, {
    'GET /api/drive/mail-sending-connection': [json(active), json(none)],
    'DELETE /api/drive/mail-sending-connection': noContent(),
  })
  const row = await screen.findByRole('region', { name: 'Envoi de courriels' })
  expect(within(row).getByText('Envoi : Autorisé')).toBeInTheDocument()
  await userEvent.click(within(row).getByRole('button', { name: "Retirer l'envoi de courriels" }))
  await userEvent.click(screen.getByRole('button', { name: 'Confirmer le retrait' }))
  expect(
    await within(row).findByRole('button', { name: "Autoriser l'envoi depuis mon Gmail" }),
  ).toBeInTheDocument()
  expect(callsTo(spy, 'DELETE /api/drive/mail-sending-connection')).toHaveLength(1)
  expect(callsTo(spy, 'DELETE /api/drive/mail-connection')).toHaveLength(0)
})
