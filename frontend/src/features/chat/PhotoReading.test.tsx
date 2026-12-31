import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCsrfToken } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { type Handler, apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { OFFER, OFFERED, READ, READ_TABLE } from '../../test/photos'
import { stubObjectUrls } from '../../test/previews'
import { PhotoReading } from './PhotoReading'

const PHOTO = new File(['photo'], 'Cahier du lundi.jpg', { type: 'image/jpeg' })
const onTable = vi.fn<(table: File) => void>()
const onReadLong = vi.fn()

function show(routes: Record<string, Handler | Handler[]> = {}) {
  const spy = mockFetch({ [OFFER]: json(OFFERED), [READ]: json(READ_TABLE), ...routes })
  render(
    <PhotoReading orgId="org-acme" file={PHOTO} level="confidential" onTable={onTable} onReadLong={onReadLong} />,
  )
  return spy
}
const button = (name: string) => screen.getByRole('button', { name })
const read = async () => userEvent.click(await screen.findByRole('button', { name: 'Lire la photo' }))
const field = (name: string) => screen.getByRole('textbox', { name })

let urls: ReturnType<typeof stubObjectUrls>
beforeEach(() => {
  setCsrfToken('csrf-carole')
  onTable.mockReset()
  urls = stubObjectUrls()
})
afterEach(() => {
  setCsrfToken(null)
  urls.restore()
  vi.restoreAllMocks()
})

describe('PhotoReading (spec 048)', () => {
  it('coût dit avant, un geste, cases à corriger ou confirmer, puis un CSV (AC-8, AC-11)', async () => {
    const spy = show()
    await screen.findByText(/au plus/)
    expect(callsTo(spy, READ)).toHaveLength(0)
    await read()
    await screen.findByRole('dialog', { name: 'Vérifier le tableau' })
    const [sent] = callsTo(spy, READ)
    expect(sent.headers.get('X-Attachment-Level')).toBe('confidential')

    expect(screen.getByRole('status')).toHaveTextContent('2 cases à vérifier')
    expect(button('Utiliser ce tableau')).toBeDisabled()
    await userEvent.clear(field('Montant, ligne 2, à vérifier'))
    await userEvent.type(field('Montant, ligne 2'), '7500')
    expect(screen.getByRole('status')).toHaveTextContent('1 case à vérifier')
    // The empty name is right: confirmed by the keyboard, which then goes to the last button.
    button('Confirmer : Client, ligne 3').focus()
    await userEvent.keyboard('{Enter}')
    await waitFor(() => expect(button('Utiliser ce tableau')).toHaveFocus())
    await userEvent.keyboard('{Enter}')

    const [[table]] = onTable.mock.calls
    expect(table.name).toBe('Cahier du lundi.csv')
    expect(await table.text()).toBe(
      '"Client";"Montant"\r\n"Awa";"12500"\r\n"Koffi ""le grand""";"7500"\r\n"";"4000"\r\n',
    )
  })

  it('une ligne retirée ou ajoutée, une correction gardée après « Fermer »', async () => {
    show()
    await read()
    await screen.findByRole('dialog')
    await userEvent.click(button('Retirer la ligne 2'))
    await userEvent.click(button('Ajouter une ligne'))
    await userEvent.type(field('Client, ligne 3'), 'Fatou')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await userEvent.click(button('Vérifier le tableau'))
    expect(field('Client, ligne 3')).toHaveValue('Fatou')
    expect(urls.revoked).toHaveLength(1)
  })

  it('aucun modèle permis : la raison, et la lecture longue reste possible', async () => {
    show({ [OFFER]: apiError(409, 'model_not_allowed') })
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('model_not_allowed'))
    expect(screen.queryByRole('button', { name: 'Lire la photo' })).not.toBeInTheDocument()
    await userEvent.click(button('Lancer la lecture longue'))
    expect(onReadLong).toHaveBeenCalledOnce()
  })

  it('aucun tableau sur la photo : dit, et rien ne se joint', async () => {
    show({ [READ]: apiError(422, 'photo_without_table') })
    await read()
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('photo_without_table'))
    expect(onTable).not.toHaveBeenCalled()
  })
})
