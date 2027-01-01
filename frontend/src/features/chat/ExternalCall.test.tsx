import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import { ExternalArguments, ExternalCall } from './ExternalCall'

it('announces outcome and displays arguments as literal text', async () => {
  const {container} = render(<ExternalCall call={{ call_id: '123', tool: 'search', kind: 'read',
    status: 'ended', outcome: 'succeeded', arguments: [{name: 'query', value: '<a href="https://evil.example">x</a>'}] }}
    server={{ name: 'Tickets', host: 'tools.example.com' }} />)
  expect(screen.getByRole('status')).toHaveTextContent('Terminé')
  // One line, until it is opened (spec 058, AC-5).
  expect(screen.getByText('search')).not.toBeVisible()
  await userEvent.click(screen.getByText('Tickets'))
  expect(screen.getByText('tools.example.com')).toBeVisible()
  expect(screen.getByText('<a href="https://evil.example">x</a>')).toBeVisible()
  expect(container.querySelector('a')).toBeNull()
})

it('shows the characters that an argument hides', () => {
  render(<ExternalArguments args={[{ name: 'client', value: 'Durand\u200b\u{e0041}' }]} />)
  expect(screen.getByText('U+200B')).toBeVisible()
  expect(screen.getByText('U+E0041')).toBeVisible()
})
