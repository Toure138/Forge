import { SeenText } from '../answer/SeenText'
import type { ExternalArgument, ExternalCallEvent, ExternalCallOutcome, ToolServerIdentity } from '../../lib/api'

/** What leaves, or left: nothing of it is hidden from who agrees to it. */
export function ExternalArguments({ args }: { args: ExternalArgument[] }) {
  return <dl className="space-y-2">{args.map((arg, index) => <div key={index}>
    <dt className="font-semibold break-all"><SeenText text={arg.name} /></dt>
    <dd className="whitespace-pre-wrap break-all"><SeenText text={arg.value} /></dd>
  </div>)}</dl>
}
const outcomes: Record<ExternalCallOutcome, string> = {
  succeeded: 'Terminé', truncated: 'Terminé, réponse coupée', timed_out: 'Délai dépassé',
  failed: 'Échec', refused_by_limit: 'Limite atteinte', refused_by_person: 'Refusé',
  withdrawn: 'Appel retiré', expired: 'Demande expirée', awaiting_confirmation: 'En attente de votre accord',
}
export function ExternalCall({ call, server }: { call: ExternalCallEvent; server?: ToolServerIdentity | null }) {
  return <section className="my-3 space-y-2 rounded-lg border border-line p-3 text-sm break-words">
    <p className="font-semibold">{server?.name} — {call.tool}</p>
    {server && <p className="text-muted">{server.host}</p>}
    <ExternalArguments args={call.arguments} />
    <p role="status">{call.status === 'sent' ? 'Appel envoyé' : outcomes[call.outcome]}</p>
  </section>
}
