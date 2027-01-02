import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type DataSourceAdmin, type DataSourcesAdmin, setCsrfToken } from '../../lib/api'
import { apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { DataSourcesPanel } from './DataSourcesPanel'

const LIST = 'GET /api/data-sources/manage'
const CREATE = 'POST /api/data-sources'
const TABLES = 'GET /api/data-sources/shop/tables'
const OPEN = 'PUT /api/data-sources/shop/tables'
const HOST = 'db.acme.test:5432'
const HOSTILE = '<img src=x onerror=alert(1)>'
const SHOP: DataSourceAdmin = {
  id: 'shop',
  name: 'Boutique',
  kind: 'postgresql',
  host: 'db.acme.test',
  port: 5432,
  database: 'boutique',
  username: 'forge_lecture',
  level: 'standard',
  audience: 'admins',
  people: [],
  host_allowed: true,
  has_certificate: false,
  tables: [],
}
const FOUND = {
  more: false,
  tables: [
    {
      schema_name: 'public',
      name: 'ventes',
      view: false,
      filtered: true,
      columns: [
        { name: 'le', kind: 'date' },
        { name: 'secret', kind: 'text' },
      ],
    },
    { schema_name: 'compta', name: HOSTILE, view: true, filtered: false, columns: [{ name: 'a', kind: 'text' }] },
  ],
}
const opened = { ...SHOP, tables: [{ id: 't', label: 'Ventes', schema_name: 'public', name: 'ventes', columns: [{ name: 'le', kind: 'date' as const }] }] }

function open(data: Partial<DataSourcesAdmin> = {}, routes: Parameters<typeof mockFetch>[0] = {}) {
  const spy = mockFetch({
    [LIST]: json({ available: true, hosts: [HOST], max_sources: 10, sources: [], ...data }),
    [CREATE]: json(SHOP, 201),
    [TABLES]: json(FOUND),
    [OPEN]: json(opened),
    ...routes,
  })
  render(<DataSourcesPanel organization={{ id: 'org-acme' }} />)
  return spy
}
const press = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }))
const type = (label: string, value: string) => userEvent.type(screen.getByLabelText(label), value)

beforeEach(() => setCsrfToken('csrf'))
afterEach(() => vi.restoreAllMocks())

describe('Bases de données (spec 052)', () => {
  it('une base s’ajoute, puis ses tables se choisissent ; rien d’ouvert d’avance (AC-1, AC-5)', async () => {
    const spy = open({}, { [CREATE]: [apiError(422, 'data_role_can_write'), json(SHOP, 201)] })
    // Nothing else to do here: the form is there, without a click.
    expect(await screen.findByLabelText('Adresse')).toHaveValue(HOST) // the only one allowed
    expect(screen.queryByRole('button', { name: 'Annuler' })).not.toBeInTheDocument()
    await type('Nom de la base', 'boutique')
    await type('Utilisateur', 'forge_lecture')
    await type('Mot de passe', 'un secret')
    await type('Nom affiché', 'Boutique')
    expect(screen.getByLabelText('Standard')).not.toBeChecked()
    expect(screen.getByLabelText('Administrateurs seulement')).toBeChecked()
    await press('Ajouter')
    expect(callsTo(spy, CREATE)).toHaveLength(0) // its level is chosen by the person
    await userEvent.click(screen.getByLabelText('Standard'))
    await press('Ajouter')
    expect(await screen.findByRole('alert')).toHaveTextContent('Donnez un compte en lecture seule')
    expect(screen.getByLabelText('Mot de passe')).toHaveAttribute('type', 'password')
    await press('Ajouter')

    const form = within(await screen.findByRole('form', { name: 'Tables de Boutique' }))
    expect(callsTo(spy, CREATE).at(-1)?.body).toEqual({
      name: 'Boutique',
      level: 'standard',
      audience: 'admins',
      people: [],
      connection: {
        kind: 'postgresql',
        host: 'db.acme.test',
        port: 5432,
        database: 'boutique',
        username: 'forge_lecture',
        password: 'un secret',
        certificate: null,
      },
    })
    const boxes = await form.findAllByRole('checkbox')
    expect(boxes).toHaveLength(2)
    boxes.forEach((box) => expect(box).not.toBeChecked())
    expect(document.querySelector('img')).toBeNull()
    expect(form.getByText('Lignes selon la personne')).toBeVisible()
    expect(form.getByText('Toutes les lignes')).toBeVisible()

    await userEvent.click(form.getByLabelText('ventes'))
    await userEvent.click(form.getByText(/Colonnes \(2 sur 2\)/))
    await userEvent.click(form.getByLabelText(/^secret/))
    await press('Enregistrer')
    await waitFor(() => expect(callsTo(spy, OPEN)).toHaveLength(1))
    expect(callsTo(spy, OPEN)[0].body).toEqual({
      tables: [{ schema_name: 'public', name: 'ventes', label: 'ventes', columns: ['le'] }],
    })
    expect(await screen.findByText('Tables : Ventes')).toBeVisible()
  })

  it('une adresse de connexion collée remplit tout, et n’est plus à l’écran ; non permise, elle est dite', async () => {
    const spy = open()
    const field = await screen.findByLabelText(/^Coller l'adresse/)
    await userEvent.click(field)
    await userEvent.paste('mysql://a')
    expect(screen.getByText(/^Elle commence par postgresql/)).toBeVisible()
    await userEvent.clear(field)
    await userEvent.paste('postgresql://moi:secret@ailleurs.test/stock')
    expect(screen.getByText(/^ailleurs\.test:5432 n'est pas permise/)).toBeVisible()
    expect(screen.getByLabelText('Adresse')).toHaveValue('')

    await userEvent.paste(`postgresql://forge_lecture:un%20secret@${HOST}/boutique`)
    expect(field).toHaveValue('')
    await userEvent.click(screen.getByLabelText('Standard'))
    await press('Ajouter')
    await waitFor(() => expect(callsTo(spy, CREATE)).toHaveLength(1))
    expect(callsTo(spy, CREATE)[0].body).toMatchObject({
      name: 'boutique',
      connection: { host: 'db.acme.test', port: 5432, database: 'boutique', username: 'forge_lecture', password: 'un secret' },
    })
  })

  it('changer l’adresse redemande le mot de passe ; l’accès change sans lui (AC-4)', async () => {
    const CONNECT = 'PUT /api/data-sources/shop/connection'
    const UPDATE = 'PATCH /api/data-sources/shop'
    const spy = open(
      { sources: [SHOP] },
      {
        [CONNECT]: json(SHOP),
        [UPDATE]: json({ ...SHOP, audience: 'chosen', people: ['bob'] }),
        'GET /api/organization/members': json([
          { user_id: 'bob', name: 'Bob', email: 'bob@acme.test', role: 'member' },
          { user_id: 'dave', name: 'Dave', email: 'dave@acme.test', role: 'guest' },
        ]),
      },
    )
    await userEvent.click(await screen.findByRole('button', { name: /^Connexion/ }))
    expect(screen.getByLabelText('Mot de passe')).toHaveValue('')
    await press('Enregistrer')
    expect(callsTo(spy, CONNECT)).toHaveLength(0)
    await press('Annuler')
    await press(/^Accès/)
    expect(screen.queryByLabelText('Mot de passe')).not.toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('Personnes choisies', { selector: 'input[type=radio]' }))
    await userEvent.click(await screen.findByLabelText(/Bob/))
    expect(screen.queryByLabelText(/Dave/)).not.toBeInTheDocument() // a guest attaches nothing
    await press('Enregistrer')
    await waitFor(() =>
      expect(callsTo(spy, UPDATE).map(({ body }) => body)).toEqual([
        { name: 'Boutique', level: 'standard', audience: 'chosen', people: ['bob'] },
      ]),
    )
    expect(await screen.findByText('Standard · Personnes choisies (1)')).toBeVisible()
  })

  it('le retrait se confirme ; sans adresse permise, rien à ajouter', async () => {
    const DELETE = 'DELETE /api/data-sources/shop'
    const spy = open(
      { sources: [SHOP] },
      {
        [LIST]: [
          json({ available: true, hosts: [HOST], max_sources: 10, sources: [SHOP] }),
          json({ available: false, hosts: [], max_sources: 10, sources: [] }),
        ],
        [DELETE]: noContent(),
      },
    )
    await userEvent.click(await screen.findByRole('button', { name: /^Retirer/ }))
    expect(callsTo(spy, DELETE)).toHaveLength(0)
    await press('Retirer la base')
    expect(await screen.findByText(/À activer dans la configuration/)).toBeVisible()
    expect(callsTo(spy, DELETE)).toHaveLength(1)
    expect(screen.queryByRole('button', { name: 'Ajouter une base' })).not.toBeInTheDocument()
  })
})
