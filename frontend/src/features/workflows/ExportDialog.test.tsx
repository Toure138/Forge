import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ResultExportCheck, ResultExportRequest, WorkflowFinal } from '../../lib/api'
import { setCsrfToken } from '../../lib/api'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { AS_MEMBER, LAUNCH_PREVIEW } from '../../test/fixtures'
import { RUN, RUN_RESULT } from '../../test/workflowRun'
import { WorkflowResult } from './WorkflowResult'

const CHECK = `GET /api/workflow-runs/${RUN}/exports/check`
const SEND = `POST /api/workflow-runs/${RUN}/exports`
const CONNECTION = 'GET /api/drive/export-connection'
const AUTHORIZE = 'POST /api/drive/export-authorizations'
const ALLOWED: ResultExportCheck = { allowed: true, reason: null, authorized: true }
const DOC_ID = '1AbCdEfGhIjKlMnOpQrStUv'
const CREATED = { url: `https://docs.google.com/document/d/${DOC_ID}/edit`, kind: 'document' }
const TITLE = 'Comparer des contrats – 26/12/2026'
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/

function show(routes: Record<string, Handler | Handler[]>, final: WorkflowFinal = RUN_RESULT) {
  const fetch = mockFetch({ [CHECK]: json(ALLOWED), ...routes })
  render(
    <WorkflowResult
      organization={AS_MEMBER}
      workflowName={LAUNCH_PREVIEW.name}
      runId={RUN}
      steps={LAUNCH_PREVIEW.steps}
      final={final}
    />,
  )
  return fetch
}

/** Opens the confirmation of `kind`, once the server said it may be sent. */
async function confirm(kind: 'Docs' | 'Sheets' = 'Docs') {
  await userEvent.click(screen.getByRole('button', { name: `Envoyer vers Google ${kind}` }))
  const dialog = await screen.findByRole('dialog', { name: `Envoyer vers Google ${kind}` })
  await within(dialog).findByRole('textbox', { name: 'Titre du fichier' })
  return dialog
}

const sent = (fetch: ReturnType<typeof mockFetch>) =>
  callsTo(fetch, SEND).map((c) => c.body as ResultExportRequest)

beforeEach(() => {
  setCsrfToken('csrf-carole')
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 11, 26, 10, 0))
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  setCsrfToken(null)
})

describe('confirmation de l’envoi (FR-2, FR-3, AC-1, AC-15)', () => {
  it('dit le type, le titre, le contenu et la place du fichier ; Envoyer crée un fichier et montre son lien', async () => {
    const fetch = show({ [SEND]: json(CREATED, 201) })
    const dialog = await confirm()

    const title = within(dialog).getByRole('textbox', { name: 'Titre du fichier' })
    expect(title).toHaveValue(TITLE)
    expect(title).toHaveAttribute('maxLength', '200')
    expect(dialog).toHaveTextContent('Ce document contiendra 1 section, 1 tableau et 1 source.')
    expect(within(dialog).getByRole('checkbox', { name: 'Inclure les sources' })).toBeChecked()
    expect(dialog).toHaveAccessibleDescription(
      /créé dans votre Google Drive.*visible que par vous tant que vous ne le partagez pas.*Forge ne pourra plus le modifier ni le supprimer/,
    )
    expect(callsTo(fetch, SEND)).toHaveLength(0)

    await userEvent.click(within(dialog).getByRole('button', { name: 'Envoyer' }))

    const link = await within(dialog).findByRole('link', { name: 'Ouvrir dans Google Docs' })
    expect(link).toHaveAttribute('href', `https://docs.google.com/document/d/${DOC_ID}/edit`)
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(link).toHaveFocus()
    expect(within(dialog).getByRole('status')).toHaveTextContent(
      'Le fichier est créé dans votre Google Drive.',
    )
    const [request] = sent(fetch)
    expect(request).toEqual({
      kind: 'document',
      title: TITLE,
      with_sources: true,
      confirmation_id: expect.stringMatching(UUID),
      result: RUN_RESULT,
    })
    expect(callsTo(fetch, SEND)[0].headers.get('X-CSRF-Token')).toBe('csrf-carole')
  })

  it('le titre se change, ne peut pas être vide, et reste borné à 200 signes', async () => {
    const fetch = show({ [SEND]: json(CREATED, 201) })
    const dialog = await confirm()
    const title = within(dialog).getByRole('textbox', { name: 'Titre du fichier' })
    const send = within(dialog).getByRole('button', { name: 'Envoyer' })

    await userEvent.clear(title)
    await userEvent.type(title, '   ')
    await userEvent.click(send)
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Donnez un titre au fichier.')
    expect(title).toHaveAttribute('aria-invalid', 'true')
    expect(callsTo(fetch, SEND)).toHaveLength(0)

    await userEvent.clear(title)
    await userEvent.type(title, '  Bilan des préavis ')
    await userEvent.click(send)
    await within(dialog).findByRole('link', { name: 'Ouvrir dans Google Docs' })
    expect(sent(fetch).map((r) => r.title)).toEqual(['Bilan des préavis'])
  })

  it('sources : retirées si la case est décochée ; un Sheet n’en a pas (FR-9, AC-6)', async () => {
    const fetch = show({
      [SEND]: [json(CREATED, 201), json({ url: CREATED.url, kind: 'spreadsheet' }, 201)],
    })
    let dialog = await confirm()
    await userEvent.click(within(dialog).getByRole('checkbox', { name: 'Inclure les sources' }))
    expect(dialog).toHaveTextContent('Ce document contiendra 1 section et 1 tableau, sans les sources.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Envoyer' }))
    await within(dialog).findByRole('link')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Fermer' }))

    dialog = await confirm('Sheets')
    expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument()
    expect(dialog).toHaveTextContent('Ce tableur contiendra 1 onglet, un par tableau. Les sources n’y figurent pas.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Envoyer' }))
    // The address is not that of a Sheet: no link at all.
    await within(dialog).findByText(/Le fichier est créé/)
    expect(within(dialog).queryByRole('link')).not.toBeInTheDocument()

    expect(sent(fetch).map((r) => [r.kind, r.with_sources])).toEqual([
      ['document', false],
      ['spreadsheet', false],
    ])
  })

  it('sources : compte les numéros distincts, comme le serveur (revue m4)', async () => {
    const [cited] = RUN_RESULT.citations
    const second = { ...cited, n: 2, chunk_id: 'chunk-autre' }
    const final = { ...RUN_RESULT, citations: [cited, { ...cited, chunk_id: 'chunk-voisin' }, second] }
    show({}, final)
    const dialog = await confirm()
    expect(dialog).toHaveTextContent('Ce document contiendra 1 section, 1 tableau et 2 sources.')
  })

  it('fermer sans envoyer n’envoie rien ; le focus revient au bouton (AC-1)', async () => {
    const fetch = show({})
    await confirm()
    await userEvent.click(screen.getByRole('button', { name: 'Annuler' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Envoyer vers Google Docs' })).toHaveFocus()

    await confirm('Sheets')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Envoyer vers Google Sheets' })).toHaveFocus()
    expect(callsTo(fetch, SEND)).toHaveLength(0)
  })

  it('un seul envoi par clic ; un nouvel envoi demande une nouvelle confirmation (FR-5, FR-6)', async () => {
    let answer: (response: Response) => void = () => undefined
    const pending = new Promise<Response>((resolve) => {
      answer = resolve
    })
    const fetch = show({ [SEND]: [() => pending, json(CREATED, 201)] })
    let dialog = await confirm()
    const send = within(dialog).getByRole('button', { name: 'Envoyer' })
    await userEvent.dblClick(send)
    await userEvent.click(send)
    expect(send).toHaveAttribute('aria-disabled', 'true')
    expect(callsTo(fetch, SEND)).toHaveLength(1)
    answer(new Response(JSON.stringify(CREATED), { status: 201 }))
    await within(dialog).findByRole('link')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Fermer' }))

    dialog = await confirm()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Envoyer' }))
    await within(dialog).findByRole('link')
    const [first, second] = sent(fetch)
    expect(first.confirmation_id).not.toBe(second.confirmation_id)
  })

  it.each([
    ['export_refused', 502, "Google n'a pas accepté la création du fichier. Réessayez dans quelques minutes."],
    ['export_uncertain', 504, 'Le fichier a peut-être été créé : vérifiez votre Google Drive avant de réessayer.'],
    ['result_access_lost', 409, "Ce résultat ne peut plus être envoyé : une partie des informations n'est plus disponible pour vous."],
  ])('échec %s : le message de la liste, annoncé ; le titre reste (FR-23, FR-24, AC-13)', async (code, status, message) => {
    const fetch = show({ [SEND]: [apiError(status, code), json(CREATED, 201)] })
    const dialog = await confirm()
    const title = within(dialog).getByRole('textbox', { name: 'Titre du fichier' })
    await userEvent.clear(title)
    await userEvent.type(title, 'Mon bilan')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Envoyer' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(message)
    expect(dialog).not.toHaveTextContent('Raw server message')
    expect(title).toHaveValue('Mon bilan')
    // Never sent again alone (Q8): the person decides.
    expect(callsTo(fetch, SEND)).toHaveLength(1)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Envoyer' }))
    await within(dialog).findByRole('link')
    expect(sent(fetch).map((r) => r.title)).toEqual(['Mon bilan', 'Mon bilan'])
  })

  it('l’organisation coupe l’envoi entre-temps : les boutons partent, le message reste', async () => {
    show({ [SEND]: apiError(403, 'result_export_disabled') })
    const dialog = await confirm()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Envoyer' }))
    expect(await screen.findByText("L'envoi vers Google est coupé dans votre organisation.")).toHaveFocus()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Envoyer vers/ })).not.toBeInTheDocument()
  })
})

describe('autorisation d’envoi : une fenêtre à part, puis l’envoi reprend (FR-17, FR-22, AC-11)', () => {
  it('sans autorisation : la confirmation le dit ; Envoyer ouvre la page de Google, puis envoie avec le même titre', async () => {
    vi.useRealTimers()
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const open = vi.fn(() => ({}) as Window)
    vi.stubGlobal('open', open)
    const fetch = show({
      [CHECK]: json({ ...ALLOWED, authorized: false }),
      [AUTHORIZE]: noContent(),
      [CONNECTION]: [
        json({ status: 'none', google_email: null }),
        json({ status: 'active', google_email: 'carole@acme.test' }),
      ],
      [SEND]: json(CREATED, 201),
    })
    const dialog = await confirm()
    expect(dialog).toHaveTextContent(/Forge n'aura accès qu'aux fichiers qu'il crée lui-même/)
    const title = within(dialog).getByRole('textbox', { name: 'Titre du fichier' })
    await userEvent.clear(title)
    await userEvent.type(title, 'Mon bilan')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Envoyer' }))

    await waitFor(() => expect(open).toHaveBeenCalledOnce())
    expect(open.mock.calls[0]).toEqual(expect.arrayContaining(['/api/drive/export-authorize']))
    expect(callsTo(fetch, AUTHORIZE)).toHaveLength(1)
    expect(within(dialog).getByRole('status')).toHaveTextContent(/fenêtre de Google/)
    expect(callsTo(fetch, SEND)).toHaveLength(0)

    await vi.advanceTimersByTimeAsync(4_000)
    await within(dialog).findByRole('link', { name: 'Ouvrir dans Google Docs' })
    expect(sent(fetch).map((r) => r.title)).toEqual(['Mon bilan'])
  })

  it('autorisation retirée chez Google : le message propose de la redonner, puis l’envoi reprend', async () => {
    vi.useRealTimers()
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.stubGlobal('open', vi.fn(() => ({}) as Window))
    const fetch = show({
      [SEND]: [apiError(409, 'export_reconnect_required'), json(CREATED, 201)],
      [AUTHORIZE]: noContent(),
      [CONNECTION]: json({ status: 'active', google_email: 'carole@acme.test' }),
    })
    const dialog = await confirm()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Envoyer' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      "Votre autorisation d'envoi vers Google n'est plus valable.",
    )
    await userEvent.click(within(dialog).getByRole('button', { name: 'Autoriser Forge' }))
    await vi.advanceTimersByTimeAsync(2_000)
    await within(dialog).findByRole('link', { name: 'Ouvrir dans Google Docs' })
    const [first, second] = sent(fetch)
    expect(second.title).toBe(first.title)
    expect(second.confirmation_id).not.toBe(first.confirmation_id)
  })
})
