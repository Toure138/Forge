import { useId } from 'react'
import type { WorkflowFinal, WorkflowRunStep } from '../../lib/api'
import { OUTCOME_MESSAGES, limitsSentence } from '../../lib/errors'
import { formatSpending } from '../../lib/models'
import { stepTitle } from '../../lib/workflows'
import { VerifiedCitations } from '../chat/Citations'
import { CopyButton } from '../chat/CopyButton'
import { Readings } from '../chat/Readings'
import { RichText } from '../chat/RichText'
import { useArrival } from '../chat/useArrival'
import { useRunSourceViewer } from '../chat/useCitationViewer'
import { withoutSources } from './copyResult'

interface Props {
  orgId: string
  runId: string
  steps: readonly WorkflowRunStep[]
  final: WorkflowFinal
}

/**
 * The result of a run (FR-20 to FR-25): first what is missing, then the verified text with its
 * sources, and what it cost. It exists only in this page (H9). A document not read is said so,
 * never why. The text and the names are untrusted: React text only. The focus comes here when it
 * appears.
 */
export function WorkflowResult({ orgId, runId, steps, final }: Props) {
  const titleId = useId()
  const title = useArrival<HTMLHeadingElement>()
  const viewer = useRunSourceViewer(orgId, runId)
  const numbers = final.citations.map((c) => c.n)
  const text = final.text.trim() === '' ? null : final.text

  return (
    <section aria-labelledby={titleId} className="space-y-5">
      <div className="space-y-3">
        <h2
          id={titleId}
          ref={title}
          tabIndex={-1}
          className={`scroll-my-6 text-xl leading-snug font-bold outline-none ${final.incomplete ? 'text-warn' : ''}`}
        >
          {final.outcome === 'no_documents'
            ? 'Aucun document trouvé'
            : final.incomplete
              ? 'Résultat incomplet'
              : 'Résultat'}
        </h2>
        {final.failed_step !== null && (
          <p className="text-pretty wrap-anywhere">
            L'étape {final.failed_step + 1}, {stepTitle(steps, final.failed_step)}, a échoué. Voici
            le dernier texte terminé avant elle.
          </p>
        )}
        {final.limits.length > 0 && <p>{limitsSentence(final.limits)}</p>}
        {final.truncated && <p>Le texte ci-dessous a été coupé avant la fin.</p>}
        {text !== null && (
          <p className="text-pretty text-warn">
            Ce résultat n'est pas gardé : copiez-le avant de fermer ou de quitter cette page, il ne
            pourra pas être rouvert.
          </p>
        )}
        {final.readings.length > 0 && (
          <Readings label="Documents lus" documents={final.readings} open={final.incomplete} />
        )}
      </div>

      {text === null ? (
        <p className="text-pretty">{NO_TEXT[final.outcome]}</p>
      ) : (
        <>
          <div className="text-[1.0625rem] leading-[1.75]">
            <RichText
              text={text}
              citationNumbers={numbers}
              openNumber={viewer.opened?.n}
              onCite={(n, marker) => viewer.open(n, { returnTo: marker, moveFocus: true })}
            />
          </div>
          {numbers.length === 0 ? (
            <CopyButton text={text} />
          ) : (
            <div className="flex flex-wrap gap-x-3 gap-y-2">
              <CopyButton label="Copier avec les numéros" text={text} />
              <CopyButton label="Copier sans les numéros" text={withoutSources(text, numbers)} />
            </div>
          )}
        </>
      )}
      {/* `Citations` lies over the frame: nothing around it may be positioned. */}
      <div>
        <VerifiedCitations
          orgId={orgId}
          citations={final.citations}
          viewer={viewer}
          canDownload // `workflows:use` comes with `knowledge_bases:use`
        />
      </div>
      <p className="border-t border-line pt-4 text-sm text-pretty text-muted">
        {final.cost_usd === 0
          ? "Cette exécution n'a rien coûté."
          : `Coût réel de l'exécution : ${formatSpending(final.cost_usd)}. Le reste mis de côté vous est rendu.`}
      </p>
    </section>
  )
}

/** Instead of a text: a fixed sentence, which says nothing of a document out of reach. */
const NO_TEXT: Readonly<Record<WorkflowFinal['outcome'], string>> = {
  // Never expected with an empty text.
  answered: OUTCOME_MESSAGES.no_source,
  not_found: OUTCOME_MESSAGES.not_found,
  no_source: OUTCOME_MESSAGES.no_source,
  no_documents:
    "Aucun document ne correspond dans les bases de ce workflow. L'exécution s'est arrêtée, sans rien lire ni rédiger.",
}
