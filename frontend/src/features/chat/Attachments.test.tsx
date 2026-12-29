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
import { Attachments } from './Attachments'
import { useAttachments } from './useAttachments'

const DELETE = `DELETE /api/conversations/${THREAD}/attachments/file-offre`
const onNew = vi.fn()
const nothing = () => {}

function Panel({ canAdd }: { canAdd: boolean }) {
  const files = useAttachments('org-acme', THREAD, nothing, true)
  return <Attachments files={files} canAdd={canAdd} hasStarted onNew={onNew} />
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
  const group = screen.getByRole('group', { name: `Niveau de ${file}` })
  await userEvent.click(within(group).getByRole('radio', { name }))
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
    expect(screen.getByText('Vos fichiers joints : 3 Mo utilisés sur 1 Go.')).toBeInTheDocument()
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

  it('deux fichiers, chacun son niveau, au clavier seul ; impossible sans choix (FR-9)', async () => {
    const spy = show({
      [ADD]: [json(added(), 201), json(added({ id: 'file-2', name: 'Deux.txt' }), 201)],
    })
    await choose(pdf(), new File(['deux'], 'Deux.txt', { type: 'text/plain' }))
    const send = button('Joindre ces 2 fichiers')
    expect(send).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(send)
    expect(callsTo(spy, ADD)).toHaveLength(0)

    screen.getByRole('button', { name: 'Retirer Offre.pdf' }).focus()
    await userEvent.tab()
    await userEvent.keyboard(' ') // Standard
    await userEvent.tab() // Retirer Deux.txt
    await userEvent.tab()
    await userEvent.keyboard('{ArrowRight}') // Confidentiel
    await userEvent.tab()
    expect(send).toHaveFocus()
    await userEvent.keyboard('{Enter}')

    await waitFor(() => expect(callsTo(spy, ADD)).toHaveLength(2))
    expect(callsTo(spy, ADD).map((c) => c.headers.get('X-Attachment-Level'))).toEqual([
      'standard',
      'confidential',
    ])
    await waitFor(() => expect(announced()).toBe('Deux.txt : fichier joint'))
    expect(screen.queryByRole('list', { name: 'Fichiers à joindre' })).toBeNull()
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
    await userEvent.click(button('Joindre ce fichier'))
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
    await userEvent.click(button('Joindre ce fichier'))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      `${messageFor('attachment_quota_full')} 1 023 Mo utilisés sur 1 Go.`.replace(' ', ' '),
    )
  })

  it('modèle non permis pour le confidentiel : « Nouvelle conversation » garde le fichier (FR-19)', async () => {
    show({ [ADD]: apiError(409, 'conversation_model_not_confidential') })
    await choose(pdf())
    await level('Offre.pdf', 'Confidentiel')
    await userEvent.click(button('Joindre ce fichier'))
    await userEvent.click(await screen.findByRole('button', { name: 'Nouvelle conversation' }))
    expect(onNew).toHaveBeenCalledOnce()
  })

  it('Invité, ou conversation close : la liste et « Supprimer », rien à joindre (FR-26)', async () => {
    show({ [LIST]: json(listed(attachment())) }, false)
    expect(await screen.findByRole('button', { name: 'Supprimer Offre.pdf' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Joindre un fichier')).toBeNull()
  })
})
