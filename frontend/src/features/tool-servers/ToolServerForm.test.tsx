import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { KEYED } from '../../test/toolServers'
import { ToolServerForm } from './ToolServerForm'

const open = (start: typeof KEYED) => {
  const onSave = vi.fn(() => Promise.resolve(true))
  render(<ToolServerForm start={start} busy={false} onSave={onSave} onCancel={vi.fn()} />)
  return { onSave, save: screen.getByRole('button', { name: 'Enregistrer' }) }
}

it('rempli, il attend le niveau et la clé, et dit qu’elle est partagée (spec 055, AC-3)', async () => {
  const { onSave, save } = open(KEYED)
  expect(screen.getByLabelText('Nom')).toHaveValue('Notion')
  expect(screen.getByLabelText('Adresse HTTPS')).toHaveValue(KEYED.url)
  expect(screen.getByLabelText('Adresse HTTPS')).toHaveAttribute('readonly')
  expect(screen.getByLabelText('Niveau')).toHaveValue('')
  expect(screen.getByRole('link', { name: 'Créer la clé' })).toHaveAttribute('href', KEYED.guide)
  expect(screen.getByText(/agissent avec les droits de cette clé/)).toBeVisible()

  await userEvent.selectOptions(screen.getByLabelText('Niveau'), 'standard')
  expect(save).toBeDisabled()
  await userEvent.type(screen.getByLabelText('Clé'), 'secret-key')
  await userEvent.click(save)
  expect(onSave).toHaveBeenCalledExactlyOnceWith({
    name: 'Notion',
    url: KEYED.url,
    level: 'standard',
    secret: 'secret-key',
  })
})

it('une adresse propre à l’organisation reste à donner, avec sa forme (AC-5)', () => {
  const example = 'https://exemple.odoo.com/mcp'
  open({ ...KEYED, name: 'Odoo', url: null, host: null, state: null, example })
  const address = screen.getByLabelText('Adresse HTTPS')
  expect(address).toHaveValue('')
  expect(address).toHaveAttribute('placeholder', example)
  expect(address).not.toHaveAttribute('readonly')
})
