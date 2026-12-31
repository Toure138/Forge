import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type DataOrigin, type DataSourceView, setCsrfToken } from '../../lib/api'
import { ADD_RAG, LIST, added, attachment, listed } from '../../test/attachments'
import { openAdd } from '../../test/composer'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { GEMINI_MODEL, MEMBER_PERMISSIONS } from '../../test/fixtures'
import { ChatPanel } from '../chat/ChatPanel'
import { DraftMemoryContext, createDraftMemory } from '../chat/chatDraft'
import { HOME_TITLE } from '../chat/ForgeConversation'
import { CompanyDataAllowed } from '../applications/allowed'
import { daysOf, myTimezone } from './requests'

const NAME = "Données de l'entreprise"
const PREVIEW = 'POST /api/data-sources/shop/preview'
const TAKE = `${ADD_RAG}/data`
const HOSTILE = '<img src=x onerror=alert(1)>'
const SHOP: DataSourceView = {
  id: 'shop',
  name: 'Boutique',
  kind: 'postgresql',
  level: 'confidential',
  tables: [
    {
      id: 'sales',
      label: 'Ventes',
      columns: [
        { name: 'le', kind: 'date' },
        { name: 'montant', kind: 'number' },
        { name: 'etat', kind: 'text' },
      ],
    },
    { id: 'stock', label: HOSTILE, columns: [{ name: 'article', kind: 'text' }] },
  ],
}
const OTHER: DataSourceView = {
  ...SHOP,
  id: 'other',
  name: 'Comptabilité',
  tables: [{ id: 'bills', label: 'Factures', columns: [{ name: 'numero', kind: 'text' }] }],
}
const seen = (total_rows: number | null, rows = [['31/12/2026', '12500', HOSTILE]]) =>
  json({ columns: ['le', 'montant', 'etat'], rows, total_rows, max_rows: 20_000 })
const [MONDAY, SUNDAY] = daysOf('week', new Date())
const ORIGIN: DataOrigin = {
  source: 'database',
  kind: 'postgresql',
  source_id: 'shop',
  name: 'Boutique',
  table: 'Ventes',
  request: {
    table_id: 'sales',
    filters: [{ column: 'etat', test: 'equal', values: ['confirmée'] }],
    summary: null,
    timezone: 'Europe/Paris',
  },
  rows: 2,
  taken_at: '2026-12-31T09:00:00Z',
}
const TAKEN = {
  id: 'file-data',
  name: 'Ventes.xlsx',
  media_type: 'xlsx' as const,
  status: 'indexed' as const,
  reading: 'immediate' as const,
  origin: ORIGIN,
}

async function open({
  routes = {},
  allowed = true,
  sourceId,
}: {
  routes?: Parameters<typeof mockFetch>[0]
  allowed?: boolean
  sourceId?: string
} = {}) {
  const usable = json({
    models: [GEMINI_MODEL],
    default_model_id: GEMINI_MODEL.id,
    confidential_scope: false,
    not_permitted_for_confidential: [],
  })
  const spy = mockFetch({
    'GET /api/configured-agents': json([]),
    'GET /api/agents': json(['assistant', 'rag'].map((name) => ({ name, description: name }))),
    'GET /api/tool-servers': json({ available: false, servers: [] }),
    'GET /api/agents/assistant/models': usable,
    'GET /api/agents/rag/models': usable,
    'GET /api/knowledge-bases': json([]),
    'GET /api/forge': json({ knowledge_bases: [] }),
    'GET /api/agent-guide': json({ guide: null }),
    'GET /api/data-sources': json({ sources: [SHOP, OTHER] }),
    [PREVIEW]: seen(2),
    [TAKE]: json(added(TAKEN), 201),
    [LIST]: json(listed(attachment(TAKEN))),
    ...routes,
  })
  const memory = createDraftMemory()
  if (sourceId !== undefined) memory.askPicking({ what: 'company', sourceId })
  render(
    <CompanyDataAllowed value={allowed}>
      <DraftMemoryContext value={memory}>
        <ChatPanel orgId="org-acme" permissions={MEMBER_PERMISSIONS} forgeHome />
      </DraftMemoryContext>
    </CompanyDataAllowed>,
  )
  await screen.findByText(HOME_TITLE)
  return spy
}
const pick = async () => {
  await openAdd()
  await userEvent.click(screen.getByRole('button', { name: NAME }))
  await userEvent.click(await screen.findByRole('button', { name: 'Ventes' }))
  return within(screen.getByRole('dialog', { name: NAME }))
}
const press = (name: string) => userEvent.click(screen.getByRole('button', { name }))

beforeEach(() => setCsrfToken('csrf'))
afterEach(() => vi.restoreAllMocks())

describe("prendre des données de l'entreprise (spec 052)", () => {
  it('table, période, filtre, aperçu, puis jointes ; le texte tapé reste (AC-7, AC-10)', async () => {
    const spy = await open()
    const message = screen.getByLabelText('Message')
    await userEvent.type(message, 'Combien cette semaine ?')
    const dialog = await pick()
    expect(dialog.getByRole('heading', { name: 'Ventes' })).toHaveFocus()
    expect(dialog.getByText('Boutique · Confidentiel')).toBeVisible()
    expect(await dialog.findByText('2 lignes, dont 1 affichées')).toBeVisible()
    expect(dialog.getByRole('cell', { name: HOSTILE })).toBeVisible()
    expect(document.querySelector('img')).toBeNull()

    await press('Cette semaine')
    expect(dialog.queryByRole('table')).not.toBeInTheDocument() // no longer what would be taken
    await press('Ajouter un filtre')
    expect(dialog.getByLabelText('Colonne, filtre 1')).toHaveFocus()
    await userEvent.selectOptions(dialog.getByLabelText('Colonne, filtre 1'), 'etat')
    // The values seen in the first rows are offered, as texts.
    expect(document.querySelector('datalist option')).toHaveValue(HOSTILE)
    await press('Voir') // nothing is asked without the value
    expect(callsTo(spy, PREVIEW)).toHaveLength(1)
    await userEvent.type(dialog.getByLabelText('Valeur, filtre 1'), 'confirmée')
    await press('Voir')
    await dialog.findByRole('table')
    await press('Utiliser ces données')

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(message).toHaveValue('Combien cette semaine ?')
    const asked = {
      table_id: 'sales',
      filters: [
        { column: 'le', test: 'at_least', values: [MONDAY] },
        { column: 'le', test: 'at_most', values: [SUNDAY] },
        { column: 'etat', test: 'equal', values: ['confirmée'] },
      ],
      summary: null,
      timezone: myTimezone(),
    }
    expect(callsTo(spy, PREVIEW).at(-1)?.body).toEqual(asked)
    expect(callsTo(spy, TAKE).map(({ body }) => body)).toEqual([{ source_id: 'shop', ...asked }])

    const file = within(await screen.findByRole('list', { name: 'Fichiers joints' }))
    expect(file.getByText('Base PostgreSQL : Boutique')).toBeVisible()
    await userEvent.click(file.getByText('Provenance'))
    expect(file.getByText('Table : Ventes')).toBeVisible()
    expect(file.getByText('etat : confirmée')).toBeVisible()
    expect(file.getByText(/^2 lignes, le 31.12.2026/)).toBeVisible()
  })

  it('trop de lignes : rien à prendre, et un résumé le permet (AC-9)', async () => {
    const spy = await open({ routes: { [PREVIEW]: [seen(null), seen(1)] } })
    const dialog = await pick()
    expect(await dialog.findByRole('alert')).toHaveTextContent('Ajoutez un filtre, ou choisissez « Résumé »')
    expect(dialog.getByRole('button', { name: 'Utiliser ces données' })).toBeDisabled()
    await press('Résumé')
    await userEvent.selectOptions(dialog.getByLabelText('Par'), 'le')
    await userEvent.selectOptions(dialog.getByLabelText('Chaque'), 'mois')
    await press('Ajouter un calcul')
    await press('Voir')
    await dialog.findByRole('table')
    expect(callsTo(spy, PREVIEW).at(-1)?.body).toMatchObject({
      summary: {
        by: [{ column: 'le', each: 'month' }],
        measures: [
          { does: 'sum', column: 'montant' },
          { does: 'average', column: 'montant' },
        ],
      },
    })
    expect(dialog.getByRole('button', { name: 'Utiliser ces données' })).toBeEnabled()
  })

  it('une base qui ne répond pas le dit, garde les choix, et se réessaie (AC-12)', async () => {
    const down = apiError(502, 'data_source_unreachable')
    await open({ routes: { [PREVIEW]: [down, seen(2)], [TAKE]: [down, json(added(TAKEN), 201)] } })
    const dialog = await pick()
    expect(await dialog.findByRole('alert')).toHaveTextContent('La base ne répond pas')
    await press('Réessayer')
    await dialog.findByRole('table')
    await press('Utiliser ces données')
    expect(await dialog.findByRole('alert')).toHaveTextContent('La base ne répond pas')
    await press('Réessayer')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('au clavier : retirer un filtre garde le focus dans la fenêtre, « Échap » la ferme (AC-15)', async () => {
    await open()
    const dialog = await pick()
    await press('Ajouter un filtre')
    await press('Retirer le filtre 1')
    await waitFor(() => expect(dialog.getByRole('button', { name: 'Ajouter un filtre' })).toHaveFocus())
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: NAME })).toHaveFocus()
  })

  it('depuis « Applications », seulement la base choisie ; sans base ouverte, rien (AC-6)', async () => {
    await open({ sourceId: 'other' })
    const dialog = within(await screen.findByRole('dialog', { name: NAME }))
    expect(await dialog.findByRole('button', { name: 'Factures' })).toBeVisible()
    expect(dialog.queryByText(/Boutique/)).not.toBeInTheDocument()
  })

  it('rien ne se propose à qui aucune base n’est ouverte (AC-6)', async () => {
    await open({ allowed: false, sourceId: 'shop' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await openAdd()
    expect(screen.queryByRole('button', { name: NAME })).not.toBeInTheDocument()
  })
})
