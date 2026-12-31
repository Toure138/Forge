import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { PLUGGABLE } from '../../test/toolServers'
import { ToolServerForm } from './ToolServerForm'

const REDIRECT = 'https://forge.example.com/api/tool-servers/callback'
const open = (start: typeof PLUGGABLE, appNeeded = false) => {
  const onSave = vi.fn(() => Promise.resolve(true))
  render(<ToolServerForm start={start} busy={false} redirectUri={REDIRECT} appNeeded={appNeeded} onSave={onSave} onCancel={vi.fn()} />)
  return { onSave, save: screen.getByRole('button', { name: 'Enregistrer' }) }
}

it('rempli, il attend le niveau et la clé, et dit qu’elle est partagée (spec 055, AC-3)', async () => {
  const { onSave, save } = open(PLUGGABLE)
  await userEvent.click(screen.getByRole('radio', { name: 'Une clé partagée' }))
  expect(screen.getByLabelText('Nom')).toHaveValue('Notion')
  expect(screen.getByLabelText('Adresse HTTPS')).toHaveValue(PLUGGABLE.url)
  expect(screen.getByLabelText('Adresse HTTPS')).toHaveAttribute('readonly')
  expect(screen.getByLabelText('Niveau')).toHaveValue('')
  expect(screen.getByRole('link', { name: 'Créer la clé' })).toHaveAttribute('href', PLUGGABLE.key_guide)
  expect(screen.getByText(/agissent avec les droits de cette clé/)).toBeVisible()

  await userEvent.selectOptions(screen.getByLabelText('Niveau'), 'standard')
  expect(save).toBeDisabled()
  await userEvent.type(screen.getByLabelText('Clé'), 'secret-key')
  await userEvent.click(save)
  expect(onSave).toHaveBeenCalledExactlyOnceWith({
    name: 'Notion',
    url: PLUGGABLE.url,
    level: 'standard',
    secret: 'secret-key',
  })
})

it('une adresse propre à l’organisation reste à donner, avec sa forme (AC-5)', () => {
  const example = 'https://exemple.odoo.com/mcp'
  open({ ...PLUGGABLE, name: 'Odoo', url: null, host: null, state: null, example })
  const address = screen.getByLabelText('Adresse HTTPS')
  expect(address).toHaveValue('')
  expect(address).toHaveAttribute('placeholder', example)
  expect(address).not.toHaveAttribute('readonly')
})

it('chacun avec son compte est proposé d’abord, sans aucun secret (spec 056, AC-1)', async () => {
  const { onSave, save } = open(PLUGGABLE)
  expect(screen.getByRole('radio', { name: 'Chacun avec son compte' })).toBeChecked()
  expect(screen.queryByLabelText('Clé')).not.toBeInTheDocument()
  expect(screen.queryByLabelText("Identifiant de l'application")).not.toBeInTheDocument()
  await userEvent.selectOptions(screen.getByLabelText('Niveau'), 'standard')
  await userEvent.click(save)
  expect(onSave).toHaveBeenCalledExactlyOnceWith({
    name: 'Notion',
    url: PLUGGABLE.url,
    level: 'standard',
    sign_in: 'person',
  })
})

it('une clé écrite puis abandonnée pour un compte n’est pas envoyée (AC-1)', async () => {
  const { onSave, save } = open(PLUGGABLE)
  await userEvent.click(screen.getByRole('radio', { name: 'Une clé partagée' }))
  await userEvent.type(screen.getByLabelText('Clé'), 'secret-key')
  await userEvent.click(screen.getByRole('radio', { name: 'Chacun avec son compte' }))
  await userEvent.selectOptions(screen.getByLabelText('Niveau'), 'standard')
  await userEvent.click(save)
  expect(onSave).toHaveBeenCalledExactlyOnceWith(expect.not.objectContaining({ secret: 'secret-key' }))
})

it.each([
  ['l’éditeur la demande toujours', { app_guide: 'https://slack.example.com/apps' }, false],
  ['l’éditeur vient de la demander', {}, true],
])('une application à déclarer : %s (AC-1)', async (_case, change, appNeeded) => {
  const { onSave, save } = open({ ...PLUGGABLE, sign_ins: ['person'], ...change }, appNeeded)
  expect(screen.queryByRole('radio')).not.toBeInTheDocument()
  expect(screen.getByText(REDIRECT)).toBeVisible()
  await userEvent.selectOptions(screen.getByLabelText('Niveau'), 'standard')
  expect(save).toBeDisabled()
  await userEvent.type(screen.getByLabelText("Identifiant de l'application"), 'forge-app')
  expect(screen.getByLabelText("Secret de l'application")).toHaveAttribute('type', 'password')
  await userEvent.type(screen.getByLabelText("Secret de l'application"), 'app-secret')
  await userEvent.click(save)
  expect(onSave).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ sign_in: 'person', client_id: 'forge-app', client_secret: 'app-secret' }),
  )
})
