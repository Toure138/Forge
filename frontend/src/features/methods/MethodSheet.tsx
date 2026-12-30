import { accessLabel } from '../../lib/agents'
import type { MethodSummary, WorkflowSummary } from '../../lib/api'
import { formatSpending } from '../../lib/models'
import { ADMINISTRATORS_SEE } from '../../lib/workflows'
import { Facts } from '../agents/Catalogue'
import { Deletion } from '../agents/Deletion'
import { BUTTON, MAIN_BUTTON } from '../agents/styles'
import { MethodSteps } from './MethodSteps'
import { METHOD_SCOPE_SENTENCES, MISSIONS_MAY_STOP, missingBasesMessage } from './methodWords'

interface Props {
  workflow: WorkflowSummary
  method: MethodSummary
  onLaunch: () => void
  onEdit: () => void
  /** Throws the refusal of the server. */
  onDelete: () => Promise<void>
}

/**
 * The sheet of a method among the agents (spec 039, FR-7, FR-12, FR-15): what it does and asks, and
 * for its owner alone, what came of their own launches.
 */
export function MethodSheet({ workflow, method, onLaunch, onEdit, onDelete }: Props) {
  const { is_owner: isMine, owner_name: ownerName, questions, scope } = workflow
  const readable = workflow.readable_knowledge_bases
  const total = workflow.total_knowledge_bases
  const { use } = method
  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-[1.625rem] leading-tight font-bold wrap-anywhere">{workflow.name}</h2>
        {workflow.description !== '' && (
          <p className="mt-1.5 text-pretty wrap-anywhere whitespace-pre-line text-muted">
            {workflow.description}
          </p>
        )}
      </div>
      {(readable >= total || isMine) && (
        <div className="flex flex-wrap gap-2">
          {readable >= total && (
            <button type="button" onClick={onLaunch} className={MAIN_BUTTON}>
              Lancer
            </button>
          )}
          {isMine && (
            <button type="button" onClick={onEdit} className={BUTTON}>
              Modifier
            </button>
          )}
        </div>
      )}
      {readable < total && (
        <p className="rounded-lg bg-page px-4 py-3.5 text-pretty">
          {missingBasesMessage(readable, total)}
        </p>
      )}
      <Facts
        facts={[
          ...(isMine
            ? []
            : [
                {
                  term: 'Propriétaire',
                  value: ownerName ?? 'Sans propriétaire',
                  warn: ownerName === null,
                },
                { term: 'Vos accès', value: accessLabel(workflow), warn: readable < total },
              ]),
          ...(use === null ? [] : launchesOf(use)),
        ]}
      />
      <div className="space-y-2">
        <h3 className="font-semibold">Tâches</h3>
        <MethodSteps steps={method.steps} />
      </div>
      {questions.length > 0 && (
        <div className="space-y-2">
          <h3 className="font-semibold">Questions au lancement</h3>
          <ul aria-label="Questions au lancement" className="space-y-1 text-pretty wrap-anywhere">
            {questions.map((question, i) => (
              <li key={i}>{question.text}</li>
            ))}
          </ul>
        </div>
      )}
      {scope !== null && (
        <p className="text-sm text-pretty text-muted">
          {METHOD_SCOPE_SENTENCES[scope]} {ADMINISTRATORS_SEE}
        </p>
      )}
      {isMine && (
        <Deletion label="Supprimer la méthode" name={workflow.name} onDelete={onDelete}>
          {MISSIONS_MAY_STOP} C'est définitif.
        </Deletion>
      )}
    </div>
  )
}

function launchesOf({ launches, complete, average_cost_usd: cost }: NonNullable<MethodSummary['use']>) {
  if (launches === 0) return [{ term: 'Vos lancements', value: 'Aucun' }]
  return [
    { term: 'Vos lancements', value: String(launches) },
    { term: 'Résultats complets', value: String(complete) },
    ...(cost === null ? [] : [{ term: 'Coût moyen', value: formatSpending(cost) }]),
  ]
}
