import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type PauseReason, setCsrfToken } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { PAUSE_SENTENCES, rhythmSentence } from '../../lib/regularTasks'
import { type Handler, apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { HOSTILE_NAME } from '../../test/fixtures'
import { LIST, MONDAY, REGULAR } from '../../test/regular'
import { RegularTaskList } from './RegularTaskList'

const ONE = `/api/regular-tasks/${REGULAR.id}`
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone

function open(routes: Record<string, Handler | Handler[]>) {
  const spy = mockFetch(routes)
  render(<RegularTaskList orgId="org-acme" />)
  return spy
}
const button = (name: string) =>
  screen.findByRole('button', { name: `${name} : ${REGULAR.request}` })

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('les tâches régulières (spec 063, AC-9)', () => {
  it('une par une : la demande, son rythme, son coût, la prochaine fois', async () => {
    open({ [LIST]: json([{ ...REGULAR, request: HOSTILE_NAME }]) })
    const [item] = within(await screen.findByRole('list')).getAllByRole('listitem')
    expect(item).toHaveTextContent(HOSTILE_NAME)
    expect(item.querySelector('img, script, b')).toBeNull()
    expect(item).toHaveTextContent(/Chaque lundi à 8 h, 1,25 \$ au plus chaque fois/)
    expect(item).toHaveTextContent(/Prochaine fois : lundi 4 janvier/)
  })

  it('« Arrêter » : un seul clic, et le focus reste ici', async () => {
    const spy = open({ [LIST]: [json([REGULAR]), json([])], [`DELETE ${ONE}`]: noContent() })
    await userEvent.click(await button('Arrêter'))
    expect(await screen.findByText('Aucune tâche régulière.')).toBeInTheDocument()
    expect(callsTo(spy, `DELETE ${ONE}`)).toHaveLength(1)
    await waitFor(() => expect(document.body).not.toHaveFocus())
  })

  it('en pause puis reprise', async () => {
    const paused = { ...REGULAR, status: 'paused', reason: 'person', next_at: null }
    const spy = open({
      [LIST]: [json([REGULAR]), json([paused]), json([REGULAR])],
      [`PATCH ${ONE}`]: noContent(),
    })
    await userEvent.click(await button('Mettre en pause'))
    await userEvent.click(await button('Reprendre'))
    await button('Mettre en pause')
    expect(callsTo(spy, `PATCH ${ONE}`).map((call) => call.body)).toEqual([
      { status: 'paused' },
      { status: 'active' },
    ])
  })

  it("l'horaire se change, dans le fuseau d'ici", async () => {
    const spy = open({ [LIST]: json([REGULAR]), [`PATCH ${ONE}`]: noContent() })
    await userEvent.click(await button("Changer l'horaire"))
    await userEvent.selectOptions(screen.getByLabelText('Rythme'), 'Chaque mois')
    await userEvent.selectOptions(screen.getByLabelText('Jour'), '15')
    const hour = screen.getByLabelText('Heure')
    await userEvent.clear(hour)
    await userEvent.type(hour, '18:30')
    await userEvent.click(screen.getByRole('button', { name: 'Enregistrer' }))
    await button("Changer l'horaire")
    expect(callsTo(spy, `PATCH ${ONE}`)[0].body).toEqual({
      schedule: {
        cadence: 'monthly',
        weekday: null,
        month_day: 15,
        at_minute: 1110,
        timezone: zone,
      },
    })
  })

  it('un refus est dit, et la liste relue', async () => {
    open({ [LIST]: json([REGULAR]), [`DELETE ${ONE}`]: apiError(404, 'regular_task_not_found') })
    await userEvent.click(await button('Arrêter'))
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('regular_task_not_found'))
    await button('Arrêter')
  })

  it.each(Object.entries(PAUSE_SENTENCES) as [PauseReason, string][])(
    'pourquoi elle est en pause : %s',
    async (reason, sentence) => {
      open({ [LIST]: json([{ ...REGULAR, status: 'paused', reason, next_at: null }]) })
      expect(await screen.findByText(sentence)).toBeInTheDocument()
    },
  )
})

it('les rythmes en mots', () => {
  const said = (changes: object) => rhythmSentence({ ...MONDAY, ...changes }).replace(/\s/g, ' ')
  expect(said({})).toBe('Chaque lundi à 8 h')
  expect(said({ cadence: 'daily', weekday: null, at_minute: 545 })).toBe('Chaque jour à 9 h 05')
  expect(said({ cadence: 'weekdays', weekday: null })).toBe('Du lundi au vendredi à 8 h')
  expect(said({ cadence: 'monthly', weekday: null, month_day: 1 })).toBe(
    'Le 1er de chaque mois à 8 h',
  )
})
