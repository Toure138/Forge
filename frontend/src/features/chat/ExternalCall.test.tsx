import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { ExternalCall } from './ExternalCall'

it('announces outcome and displays arguments as literal text', () => {
  const {container} = render(<ExternalCall call={{ call_id: '123', tool: 'search', kind: 'read',
    status: 'ended', outcome: 'succeeded', arguments: [{name: 'query', value: '<a href="https://evil.example">x</a>'}] }}
    server={{ name: 'Tickets', host: 'tools.example.com' }} />)
  expect(screen.getByRole('status')).toHaveTextContent('Terminé')
  expect(screen.getByText('<a href="https://evil.example">x</a>')).toBeVisible()
  expect(container.querySelector('a')).toBeNull()
})
