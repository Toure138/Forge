import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type EmailBatch,
  type HistoryExchange,
  type PreparedEmail,
  setCsrfToken,
  toMissionEvent,
} from '../../lib/api'
import { MESSAGE, SOURCE, THREAD } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, jsonResponse, mockFetch, noContent } from '../../test/fetch'
import { HOSTILE_NAME } from '../../test/fixtures'
import { FINAL, MISSION, PENDING } from '../../test/mission'
import { MissionEmails } from './MissionEmails'
import { MissionPlanCard } from './MissionPlanCard'
import { PastExchanges } from './PastExchanges'

/** The emails that a Mission prepared (spec 041, FR-8 to FR-14, FR-23). */
const PATH = `/api/missions/${MISSION}/emails`
const GET = `GET ${PATH}`
const SEND = `POST ${PATH}/send`
const NEXT = `POST ${PATH}/next`
const STOP = `POST ${PATH}/stop`

const email = (n: number, changes: Partial<PreparedEmail> = {}): PreparedEmail => ({
  n,
  state: 'ready',
  to: `eleve${n}@ecole.example`,
  origin: 'table',
  subject: `Frais ${n}`,
  text: `Bonjour ${n},\n\nVous devez ${n} €.`,
  flags: [],
  ...changes,
})
const DRAFT: EmailBatch = {
  version: 1,
  status: 'draft',
  reason: null,
  emails: [email(1), email(2), email(3)],
  aside: [{ named: `Chloé ${HOSTILE_NAME}`, reason: 'no_address' }],
  set_aside: 1,
  copy_to_me: false,
  allowed: true,
  sender: 'carole@acme.test',
  batch_limit: 30,
  left: 50,
  expires_at: '2026-12-31T12:00:00Z',
  by_rule: false,
  held: null,
  can_automate: false,
  also_by_rule: false,
}
const SENDING: EmailBatch = { ...DRAFT, version: 2, status: 'sending' }
/** What the server gives once the batch is over: the states, and nothing else. */
const over = (states: PreparedEmail['state'][], changes: Partial<EmailBatch> = {}): EmailBatch => ({
  ...SENDING,
  status: 'finished',
  emails: states.map((state, place) => ({
    n: place + 1, state, to: null, origin: null, subject: null, text: null, flags: [],
  })),
  aside: [],
  ...changes,
})
const at = (states: PreparedEmail['state'][]): EmailBatch => ({
  ...SENDING,
  emails: SENDING.emails.map((one, place) => ({ ...one, state: states[place] })),
})

async function show(batch: EmailBatch, routes: Record<string, Handler | Handler[]> = {}) {
  const spy = mockFetch({ [GET]: json(batch), ...routes })
  render(<MissionEmails orgId="org-acme" missionId={MISSION} />)
  return { spy, card: within(await screen.findByRole('region')) }
}
const send = (count = '3 messages') => screen.getByRole('button', { name: `Envoyer ${count}` })
const list = () => screen.getByRole('list', { name: 'Messages' })
const states = () => within(list()).getAllByRole('listitem').map((item) => item.textContent)

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('le lot préparé (AC-4)', () => {
  it('montre tout, en texte simple : destinataires, textes, mis de côté', async () => {
    const { card } = await show({
      ...DRAFT,
      emails: [email(1, { text: `Bonjour ${HOSTILE_NAME}` }), email(2), email(3)],
    })
    expect(card.getByRole('heading', { name: '3 messages à envoyer' })).toBeVisible()
    expect(card.getByText('Depuis carole@acme.test')).toBeVisible()
    expect(card.getByText(`Bonjour ${HOSTILE_NAME}`)).toBeVisible()
    expect(card.queryByText(/Bonjour 2/)).toBeNull()
    await userEvent.click(card.getByRole('button', { name: 'Tout afficher' }))
    for (const n of [2, 3]) expect(card.getByText(new RegExp(`Bonjour ${n},`))).toBeVisible()
    expect(card.getByRole('list', { name: 'Mis de côté : 1' })).toHaveTextContent(
      `Chloé ${HOSTILE_NAME} : sans adresse`,
    )
    expect(document.querySelector('img, script, a')).toBeNull()
  })

  it('dit chaque défaut, même message replié', async () => {
    const { card } = await show({
      ...DRAFT,
      emails: [
        email(1),
        email(2, { flags: ['outside', 'twice', 'number', 'identical', 'sent_recently'] }),
        email(3),
      ],
    })
    const told = card.getByRole('list', { name: 'À vérifier : eleve2@ecole.example' })
    expect(within(told).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Hors de votre domaine',
      'Même destinataire deux fois',
      "Un nombre n'est pas dans le résultat",
      'Même texte pour deux personnes',
      'Déjà envoyé il y a moins de 7 jours',
    ])
    expect(send()).toHaveAttribute('aria-disabled', 'false')
  })

  it.each<[string, Partial<EmailBatch>, RegExp]>([
    ['une valeur manque', { emails: [email(1, { flags: ['missing'] }), email(2), email(3)] }, /Corrigez-le ou retirez-le/],
    ['adresse non permise', { emails: [email(1, { flags: ['forbidden'] }), email(2), email(3)] }, /Corrigez-le ou retirez-le/],
    ['trop de messages', { batch_limit: 2 }, /plus de messages que permis/],
    ['limite du jour', { left: 2 }, /limite du jour/],
    ['envoi coupé', { allowed: false }, /coupé dans votre organisation/],
  ])("%s : rien ne part, et l'écran dit pourquoi", async (_, changes, why) => {
    const { spy } = await show({ ...DRAFT, ...changes })
    expect(send()).toHaveAttribute('aria-disabled', 'true')
    expect(send()).toHaveAccessibleDescription(why)
    await userEvent.click(send())
    expect(callsTo(spy, SEND)).toHaveLength(0)
  })

  it('corrige puis retire au clavier (AC-13)', async () => {
    const corrected = {
      ...DRAFT,
      version: 2,
      emails: [email(1, { to: 'parent@famille.example', origin: 'person' }), email(2), email(3)],
    }
    const removed = {
      ...corrected,
      version: 3,
      emails: [corrected.emails[0], email(2), email(3, { state: 'removed' })],
    }
    const { spy, card } = await show(DRAFT, {
      [`PUT ${PATH}/messages/1`]: [apiError(422, 'email_address_invalid'), json(corrected)],
      [`DELETE ${PATH}/messages/3`]: json(removed),
    })
    card.getByRole('button', { name: 'Corriger le message à eleve1@ecole.example' }).focus()
    await userEvent.keyboard('{Enter}')
    const to = card.getByRole('textbox', { name: 'Destinataire' })
    expect(to).toHaveFocus()
    // What is not saved would not leave.
    expect(send()).toHaveAttribute('aria-disabled', 'true')
    await userEvent.clear(to)
    await userEvent.type(to, 'parent{Enter}')
    expect(await within(card.getByRole('form')).findByRole('alert')).toHaveTextContent("Ce n'est pas l'adresse d'une personne.")
    expect(to).toHaveValue('parent')
    await userEvent.type(to, '@famille.example{Enter}')
    const again = await card.findByRole('button', { name: 'Corriger le message à parent@famille.example' })
    expect(again).toHaveFocus()
    expect(callsTo(spy, `PUT ${PATH}/messages/1`)[1].body).toEqual({
      version: 1,
      to: 'parent@famille.example',
      subject: 'Frais 1',
      text: 'Bonjour 1,\n\nVous devez 1 €.',
    })

    await userEvent.click(card.getByRole('button', { name: /eleve3@ecole.example/ }))
    await userEvent.click(card.getByRole('button', { name: 'Retirer le message à eleve3@ecole.example' }))
    expect(await card.findByRole('heading', { name: '2 messages à envoyer' })).toHaveFocus()
    expect(callsTo(spy, `DELETE ${PATH}/messages/3`)[0].query.get('version')).toBe('2')
    expect(send('2 messages')).toBeVisible()
  })

  it('un lot changé dans un autre onglet est relu avant tout', async () => {
    const { spy } = await show(DRAFT, {
      [GET]: [json(DRAFT), json({ ...DRAFT, version: 4, emails: [email(1), email(2)] })],
      [SEND]: apiError(409, 'emails_changed'),
    })
    await userEvent.click(send())
    expect(await screen.findByRole('alert')).toHaveTextContent('Ces messages ont changé')
    expect(await screen.findByRole('button', { name: 'Envoyer 2 messages' })).toBeVisible()
    expect(callsTo(spy, NEXT)).toHaveLength(0)
  })
})

describe("l'envoi (FR-13, FR-14)", () => {
  it('un clic, puis un message à la fois, et ce qui est parti reste lisible', async () => {
    const { spy } = await show(DRAFT, {
      [SEND]: json({ ...SENDING, copy_to_me: true }),
      [NEXT]: [
        json(at(['sent', 'ready', 'ready'])),
        json(at(['sent', 'refused', 'ready'])),
        json(over(['sent', 'refused', 'sent'])),
      ],
    })
    await userEvent.click(screen.getByRole('checkbox', { name: 'Copie à moi' }))
    await userEvent.click(send())
    expect(await screen.findByRole('heading', { name: 'Envoi terminé' })).toHaveFocus()
    expect(callsTo(spy, SEND).map(({ body }) => body)).toEqual([{ version: 1, copy_to_me: true }])
    expect(callsTo(spy, NEXT)).toHaveLength(3)
    expect(screen.getByRole('status')).toHaveTextContent('2 envoyés, 1 refusé')
    expect(states()).toEqual([
      expect.stringMatching(/eleve1@ecole\.example.*Envoyé/),
      expect.stringMatching(/eleve2@ecole\.example.*Refusé/),
      expect.stringMatching(/eleve3@ecole\.example.*Envoyé/),
    ])
    expect(screen.queryByRole('button', { name: /Envoyer|Corriger|Retirer|Continuer/ })).toBeNull()
  })

  it('un double clic ne confirme et ne demande rien deux fois', async () => {
    let answer: (response: Response) => void = () => {}
    const { spy } = await show(DRAFT, {
      [SEND]: () => new Promise<Response>((resolve) => { answer = resolve }),
      [NEXT]: json(over(['sent', 'sent', 'sent'])),
    })
    await userEvent.dblClick(send())
    answer(jsonResponse(SENDING))
    await screen.findByRole('heading', { name: 'Envoi terminé' })
    expect([callsTo(spy, SEND).length, callsTo(spy, NEXT).length]).toEqual([1, 1])
  })

  it('un doute arrête tout, dit lequel et où vérifier', async () => {
    const { spy } = await show(DRAFT, {
      [SEND]: json(SENDING),
      [NEXT]: json(
        over(['uncertain', 'not_sent', 'not_sent'], { status: 'stopped', reason: 'uncertain' }),
      ),
    })
    await userEvent.click(send())
    expect(await screen.findByText(/Vérifiez les messages envoyés dans Gmail/)).toBeVisible()
    expect(states()[0]).toMatch(/eleve1@ecole\.example.*Incertain/)
    expect(callsTo(spy, NEXT)).toHaveLength(1)
  })

  it('« Arrêter » pendant un envoi', async () => {
    let answer: (response: Response) => void = () => {}
    const stopped = over(['sent', 'not_sent', 'not_sent'], { status: 'stopped', reason: 'person' })
    const { spy } = await show(DRAFT, {
      [SEND]: json(SENDING),
      [NEXT]: () => new Promise<Response>((resolve) => { answer = resolve }),
      [STOP]: json(at(['sending', 'ready', 'ready'])),
    })
    await userEvent.click(send())
    expect(await screen.findByText('0 sur 3')).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Arrêter' }))
    answer(jsonResponse(stopped))
    expect(await screen.findByRole('heading', { name: 'Envoi arrêté' })).toBeVisible()
    expect(screen.getByRole('status')).toHaveTextContent('1 envoyé, 2 non envoyés')
    expect([callsTo(spy, STOP).length, callsTo(spy, NEXT).length]).toEqual([1, 1])
  })

  it('un envoi laissé en route ne repart que par « Continuer »', async () => {
    const { spy } = await show(at(['sent', 'ready', 'ready']), {
      [NEXT]: [json(at(['sent', 'sent', 'ready'])), json(over(['sent', 'sent', 'sent']))],
    })
    expect(screen.getByRole('heading', { name: 'Envoi interrompu' })).toBeVisible()
    expect(callsTo(spy, NEXT)).toHaveLength(0)
    await userEvent.click(screen.getByRole('button', { name: 'Continuer' }))
    expect(await screen.findByRole('heading', { name: 'Envoi terminé' })).toBeVisible()
    expect(callsTo(spy, NEXT)).toHaveLength(2)
  })

  it('un autre onglet envoie : celui-ci attend et relit', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { spy } = await show(at(['sent', 'sending', 'ready']), {
      [GET]: [json(at(['sent', 'sending', 'ready'])), json(over(['sent', 'sent', 'sent']))],
      [NEXT]: apiError(409, 'emails_busy'),
    })
    screen.getByRole('button', { name: 'Continuer' }).click()
    await vi.waitFor(() => expect(callsTo(spy, NEXT)).toHaveLength(1))
    await vi.advanceTimersByTimeAsync(2_000)
    expect(await screen.findByRole('heading', { name: 'Envoi terminé' })).toBeVisible()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(callsTo(spy, NEXT)).toHaveLength(1)
  })
})

it("sans autorisation : l'autorisation d'abord, dans une fenêtre à part", async () => {
  const opened = vi.spyOn(window, 'open').mockReturnValue(null)
  await show({ ...DRAFT, sender: null }, {
    'POST /api/drive/mail-sending-authorizations': noContent(),
  })
  expect(screen.queryByRole('button', { name: /^Envoyer/ })).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: "Autoriser l'envoi depuis mon Gmail" }))
  expect(await screen.findByRole('link', { name: 'Ouvrir Google' })).toHaveAttribute(
    'href',
    '/api/drive/mail-sending-authorize',
  )
  expect(opened).toHaveBeenCalledOnce()
})

it('un lot expiré ne garde que ses états', async () => {
  await show(over(['not_sent', 'removed'], { status: 'expired' }))
  expect(screen.getByRole('heading', { name: 'Messages non envoyés' })).toBeVisible()
  expect(screen.getByText('Ces messages ont expiré.')).toBeVisible()
  expect(states()).toEqual(['Message 1Non envoyé'])
  expect(screen.queryByRole('button')).toBeNull()
})

it('le plan annonce le souhait ; le résultat dit pourquoi il n’y a aucun courriel', () => {
  render(
    <MissionPlanCard mission={{ ...PENDING, emails: true }} busy={null} refusal={null}
      onApprove={vi.fn()} onRefuse={vi.fn()} />,
  )
  expect(screen.getByText('Courriels : à confirmer avec le résultat')).toBeVisible()
  const final = toMissionEvent('final', JSON.stringify({ ...FINAL, no_emails: 'confidential' }))
  expect(final).toMatchObject({ no_emails: 'confidential' })
})

it.each([
  ['le lot', json(DRAFT), 1],
  ["rien quand il n'existe plus", apiError(404, 'conversation_not_found'), 0],
] as const)("l'historique montre %s", async (_, handler, shown) => {
  const spy = mockFetch({ [GET]: handler })
  const exchange: HistoryExchange = {
    position: 1, question: 'Écris aux élèves', page_site: null,
    answer: {
      status: 'shown', message_id: MESSAGE, text: 'Trois élèves [1].', outcome: 'answered',
      citations: [SOURCE], blocks: [], calculations: [], page_sources: [], web: null, outside: null,
    },
    mission: { ...PENDING, status: 'completed', offer: null, ending: 'complete', emails: true },
  } as unknown as HistoryExchange
  render(
    <PastExchanges orgId="org-acme" conversationId={THREAD} exchanges={[exchange]} hasOlder={false}
      olderLoading={false} olderError={false} onOlder={() => Promise.resolve()} canDownload={false} />,
  )
  await vi.waitFor(() => expect(callsTo(spy, GET)).toHaveLength(1))
  if (shown === 1) await screen.findByRole('heading', { name: '3 messages à envoyer' })
  expect(screen.queryAllByRole('list', { name: 'Messages' })).toHaveLength(shown)
})

/** Those that leave without a click, and what makes them (spec 045). */
describe('les envois selon une règle', () => {
  const NOTHING = apiError(404, 'not_found')
  const which =
    (byRule: Handler, ordinary: Handler): Handler =>
    (call) =>
      (call.query.get('by_rule') === 'true' ? byRule : ordinary)(call)

  it('partent seuls dès que la page les lit, un par un, et peuvent être arrêtés (AC-5)', async () => {
    const ruled = { ...at(['ready', 'ready', 'ready']), by_rule: true }
    const spy = mockFetch({
      [GET]: which(json(ruled), NOTHING),
      [NEXT]: [
        json({ ...at(['sent', 'ready', 'ready']), by_rule: true }),
        json(over(['sent', 'sent', 'sent'], { by_rule: true })),
      ],
    })
    render(<MissionEmails orgId="org-acme" missionId={MISSION} />)
    expect(await screen.findByRole('heading', { name: 'Envoi automatique terminé' })).toBeVisible()
    const sent = callsTo(spy, NEXT)
    expect(sent).toHaveLength(2)
    expect(sent.every(({ query }) => query.get('by_rule') === 'true')).toBe(true)
    expect(screen.queryByRole('button', { name: /^Envoyer/ })).toBeNull()
  })

  it("d'un clic, rien de plus ne part (FR-10)", async () => {
    let answer: ((response: Response) => void) | undefined
    const spy = mockFetch({
      [GET]: which(json({ ...SENDING, by_rule: true }), NOTHING),
      [NEXT]: () => new Promise<Response>((resolve) => { answer = resolve }),
      [STOP]: json(over(['not_sent', 'not_sent', 'not_sent'], {
        by_rule: true, status: 'stopped', reason: 'person',
      })),
    })
    render(<MissionEmails orgId="org-acme" missionId={MISSION} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Arrêter' }))
    expect(await screen.findByRole('heading', { name: 'Envoi automatique arrêté' })).toBeVisible()
    expect(callsTo(spy, STOP)[0].query.get('by_rule')).toBe('true')
    answer?.(jsonResponse({ code: 'emails_over', message: '' }, 409))
  })

  it("suspendus en route, ce qui n'est pas parti attend un clic (FR-7)", async () => {
    let isSuspended = false
    const spy = mockFetch({
      [GET]: which(json({ ...SENDING, by_rule: true }), (call) =>
        isSuspended
          ? json({ ...DRAFT, held: 'refused', also_by_rule: true })(call)
          : NOTHING(call)),
      [NEXT]: () => {
        isSuspended = true
        return jsonResponse(over(['refused', 'not_sent', 'not_sent'], {
          by_rule: true, status: 'stopped', reason: 'rule_suspended',
        }))
      },
    })
    render(<MissionEmails orgId="org-acme" missionId={MISSION} />)
    expect(await screen.findByRole('heading', { name: 'Envoi automatique arrêté' })).toBeVisible()
    expect(await screen.findByRole('heading', { name: '3 messages à envoyer' })).toBeVisible()
    expect(screen.getByText('Envoi automatique suspendu : trop de refus.')).toBeVisible()
    expect(callsTo(spy, NEXT)).toHaveLength(1)
  })

  it("« Automatiser » n'est proposé que si le serveur le permet (FR-1)", async () => {
    const { card } = await show({ ...DRAFT, can_automate: true }, {
      'GET /api/email-rules/draft': apiError(409, 'rule_too_early'),
    })
    await userEvent.click(card.getByRole('button', { name: 'Automatiser ces envois…' }))
    expect(await card.findByRole('heading', { name: 'Envoi automatique' })).toBeVisible()
    await userEvent.click(await card.findByRole('button', { name: 'Fermer' }))
    expect(card.getByRole('button', { name: 'Automatiser ces envois…' })).toBeVisible()
  })

  it('un lot ordinaire ne part jamais seul, même avec une règle à côté', async () => {
    const spy = mockFetch({
      [GET]: which(
        json(over(['sent', 'sent', 'sent'], { by_rule: true })),
        json({ ...DRAFT, held: 'numbers', also_by_rule: true }),
      ),
    })
    render(<MissionEmails orgId="org-acme" missionId={MISSION} />)
    expect(await screen.findByText(
      'Envoi automatique suspendu : nombre de messages inhabituel.',
    )).toBeVisible()
    expect(send()).toBeVisible()
    expect(callsTo(spy, NEXT)).toHaveLength(0)
  })
})
