import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import { json, mockFetch, callsTo } from '../../test/fetch'
import { RUN_RESULT } from '../../test/workflowRun'
import { PersonalSources } from './PersonalSources'
import { personalSourcesOf, usePersonalSources } from './usePersonalSources'

const source = { n: 1, email_id: 'mail-1', subject: 'Objet', sender: 'a@example.test', date: '2026-12-24T10:00:00Z' }
const event = {
  n: 1, event_id: 'event-1', title: 'Point Acme', private: false,
  start_date: '2027-01-04', start_time: '10:00', end_date: '2027-01-04', end_time: '11:00',
}
function Host({ source: kind = 'mail' }: { source?: 'mail' | 'calendar' }) {
  const viewer = usePersonalSources(kind, 'org-acme', 'run-1')
  const final = { ...RUN_RESULT, source: kind, email_sources: [source], event_sources: [event] }
  return <PersonalSources source={kind} items={personalSourcesOf(final)} viewer={viewer} />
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

it("relit un événement, à l'heure de l'agenda (spec 029, FR-11)", async () => {
  const route = 'GET /api/workflow-runs/run-1/event-sources/1'
  mockFetch({ [route]: [
    json({ status: 'available', source: { ...event, text: 'Ordre du jour' } }),
    json({ status: 'unavailable', source: null }),
  ] })
  render(<Host source="calendar" />)
  const button = screen.getByRole('button', {
    name: '[1] Point Acme — lundi 4 janvier 2027, de 10:00 à 11:00',
  })
  await userEvent.click(button)
  expect(await screen.findByText('Ordre du jour')).toBeInTheDocument()
  await userEvent.click(button)
  expect(await screen.findByText("Cet événement n'est plus disponible.")).toBeInTheDocument()
})
