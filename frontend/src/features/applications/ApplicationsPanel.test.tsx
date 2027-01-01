import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Application, type Applications, setCsrfToken } from '../../lib/api'
import { apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { PLUGGABLE, pluggableOne } from '../../test/toolServers'
import { ApplicationsPanel } from './ApplicationsPanel'

const APPLICATIONS = 'GET /api/applications'
const STATUS = 'GET /api/public-data/status'

const one = (key: Application['key'], changes: Partial<Application> = {}): Application => ({
  key,
  state: 'ready',
  account: null,
  fix: null,
  server_id: null,
  server_name: null,
  server_host: null,
  source_id: null,
  source_name: null,
  own_account: false,
  ...changes,
})
const ALL = [
  one('files'),
  one('public_data'),
  one('web', { state: 'ask_admin' }),
  one('google_drive', { account: 'carole@acme.test' }),
  one('gmail', { state: 'to_connect' }),
  one('google_calendar', { state: 'reconnect', account: 'carole@acme.test' }),
]

function open(
  found: Partial<Applications> = {},
  routes: Parameters<typeof mockFetch>[0] = {},
) {
  const onChat = vi.fn()
  const onScreen = vi.fn()
  const onPlug = vi.fn()
  const spy = mockFetch({
    [APPLICATIONS]: json({ applications: ALL, pluggable: null, planned: null, ...found }),
    [STATUS]: json({ answers: true }),
    ...routes,
  })
  render(<ApplicationsPanel orgId="org-acme" onChat={onChat} onScreen={onScreen} onPlug={onPlug} />)
  return { onChat, onScreen, onPlug, spy }
}
const names = () =>
  within(screen.getByRole('list', { name: 'Applications' }))
    .getAllByRole('heading')
    .map((title) => title.textContent)
const card = async (name: string) => {
  const title = await screen.findByRole('heading', { name })
  return within(title.closest('li')!)
}

beforeEach(() => setCsrfToken('csrf'))
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('Applications (spec 051)', () => {
  it('chaque fiche a son état, et une action seulement si elle sert (AC-1, AC-2)', async () => {
    const { onChat, onScreen } = open()
    const files = await card('Fichiers de votre appareil')
    expect(files.getByText('Prêt')).toBeVisible()
    await userEvent.upload(files.getByLabelText('Choisir un fichier'), new File(['a'], 'a.csv'))
    expect(onChat).toHaveBeenCalledWith({ files: [expect.objectContaining({ name: 'a.csv' })] })

    const data = await card('Données publiques')
    expect(await data.findByText('Prêt')).toBeVisible()
    await userEvent.click(data.getByRole('button', { name: /Chercher des données/ }))
    expect(onChat).toHaveBeenLastCalledWith({ picking: { what: 'public' } })

    const web = await card('Recherche sur le web')
    expect(web.getByText('À activer par un administrateur')).toBeVisible()
    expect(web.queryByRole('button')).not.toBeInTheDocument()

    const drive = await card('Google Drive')
    expect(drive.getByText('Compte : carole@acme.test')).toBeVisible()
    await userEvent.click(drive.getByRole('button', { name: /Choisir un fichier/ }))
    expect(onChat).toHaveBeenLastCalledWith({ picking: { what: 'drive' } })
    await userEvent.click(drive.getByRole('button', { name: /Gérer/ }))
    expect(onScreen).toHaveBeenLastCalledWith('drive')

    expect((await card('Gmail')).getByText('À connecter')).toBeVisible()
    expect((await card('Google Agenda')).getByRole('button', { name: /Reconnecter/ })).toBeVisible()
  })

  it('le service public qui ne répond pas n’est jamais dit prêt (AC-2)', async () => {
    const { spy } = open({}, { [STATUS]: [json({ answers: false }), json({ answers: true })] })
    const data = await card('Données publiques')
    expect(await data.findByText('Ne répond pas')).toBeVisible()
    expect(data.queryByRole('button', { name: /Chercher/ })).not.toBeInTheDocument()
    await userEvent.click(data.getByRole('button', { name: /Réessayer/ }))
    expect(await data.findByText('Prêt')).toBeVisible()
    expect(callsTo(spy, STATUS)).toHaveLength(2)
  })

  it('un administrateur voit où régler ce qui manque (FR-4)', async () => {
    const { onScreen } = open({
      applications: [
        one('web', { state: 'ask_admin', fix: 'organization' }),
        one('gmail', { state: 'ask_admin', fix: 'operator' }),
      ],
    })
    await userEvent.click(
      (await card('Recherche sur le web')).getByRole('button', { name: /Activer dans Organisation/ }),
    )
    expect(onScreen).toHaveBeenCalledWith('organization')
    expect(screen.getAllByText('À activer')).toHaveLength(2)
    expect((await card('Gmail')).queryByRole('button')).not.toBeInTheDocument()
  })

  it.each([
    ['facture', ['Fichiers de votre appareil', 'Google Drive', 'Gmail']],
    ['Retrouver une facture', ['Fichiers de votre appareil', 'Google Drive', 'Gmail']],
    ['donnees publiques', ['Données publiques']],
    ['DRIVE', ['Google Drive']],
  ])('« %s » trouve par nom ou par but (AC-3)', async (query, expected) => {
    open()
    await userEvent.type(await screen.findByLabelText('Rechercher une application'), query)
    expect(names()).toEqual(expected)
  })

  it('rien ne correspond : c’est dit', async () => {
    open()
    await userEvent.type(await screen.findByLabelText('Rechercher une application'), 'zzz')
    expect(screen.getByRole('status')).toHaveTextContent('Aucune application ne correspond.')
  })

  it('« À l’étude » : à part, sans aucune action, et seulement si le serveur la donne (AC-4)', async () => {
    open({
      planned: [
        { name: 'PostgreSQL', family: 'databases', reason: 'next' },
        { name: 'Supabase', family: 'databases', reason: 'next' },
      ],
    })
    const summary = await screen.findByText("À l'étude (2)")
    await userEvent.click(summary)
    const planned = summary.closest('details')!
    expect(planned).toHaveTextContent('PostgreSQL, Supabase · Prévue ensuite')
    expect(within(planned).queryByRole('button')).not.toBeInTheDocument()
  })

  it('à brancher : chacune selon son état (spec 055, AC-1, AC-4)', async () => {
    const { onPlug, onScreen } = open({
      pluggable: [PLUGGABLE, pluggableOne('GitHub', 'discovered'), pluggableOne('Linear', 'expired')],
    })
    const list = within(await screen.findByRole('list', { name: 'À brancher' }))
    const row = (name: string) => within(list.getByText(name).closest('li')!)
    await userEvent.click(row('Notion').getByRole('button', { name: /^Brancher.*Notion$/ }))
    expect(onPlug).toHaveBeenCalledExactlyOnceWith(PLUGGABLE)

    expect(row('GitHub').getByText('Hôte à permettre : github.example.com')).toBeVisible()
    expect(row('GitHub').queryByRole('button')).not.toBeInTheDocument()

    expect(row('Linear').getByText('Expiré')).toBeVisible()
    await userEvent.click(row('Linear').getByRole('button', { name: /^Gérer.*Linear$/ }))
    expect(onScreen).toHaveBeenCalledWith('tool_servers')

    await userEvent.type(screen.getByLabelText('Rechercher une application'), 'notion')
    expect(list.getAllByRole('listitem')).toHaveLength(1)
    expect(screen.queryByText('Aucune application ne correspond.')).not.toBeInTheDocument()
  })

  it('mon compte sur un serveur se connecte et se déconnecte (spec 056, AC-2, AC-7)', async () => {
    const CONNECTION = '/api/tool-servers/notion/connection'
    const mine = (state: Application['state']) =>
      one('tool_server', { state, own_account: true, server_id: 'notion', server_name: 'Notion' })
    const { spy } = open(
      {},
      {
        [APPLICATIONS]: [
          json({ applications: [mine('ready')], pluggable: null, planned: null }),
          json({ applications: [mine('to_connect')], pluggable: null, planned: null }),
        ],
        [`DELETE ${CONNECTION}`]: () => new Response(null, { status: 204 }),
        'POST /api/tool-servers/notion/authorizations': apiError(502, 'tool_server_unreachable'),
      },
    )
    await userEvent.click((await card('Notion')).getByRole('button', { name: /Se déconnecter/ }))
    const connect = await screen.findByRole('button', { name: /^Connecter.*Notion$/ })
    expect(callsTo(spy, `DELETE ${CONNECTION}`)).toHaveLength(1)
    await userEvent.click(connect)
    expect(await (await card('Notion')).findByRole('alert')).toBeVisible()
  })

  it('sans la liste du serveur, rien n’est dit à l’étude (AC-4)', async () => {
    open()
    await card('Fichiers de votre appareil')
    expect(screen.queryByText(/À l'étude/)).not.toBeInTheDocument()
  })

  it('« Connecter » : l’accord se donne à part, puis l’état est relu (AC-2)', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const popup = vi.spyOn(window, 'open').mockReturnValue({} as Window)
    open(
      {},
      {
        [APPLICATIONS]: [
          json({ applications: ALL, planned: null }),
          json({ applications: [one('gmail', { account: 'carole@acme.test' })], planned: null }),
        ],
        'POST /api/drive/mail-authorizations': noContent(),
        'GET /api/drive/mail-connection': json({
          status: 'active',
          google_email: 'carole@acme.test',
          can_connect: true,
          available: true,
        }),
      },
    )
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    await user.click((await card('Gmail')).getByRole('button', { name: /Connecter/ }))
    expect(await screen.findByText(/Autorisation en attente/)).toBeVisible()
    expect(popup).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(2_100)
    expect(await (await card('Gmail')).findByText('Prêt')).toBeVisible()
  })

  it('une base ouverte a sa fiche ; à qui la gère, « Ajouter une base » (spec 052)', async () => {
    const { onChat, onScreen } = open({
      applications: [
        one('postgresql', { source_id: 'shop', source_name: 'Boutique' }),
        one('supabase', { state: 'ask_admin', fix: 'databases' }),
      ],
    })
    const shop = await card('Boutique')
    expect(shop.getByText('PostgreSQL')).toBeVisible()
    await userEvent.click(shop.getByRole('button', { name: /Choisir des données/ }))
    expect(onChat).toHaveBeenCalledWith({ picking: { what: 'company', sourceId: 'shop' } })
    await userEvent.click((await card('Supabase')).getByRole('button', { name: /Ajouter une base/ }))
    expect(onScreen).toHaveBeenCalledWith('data_sources')
  })

  it('un nom de serveur externe reste un texte', async () => {
    const name = '<img src=x onerror=alert(1)>'
    const { onChat } = open({
      applications: [
        one('tool_server', { server_id: 's-1', server_name: name, server_host: 'mcp.acme.test' }),
      ],
    })
    const server = await card(name)
    expect(document.querySelector('img')).toBeNull()
    await userEvent.click(server.getByRole('button', { name: /Utiliser/ }))
    expect(onChat).toHaveBeenCalledWith({ serverId: 's-1' })
  })

  it('un refus du serveur est dit, avec « Réessayer »', async () => {
    open({}, { [APPLICATIONS]: [apiError(500, 'internal_error'), json({ applications: ALL, planned: null })] })
    await userEvent.click(await screen.findByRole('button', { name: 'Réessayer' }))
    expect(await screen.findByRole('list', { name: 'Applications' })).toBeVisible()
  })
})
