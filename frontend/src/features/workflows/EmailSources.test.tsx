import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import { json, mockFetch, callsTo } from '../../test/fetch'
import { EmailSources } from './EmailSources'
import { useEmailSources } from './useEmailSources'

const source = { n: 1, email_id: 'mail-1', subject: 'Objet', sender: 'a@example.test', date: '2026-12-24T10:00:00Z' }
function Host() {
  const viewer = useEmailSources('org-acme', 'run-1')
  return <EmailSources sources={[source]} viewer={viewer} />
}

it('relit la source à chaque ouverture et annonce sa disparition', async () => {
  const route = 'GET /api/workflow-runs/run-1/email-sources/1'
  const fetch = mockFetch({ [route]: [
    json({ status: 'available', source: { ...source, text: 'Contenu fictif' } }),
    json({ status: 'unavailable', source: null }),
  ] })
  render(<Host />)
  const button = screen.getByRole('button', { name: /Objet/ })
  await userEvent.click(button)
  expect(await screen.findByText('Contenu fictif')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Fermer la source' }))
  expect(button).toHaveFocus()
  await userEvent.click(button)
  expect(await screen.findByText("Ce courriel n'est plus disponible.")).toBeInTheDocument()
  expect(callsTo(fetch, route)).toHaveLength(2)
  expect(screen.queryByRole('link')).not.toBeInTheDocument()
})
