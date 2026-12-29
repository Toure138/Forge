import { useId } from 'react'
import type { MySpending as Account } from '../../lib/api'
import { formatRenewal } from '../../lib/format'
import { formatRemaining, formatSpending } from '../../lib/models'
import { MoreAbout } from '../layout/MoreAbout'
import { Loaded } from './Loaded'
import type { Loadable } from './useSpending'

/** My account of the month (FR-17): nothing about anyone else, nor about the organization. */
export function MySpending({
  state,
  usesWorkflows,
  onRetry,
}: {
  state: Loadable<Account>
  /** `workflows:use`: money may also be set aside for a run that waits (spec 018). */
  usesWorkflows: boolean
  onRetry: () => void
}) {
  const titleId = useId()
  return (
    <section aria-labelledby={titleId}>
      <h2 id={titleId} className="text-xl leading-snug font-bold">
        Ma dépense
      </h2>
      <Loaded state={state} onRetry={onRetry}>
        {(account) => <Amounts account={account} usesWorkflows={usesWorkflows} />}
      </Loaded>
    </section>
  )
}

function Amounts({ account, usesWorkflows }: { account: Account; usesWorkflows: boolean }) {
  const amounts = [
    { term: 'Dépensé', value: formatSpending(account.spent_usd) },
    { term: 'Mis de côté', value: formatSpending(account.reserved_usd) },
    { term: 'Reste', value: formatRemaining(account.remaining_usd) },
    { term: 'Limite du mois', value: formatRemaining(account.limit_usd) },
  ]
  const nothing = account.spent_usd === 0 && account.reserved_usd === 0
  return (
    <>
      <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-5 split:grid-cols-4">
        {amounts.map(({ term, value }) => (
          <div key={term}>
            <dt className="text-[0.9375rem] text-muted">{term}</dt>
            <dd className="mt-0.5 text-2xl leading-tight font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-5 max-w-[68ch] space-y-1.5 text-pretty">
        {nothing && <p>Vous n'avez rien dépensé ce mois-ci.</p>}
        {account.limit_usd === 0 && (
          <p className="text-warn">
            Seuls les modèles gratuits sont utilisables : votre limite est de 0 $.
          </p>
        )}
        <p>Votre limite se renouvelle le {formatRenewal(account.renews_on)}.</p>
        <MoreAbout about="le calcul de vos dépenses">
          <p>
            Avant chaque réponse, son coût maximal est mis de côté, puis le reste vous est rendu. Un
            message peut donc être refusé un peu avant la limite.
          </p>
          {usesWorkflows && (
            <p>
              Un workflow qui attend votre accord compte aussi dans ce qui est mis de côté : ce
              qu'il n'a pas encore dépensé vous est rendu à la fin, ou après 24 heures sans réponse.
            </p>
          )}
          <p>Montants calculés par Forge. La facture du fournisseur fait foi.</p>
        </MoreAbout>
      </div>
    </>
  )
}
