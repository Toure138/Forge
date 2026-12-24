import { useId } from 'react'
import type { MySpending as Account } from '../../lib/api'
import { formatRenewal } from '../../lib/format'
import { formatRemaining, formatSpending } from '../../lib/models'
import { Loaded } from './Loaded'
import type { Loadable } from './useSpending'

/** My account of the month (FR-17): nothing about anyone else, nor about the organization. */
export function MySpending({
  state,
  onRetry,
}: {
  state: Loadable<Account>
  onRetry: () => void
}) {
  const titleId = useId()
  return (
    <section aria-labelledby={titleId}>
      <h2 id={titleId} className="text-xl leading-snug font-bold">
        Ma dépense
      </h2>
      <Loaded state={state} onRetry={onRetry}>
        {(account) => <Amounts account={account} />}
      </Loaded>
    </section>
  )
}

function Amounts({ account }: { account: Account }) {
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
        <p className="text-sm text-muted">
          Avant chaque réponse, son coût maximal est mis de côté, puis le reste vous est rendu. Un
          message peut donc être refusé un peu avant la limite.
        </p>
        <p className="text-sm text-muted">
          Montants calculés par Forge. La facture du fournisseur fait foi.
        </p>
      </div>
    </>
  )
}
