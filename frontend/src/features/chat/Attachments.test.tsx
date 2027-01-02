import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCsrfToken } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { THREAD } from '../../test/analysis'
import { ADD, LIST, added, attachment, listed, pdf } from '../../test/attachments'
import { type Handler, apiError, callsTo, json, jsonResponse, mockFetch, noContent } from '../../test/fetch'
import { HOSTILE_NAME } from '../../test/fixtures'
import { jpeg, previewRef, previewRoute, stubObjectUrls } from '../../test/previews'
import { AttachFile, Attachments } from './Attachments'
import { OFFER, OFFERED, READ } from '../../test/photos'
import { useAttachments } from './useAttachments'

const DELETE = `DELETE /api/conversations/${THREAD}/attachments/file-offre`
const onNew = vi.fn()
const nothing = () => {}

function Panel({ canAdd, isAnswering }: { canAdd: boolean; isAnswering?: boolean }) {
  const files = useAttachments('org-acme', THREAD, nothing, true)
  return (
    <>
      <Attachments files={files} canAdd={canAdd} isAnswering={isAnswering} hasStarted onNew={onNew} />
      <AttachFile onChoose={files.choose} />
    </>
  )
}

function show(routes: Record<string, Handler | Handler[]>, canAdd = true) {
  const spy = mockFetch({ [LIST]: json(listed()), ...routes })
  render(<Panel canAdd={canAdd} />)
  return spy
}

const input = () => screen.getByLabelText('Joindre un fichier')
const button = (name: string | RegExp) => screen.getByRole('button', { name })
const announced = () => document.querySelector('[role="status"]')?.textContent

async function choose(...files: File[]) {
  await userEvent.upload(input(), files)
}

async function level(file: string, name: 'Standard' | 'Confidentiel') {
  const group = screen.getByRole('group', { name: `Joindre ${file} comme` })
  await userEvent.click(within(group).getByRole('button', { name }))
}

beforeEach(() => {
  setCsrfToken('csrf-carole')
  onNew.mockReset()
})
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('Attachments (spec 017)', () => {
  it('dit quoi choisir tant que le niveau attend', async () => {
    show({ [ADD]: () => new Promise(() => {}) })
    await choose(pdf('Offre.pdf'))
    expect(await screen.findByText('Choisissez pour continuer :')).toBeVisible()
    await level('Offre.pdf', 'Standard')
    await waitFor(() => expect(screen.queryByText('Choisissez pour continuer :')).not.toBeInTheDocument())
  })

  it('nom en texte, taille, niveau, état, volume et limite (FR-12)', async () => {
    show({
      [LIST]: json(
        listed(
          attachment({ id: '1', name: HOSTILE_NAME, status: 'pending', level: 'confidential' }),
          attachment({ id: '2', name: 'Lu.pdf', status: 'processing' }),
          attachment({ id: '3', name: 'Prêt.pdf' }),
          attachment({ id: '4', name: 'Long.pdf', status: 'error', error_reason: 'too_long' }),
        ),
      ),
    })
    const list = await screen.findByRole('list', { name: 'Fichiers joints' })
    expect(within(list).getAllByRole('listitem').map((row) => row.querySelector('p + p')?.textContent)).toEqual([
      '2 Ko · Confidentiel · En attente',
      '2 Ko · Standard · En cours',
      '2 Ko · Standard · Prêt',
      '2 Ko · Standard · Erreur : Document trop long',
    ])
    expect(within(list).getByText(HOSTILE_NAME)).toBeInTheDocument()
    expect(list.querySelector('img, script, a')).toBeNull()
    expect(screen.queryByText(/^Vos fichiers joints :/)).toBeNull()
  })

  it('le volume se dit quand la place va manquer (spec 047)', async () => {
    const volume = { used_bytes: 900 * 1024 ** 2, limit_bytes: 1024 ** 3 }
    show({ [LIST]: json({ ...listed(attachment()), volume }) })
    expect(await screen.findByText(/^Vos fichiers joints : 900 Mo utilisés sur 1 Go\.$/)).toBeVisible()
  })

  it('image prête : sa vignette s’agrandit au clavier ; PDF : aucune (spec 028, FR-15)', async () => {
    const urls = stubObjectUrls()
    const preview = { thumbnail: previewRef(1, 320, 240), page: previewRef(2, 1600, 1200) }
    const spy = show({
      [LIST]: json(
        listed(
          attachment({ id: '1', name: HOSTILE_NAME, media_type: 'png', preview }),
          attachment({ id: '2', name: 'Offre.pdf', preview: null }),
        ),
      ),
      [previewRoute(1)]: jpeg,
      [previewRoute(2)]: jpeg,
    })
    const label = `Image « ${HOSTILE_NAME} »`
    const thumbnail = await screen.findByRole('img', { name: label })
    const enlarge = screen.getByRole('button', { name: /^Agrandir/ })
    expect(enlarge).toHaveAccessibleName(`Agrandir : ${label}`)
    expect(enlarge).toContainElement(thumbnail)
    expect(callsTo(spy, previewRoute(2))).toHaveLength(0)
    enlarge.focus()
    await userEvent.keyboard('{Enter}')
    const dialog = screen.getByRole('dialog', { name: label })
    expect(await within(dialog).findByRole('img', { name: label })).toBeInTheDocument()
    expect(callsTo(spy, previewRoute(2))).toHaveLength(1)
    expect(document.querySelector('img:not([src^="blob:"]), script, a')).toBeNull()
    await userEvent.keyboard('{Escape}')
    expect(enlarge).toHaveFocus()
    urls.restore()
  })

  it('supprimer : la confirmation, « Annuler » d’abord, Échap, l’annonce (FR-20)', async () => {
    const spy = show({
      [LIST]: [json(listed(attachment())), json(listed())],
      [DELETE]: noContent(),
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Supprimer Offre.pdf' }))
    const dialog = screen.getByRole('alertdialog')
    expect(dialog).toHaveAccessibleDescription(
      'Supprimer définitivement ce fichier ? Il ne pourra pas être récupéré.',
    )
    expect(button('Annuler')).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('alertdialog')).toBeNull()
    await waitFor(() => expect(button('Supprimer Offre.pdf')).toHaveFocus())
    expect(callsTo(spy, DELETE)).toHaveLength(0)

    await userEvent.keyboard('{Enter}')
    await userEvent.click(button('Supprimer définitivement'))
    await waitFor(() => expect(announced()).toBe('Offre.pdf : fichier supprimé'))
    expect(callsTo(spy, DELETE)).toHaveLength(1)
    expect(screen.queryByText('Offre.pdf')).toBeNull()
    // Its button is gone: the reading goes on from the panel.
    expect(screen.getByRole('group', { name: 'Fichiers de la conversation' })).toHaveFocus()
  })

  it('deux fichiers, chacun son niveau, au clavier seul ; rien ne part sans choix (FR-9 ; spec 047, AC-8)', async () => {
    const spy = show({
      [ADD]: [json(added(), 201), json(added({ id: 'file-2', name: 'Deux.txt' }), 201)],
    })
    await choose(pdf(), new File(['deux'], 'Deux.txt', { type: 'text/plain' }))
    expect(callsTo(spy, ADD)).toHaveLength(0)

    screen.getByRole('button', { name: 'Retirer Offre.pdf' }).focus()
    await userEvent.tab()
    await userEvent.keyboard(' ') // Standard
    await waitFor(() => expect(announced()).toBe('Offre.pdf : fichier joint'))
    screen.getByRole('button', { name: 'Retirer Deux.txt' }).focus()
    await userEvent.tab()
    await userEvent.tab()
    await userEvent.keyboard('{Enter}') // Confidentiel
    await waitFor(() => expect(callsTo(spy, ADD)).toHaveLength(2))
    expect(callsTo(spy, ADD).map((c) => c.headers.get('X-Attachment-Level'))).toEqual([
      'standard',
      'confidential',
    ])
    expect(callsTo(spy, ADD).map((c) => c.headers.get('X-Attachment-Reading'))).toEqual([
      'immediate',
      'immediate',
    ])
    await waitFor(() => expect(announced()).toBe('Deux.txt : fichier joint'))
    expect(screen.queryByRole('list', { name: 'Fichiers à joindre' })).toBeNull()
  })

  it('un seul choix pour plusieurs fichiers ; celui d’un seul reste possible', async () => {
    const spy = show({ [ADD]: () => new Promise(() => {}) })
    await choose(pdf('A.pdf'), pdf('B.pdf'), pdf('C.pdf'))
    await level('A.pdf', 'Confidentiel')
    await level('les 2 fichiers', 'Standard')
    await waitFor(() => expect(screen.queryByText('Choisissez pour continuer :')).toBeNull())
    expect(screen.queryByText(/^Pour les/)).toBeNull()
    const chosen = (name: string) =>
      within(screen.getByRole('group', { name: `Joindre ${name} comme` }))
        .getAllByRole('button', { pressed: true })
        .map((one) => one.textContent)
    expect(['A.pdf', 'B.pdf', 'C.pdf'].map(chosen)).toEqual([['Confidentiel'], ['Standard'], ['Standard']])
    expect(callsTo(spy, ADD)).toHaveLength(1)
  })

  it('un refus : son message, annoncé ; un doublon nomme le fichier de la discussion, jamais une base', async () => {
    show({
      [ADD]: () =>
        jsonResponse(
          {
            code: 'duplicate_content',
            message: 'Raw server message.',
            existing_document: { id: 'file-1', name: 'Déjà là.pdf' },
          },
          409,
        ),
    })
    await choose(pdf())
    await level('Offre.pdf', 'Standard')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/^Offre\.pdf : .*« Déjà là\.pdf »/)
    expect(alert).not.toHaveTextContent(/base|Raw/)
    await userEvent.click(button('Retirer Offre.pdf'))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('volume personnel plein : ce qui est utilisé et la limite', async () => {
    show({
      [ADD]: () =>
        jsonResponse(
          { code: 'attachment_quota_full', message: 'x', used_bytes: 1024 ** 3 - 1024 ** 2, limit_bytes: 1024 ** 3 },
          409,
        ),
    })
    await choose(pdf())
    await level('Offre.pdf', 'Standard')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      `${messageFor('attachment_quota_full')} 1 023 Mo utilisés sur 1 Go.`.replace(' ', ' '),
    )
  })

  it('modèle non permis pour le confidentiel : « Nouvelle conversation » garde le fichier (FR-19)', async () => {
    show({ [ADD]: apiError(409, 'conversation_model_not_confidential') })
    await choose(pdf())
    await level('Offre.pdf', 'Confidentiel')
    await userEvent.click(await screen.findByRole('button', { name: 'Nouvelle conversation' }))
    expect(onNew).toHaveBeenCalledOnce()
  })

  it('Invité, ou conversation close : la liste et « Supprimer » (FR-26)', async () => {
    show({ [LIST]: json(listed(attachment())) }, false)
    expect(await screen.findByRole('button', { name: 'Supprimer Offre.pdf' })).toBeInTheDocument()
  })

  it('une photo ne part pas sans un geste de plus : la lecture longue (spec 047, AC-5)', async () => {
    const spy = show({ [ADD]: json(added({ name: 'Cahier.jpg' }), 201), [OFFER]: json(OFFERED) })
    await choose(new File(['x'], 'Cahier.jpg', { type: 'image/jpeg' }))
    await level('Cahier.jpg', 'Standard')
    expect(await screen.findByText(/au plus/)).toHaveTextContent(/^Claude Opus 5.5 · 0,28\s\$ au plus$/)
    expect([...callsTo(spy, ADD), ...callsTo(spy, READ)]).toHaveLength(0)
    await userEvent.click(button('Lancer la lecture longue'))
    await waitFor(() => expect(callsTo(spy, ADD)).toHaveLength(1))
    expect(callsTo(spy, ADD)[0].headers.get('X-Attachment-Reading')).toBe('indexed')
  })

  it('la liste se replie quand une réponse commence, puis se rouvre (spec 048)', async () => {
    mockFetch({ [LIST]: json(listed(attachment())) })
    const { rerender } = render(<Panel canAdd />)
    expect(await screen.findByRole('list', { name: 'Fichiers joints' })).toBeInTheDocument()
    rerender(<Panel canAdd isAnswering />)
    expect(screen.queryByRole('list', { name: 'Fichiers joints' })).not.toBeInTheDocument()
    await userEvent.click(button('Fichiers joints (1)'))
    rerender(<Panel canAdd />)
    expect(screen.getByRole('list', { name: 'Fichiers joints' })).toBeInTheDocument()
  })

  it('le réseau revient : le même fichier repart ; un refus du fichier ne se retente pas (spec 050)', async () => {
    const refused = { code: 'attachment_not_read', message: 'x', reason: 'encrypted' }
    const spy = show({
      [ADD]: [
        () => Promise.reject(new TypeError('Failed to fetch')),
        () => jsonResponse(refused, 422),
      ],
    })
    await choose(pdf())
    await level('Offre.pdf', 'Standard')
    expect(await screen.findByRole('alert')).toHaveTextContent('Le serveur est injoignable')
    await userEvent.click(screen.getByRole('button', { name: 'Réessayer' }))
    await waitFor(() => expect(callsTo(spy, ADD)).toHaveLength(2))
    expect(callsTo(spy, ADD)[1].headers.get('X-Attachment-Level')).toBe('standard')
    await waitFor(() => expect(screen.getByRole('alert')).not.toHaveTextContent('injoignable'))
    expect(screen.queryByRole('button', { name: 'Réessayer' })).not.toBeInTheDocument()
  })

  it('un document scanné : la raison, puis la lecture longue', async () => {
    const refused = { code: 'attachment_not_read', message: 'x', reason: 'no_text' }
    const spy = show({ [ADD]: [() => jsonResponse(refused, 422), json(added(), 201)] })
    await choose(pdf())
    await level('Offre.pdf', 'Standard')
    await userEvent.click(await screen.findByRole('button', { name: 'Lancer la lecture longue' }))
    await waitFor(() => expect(callsTo(spy, ADD)).toHaveLength(2))
    expect(callsTo(spy, ADD)[1].headers.get('X-Attachment-Reading')).toBe('indexed')
  })
})

describe('« Garder » (spec 047, FR-10, FR-11, AC-7)', () => {
  const KEEP = 'POST /api/knowledge-bases/kb-ventes/documents/from-attachment'
  const base = (id: string, name: string, my_role: string, level = 'standard') => ({
    id, name, my_role, level, document_count: 0,
  })
  const BASES = [
    base('kb-ventes', 'Ventes', 'owner'),
    base('kb-lue', 'Lue', 'reader'),
    base('kb-paie', 'Paie', 'editor', 'confidential'),
  ]
  const temporary = (changes = {}) =>
    attachment({ reading: 'immediate', expires_at: '2027-01-07T10:00:00Z', ...changes })
  const routes = (file = temporary()) => ({
    [LIST]: json(listed(file)),
    'GET /api/knowledge-bases': json(BASES),
    'GET /api/knowledge-bases/kb-ventes/members': json([
      { user_id: 'u1', name: 'Awa', email: 'a@x', role: 'owner', added_as_admin_at: null },
      { user_id: 'u2', name: 'Koffi', email: 'k@x', role: 'reader', added_as_admin_at: null },
    ]),
  })
  const offered = () =>
    within(screen.getByRole('combobox', { name: 'Base' }))
      .getAllByRole('option')
      .slice(1)
      .map((o) => o.textContent)

  it('la date d’effacement, les bases où déposer, leurs lecteurs, puis la confirmation', async () => {
    const spy = show({ ...routes(), [KEEP]: json({}, 201) })
    expect(await screen.findByText(/Effacé le 7 janv(ier|\.) 2027/)).toBeInTheDocument()
    await userEvent.click(button('Garder Offre.pdf'))
    await waitFor(() => expect(offered()).toEqual(['Ventes', 'Paie']))
    const confirm = button('Garder')
    expect(confirm).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(confirm)
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Base' }), 'Ventes')
    expect(await screen.findByText('Lisible par Awa, Koffi, jusqu’à sa suppression.')).toBeVisible()
    expect(callsTo(spy, KEEP)).toHaveLength(0)
    await userEvent.click(confirm)
    await waitFor(() => expect(announced()).toBe('Offre.pdf : gardé dans Ventes'))
    expect(callsTo(spy, KEEP)[0].body).toEqual({
      conversation_id: THREAD,
      attachment_id: 'file-offre',
    })
  })

  it('un fichier confidentiel : les bases confidentielles seulement ; Échap ferme', async () => {
    show(routes(temporary({ level: 'confidential' })))
    await userEvent.click(await screen.findByRole('button', { name: 'Garder Offre.pdf' }))
    await waitFor(() => expect(offered()).toEqual(['Paie']))
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    await waitFor(() => expect(button('Garder Offre.pdf')).toHaveFocus())
  })

  it('un refus du serveur est dit ; un fichier indexé n’a pas « Garder »', async () => {
    show({
      ...routes(),
      [LIST]: json(listed(temporary(), attachment({ id: '2', name: 'Long.pdf' }))),
      [KEEP]: apiError(409, 'duplicate_name'),
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Garder Offre.pdf' }))
    expect(screen.queryByRole('button', { name: 'Garder Long.pdf' })).toBeNull()
    await waitFor(() => expect(offered()).toHaveLength(2))
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Base' }), 'Ventes')
    await screen.findByText(/^Lisible par/)
    await userEvent.click(button('Garder'))
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('duplicate_name'))
  })
})
