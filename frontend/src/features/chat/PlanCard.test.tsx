import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { AnalysisPlan, SpendingRefusal } from '../../lib/api'
import { EST, NORD, OUEST, PLAN, SMALL_PLAN, SUD } from '../../test/analysis'
import { HOSTILE_NAME, MY_LIMIT_REACHED } from '../../test/fixtures'
import { PlanCard } from './PlanCard'

function show(plan: AnalysisPlan = PLAN, more: Partial<Parameters<typeof PlanCard>[0]> = {}) {
  const onApprove = vi.fn()
  const onRefuse = vi.fn()
  render(
    <PlanCard
      plan={plan}
      busy={null}
      refusal={null}
      onApprove={onApprove}
      onRefuse={onRefuse}
      {...more}
    />,
  )
  return { onApprove, onRefuse }
}

const card = () => screen.getByRole('region', { name: 'Plan à approuver' })
const box = (name: string) => screen.getByRole('checkbox', { name: new RegExp(`^${name}`) })
const approve = () => screen.getByRole('button', { name: 'Approuver et lire' })
const warnings = () =>
  within(screen.getByRole('list', { name: 'À savoir' }))
    .getAllByRole('listitem')
    .map((item) => item.textContent)

describe('PlanCard', () => {
  it('tout ce qui sert à décider, et le focus sur le plan', () => {
    show()
    expect(within(card()).getByRole('heading', { name: 'Plan à approuver' })).toHaveFocus()
    expect(screen.getByText(PLAN.understanding)).toBeInTheDocument()

    const documents = within(screen.getByRole('group', { name: 'Documents à lire' }))
    expect(documents.getAllByRole('checkbox').map((b) => b.closest('label')?.textContent)).toEqual([
      'Contrat Nord.pdf environ 12 pages',
      'Contrat Sud.pdf environ 1 page',
      'Contrat Est.pdf en partie : environ 210 pages sur 400',
      'Ancien contrat Ouest.pdf environ 30 pages',
    ])
    for (const checkbox of documents.getAllByRole('checkbox')) expect(checkbox).toBeChecked()
    expect(screen.getByRole('status')).toHaveTextContent('4 documents seront lus.')

    expect(screen.getByText('Gemini 3.8 Flash · Google')).toBeInTheDocument()
    expect(screen.getByText('Le texte des documents sera envoyé à Google.')).toBeInTheDocument()
    // 1.871234 $: never less than the maximum.
    expect(screen.getByText('1,88 $ au plus')).toBeInTheDocument()
    expect(screen.getByText(/dépense réelle est en général plus basse/)).toBeInTheDocument()
    expect(warnings()).toEqual([
      'Il y a trop de texte pour tout lire : les documents les plus longs seront lus en partie.',
    ])
  })

  it.each<[string, Partial<AnalysisPlan>, RegExp]>([
    ["peut s'arrêter avant la fin", { may_stop_early: true }, /peut s'arrêter avant la fin/],
    ['liste incomplète', { listing_incomplete: true }, /n'a pas pu tous les examiner/],
    ['trop de documents', { limits: ['documents'] }, /nombre maximal/],
    ['recherche limitée', { limits: ['searches'] }, /recherche s'est arrêtée/],
  ])('avertissement : %s', (_, changes, expected) => {
    show({ ...SMALL_PLAN, ...changes })
    expect(warnings()).toEqual([expect.stringMatching(expected)])
  })

  it("« trop de texte » disparaît avec le seul document lu en partie, et revient avec lui", async () => {
    show()
    await userEvent.click(box(EST.name))
    expect(screen.queryByRole('list', { name: 'À savoir' })).toBeNull()
    await userEvent.click(box(EST.name))
    expect(warnings()).toEqual([expect.stringMatching(/trop de texte/)])
  })

  it('un plan sans rien à signaler ne montre aucun avertissement', () => {
    show(SMALL_PLAN)
    expect(screen.queryByRole('list', { name: 'À savoir' })).toBeNull()
  })

  it("un document retiré n'est pas envoyé ; sans document, rien à approuver", async () => {
    const { onApprove } = show()
    await userEvent.click(box(OUEST.name))
    expect(screen.getByText('ne sera pas lu')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('3 documents sur 4 seront lus.')
    await userEvent.click(approve())
    expect(onApprove).toHaveBeenLastCalledWith([NORD, SUD, EST].map((d) => d.document_id))

    onApprove.mockClear()
    for (const { name } of [NORD, SUD, EST]) await userEvent.click(box(name))
    expect(screen.getByRole('status')).toHaveTextContent('Gardez au moins un document')
    expect(approve()).toBeDisabled()
    await userEvent.click(approve())
    expect(onApprove).not.toHaveBeenCalled()
  })

  it('au clavier seul : retirer un document, approuver, refuser', async () => {
    const { onApprove, onRefuse } = show(SMALL_PLAN)
    const user = userEvent.setup()
    await user.tab()
    expect(box(NORD.name)).toHaveFocus()
    await user.keyboard(' ')
    await user.tab()
    await user.tab()
    expect(approve()).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(onApprove).toHaveBeenCalledExactlyOnceWith([SUD.document_id])
    await user.tab()
    expect(screen.getByRole('button', { name: 'Refuser' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(onRefuse).toHaveBeenCalledOnce()
  })

  it("pendant l'envoi : ni second accord, ni refus, et le focus reste en place", async () => {
    const { onApprove, onRefuse } = show(SMALL_PLAN, { busy: 'approving' })
    expect(approve()).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(approve())
    await userEvent.click(screen.getByRole('button', { name: 'Refuser' }))
    expect(approve()).toBeEnabled() // not `disabled`, which would lose the focus
    expect(onApprove).not.toHaveBeenCalled()
    expect(onRefuse).not.toHaveBeenCalled()
  })

  it.each<[string, Partial<SpendingRefusal>, RegExp]>([
    [
      'ma limite, avec ce qui me reste',
      { available_usd: 1.709 },
      /^Cette analyse peut encore coûter 1,72\s\$ au plus, et il vous reste 1,70\s\$ ce mois-ci\./,
    ],
    [
      "celle de l'organisation, sans montant disponible",
      { limit: 'organization' },
      /^Cette analyse peut encore coûter 1,72\s\$ au plus : c'est plus que ce qu'il reste à votre organisation ce mois-ci\. Sa limite se renouvelle/,
    ],
  ])("accord refusé par une limite, %s : l'accord reste possible", async (_, changes, expected) => {
    const spending = { ...MY_LIMIT_REACHED, needed_usd: 1.7134, ...changes }
    const { onApprove, onRefuse } = show(SMALL_PLAN, {
      refusal: { code: 'spending_limit_reached', spending },
    })
    expect(screen.getByRole('alert')).toHaveTextContent(expected)
    // One amount, or two when the limit is the person's own.
    const amounts = screen.getByRole('alert').textContent?.match(/\d+,\d\d/g)
    expect(amounts).toHaveLength(spending.available_usd === null ? 1 : 2)
    await userEvent.click(approve())
    expect(onApprove).toHaveBeenCalledOnce()
    await userEvent.click(screen.getByRole('button', { name: 'Refuser' }))
    expect(onRefuse).toHaveBeenCalledOnce()
  })

  // Spec 018, FR-14: a workflow at work also refuses the agreement.
  it("accord refusé pendant l'exécution d'un workflow : le plan reste, l'accord aussi", async () => {
    const { onApprove } = show(PLAN, { refusal: { code: 'run_in_progress' } })
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Une exécution, une analyse ou une mission est déjà en cours. Attendez sa fin, ou arrêtez-la.',
    )
    expect(box(NORD.name)).toBeChecked()
    await userEvent.click(approve())
    expect(onApprove).toHaveBeenCalledExactlyOnceWith(PLAN.documents.map((d) => d.document_id))
  })

  it('un nom ou un texte piégé reste du texte', () => {
    show({
      ...SMALL_PLAN,
      understanding: HOSTILE_NAME,
      documents: [{ ...NORD, name: HOSTILE_NAME }],
    })
    expect(within(card()).getAllByText(HOSTILE_NAME)).toHaveLength(2)
    expect(card().querySelector('a, img, script')).toBeNull()
  })
})
