import { useEffect, useId, useRef } from 'react'
import {
  type ActiveOrganization,
  type ResultExportKind,
  type WorkflowFinal,
  type WorkflowRunStep,
  checkRunFile,
  downloadRunFile,
} from '../../lib/api'
import { OUTCOME_MESSAGES, limitsSentence, messageFor } from '../../lib/errors'
import { formatSpending } from '../../lib/models'
import { PERSONAL_SOURCES } from '../../lib/personalSources'
import { stepTitle } from '../../lib/workflows'
import { Answer } from '../answer/Answer'
import { AnswerCopy } from '../answer/AnswerCopy'
import { Readings } from '../chat/Readings'
import { Sources } from '../chat/Sources'
import { useArrival } from '../chat/useArrival'
import { useRunSourceViewer } from '../chat/useCitationViewer'
import { ResultFiles } from '../files/ResultFiles'
import { BUTTON } from '../agents/styles'
import { ExportDialog } from './ExportDialog'
import { PersonalSources } from './PersonalSources'
import { personalSourcesOf, usePersonalSources } from './usePersonalSources'
import { KIND_NAMES, TITLE_MAX, useExport } from './useExport'

interface Props {
  organization: ActiveOrganization
  /** Of the workflow: the title proposed for a sending starts with it (spec 022, FR-3). */
  workflowName: string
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
export function WorkflowResult({ organization, workflowName, runId, steps, final }: Props) {
  const orgId = organization.id
  const titleId = useId()
  const title = useArrival<HTMLHeadingElement>()
  const viewer = useRunSourceViewer(orgId, runId, final.citations)
  const personal = final.source === 'bases' ? null : final.source
  const words = personal === null ? null : PERSONAL_SOURCES[personal]
  const personalItems = personalSourcesOf(final)
  const personalViewer = usePersonalSources(final.source, orgId, runId)
  const numbers = (personal === null ? final.citations : personalItems).map((c) => c.n)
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
            ? (words?.noneFound ?? 'Aucun document trouvé')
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
          <Readings
            heading={words === null ? 'Documents' : capitalized(words.many)}
            label={`${words === null ? 'Documents' : capitalized(words.many)} lus`}
            // Without a name: gone from Google since the list was approved.
            documents={final.readings.map((one) => (one.name === '' && words !== null ? { ...one, name: `Un ${words.one}` } : one))}
            open={final.incomplete}
          />
        )}
      </div>

      {text === null ? (
        <p className="text-pretty">{words !== null && final.outcome === 'no_documents' ? `${words.noneFound}. L’exécution s’est arrêtée sans lecture ni rédaction.` : NO_TEXT[final.outcome]}</p>
      ) : (
        <>
          <div className="text-[1.0625rem] leading-[1.75]">
            <Answer
              text={text}
              blocks={final.blocks}
              citationNumbers={numbers}
              openNumber={personal === null ? viewer.opened?.n : personalViewer.opened?.n}
              onCite={(n, marker) => personal === null ? viewer.open(n, { returnTo: marker, moveFocus: true }) : void personalViewer.open(n, marker)}
            />
          </div>
          <AnswerCopy text={text} citationNumbers={numbers} />
          {final.seal !== null && (
            <>
              <ResultFiles
                check={() => checkRunFile(orgId, runId)}
                make={(_, choice) => downloadRunFile(orgId, runId, { ...choice, result: final })}
                defaultTitle={proposedTitle(workflowName)}
                hasSources={numbers.length > 0}
              />
              <ResultExport
                organization={organization}
                workflowName={workflowName}
                runId={runId}
                final={final}
              />
            </>
          )}
        </>
      )}
      {/* `Sources` lies over the frame: nothing around it may be positioned. */}
      {personal !== null ? <PersonalSources source={personal} items={personalItems} viewer={personalViewer} /> : <Sources
        orgId={orgId}
        sources={final.citations}
        viewer={viewer}
        canDownload // `workflows:use` comes with `knowledge_bases:use`
      />}
      <p className="border-t border-line pt-4 text-sm text-pretty text-muted">
        {final.cost_usd === 0
          ? "Cette exécution n'a rien coûté."
          : `Coût réel de l'exécution : ${formatSpending(final.cost_usd)}. Le reste mis de côté vous est rendu.`}
      </p>
    </section>
  )
}

const capitalized = (word: string) => word[0].toUpperCase() + word.slice(1)

/** Instead of a text: a fixed sentence, which says nothing of a document out of reach. */
const NO_TEXT: Readonly<Record<WorkflowFinal['outcome'], string>> = {
  // Never expected with an empty text; `unsourced` only comes from a browser (spec 042).
  answered: OUTCOME_MESSAGES.no_source,
  unsourced: OUTCOME_MESSAGES.no_source,
  not_found: OUTCOME_MESSAGES.not_found,
  no_source: OUTCOME_MESSAGES.no_source,
  no_documents:
    "Aucun document ne correspond dans les bases de ce workflow. L'exécution s'est arrêtée, sans rien lire ni rédiger.",
}

/** « Workflow – 26/12/2026 », within the limit (FR-3). */
function proposedTitle(workflowName: string): string {
  return `${workflowName} – ${new Date().toLocaleDateString('fr-FR')}`.slice(0, TITLE_MAX)
}

/**
 * Sending the result to Google (spec 022, FR-1, FR-13 to FR-15): « Google Docs » always, « Google
 * Sheets » when the result has a table. Nothing without `results:export` (a Guest), nor when the
 * organization stopped sending. A result that the server says confidential keeps its buttons,
 * inactive, with the reason. The interface hides; the server decides.
 */
function ResultExport({
  organization,
  workflowName,
  runId,
  final,
}: {
  organization: ActiveOrganization
  workflowName: string
  runId: string
  final: WorkflowFinal
}) {
  const exporting = useExport(organization.id, runId, final)
  const { dialog, blocked, content } = exporting
  const reasonId = useId()
  const buttons = useRef(new Map<ResultExportKind, HTMLButtonElement>())
  const stopped = useRef<HTMLParagraphElement>(null)
  /** The button that opened the confirmation: the focus goes back to it when it closes. */
  const opener = useRef<ResultExportKind | null>(null)
  const isOpen = dialog !== null

  useEffect(() => {
    if (isOpen || opener.current === null) return
    const kind = opener.current
    opener.current = null
    if (blocked === 'result_export_disabled') stopped.current?.focus()
    else buttons.current.get(kind)?.focus()
  }, [isOpen, blocked])

  const allowed =
    organization.permissions.includes('results:export') && organization.result_export_enabled
  if (!allowed) return null
  if (blocked === 'result_export_disabled' || blocked === 'result_access_lost') {
    return (
      <p ref={stopped} tabIndex={-1} className="text-pretty text-muted outline-none">
        {messageFor(blocked)}
      </p>
    )
  }
  const confidential = blocked === 'result_confidential'
  const kinds: ResultExportKind[] = content.tables > 0 ? ['document', 'spreadsheet'] : ['document']

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-x-3 gap-y-2">
        {kinds.map((kind) => (
          <button
            key={kind}
            ref={(element) => {
              if (element === null) buttons.current.delete(kind)
              else buttons.current.set(kind, element)
            }}
            type="button"
            aria-disabled={confidential}
            aria-describedby={confidential ? reasonId : undefined}
            onClick={() => {
              if (confidential) return
              opener.current = kind
              void exporting.open(kind)
            }}
            className={`${BUTTON} aria-disabled:cursor-default aria-disabled:text-muted`}
          >
            Envoyer vers {KIND_NAMES[kind]}
          </button>
        ))}
      </div>
      {confidential && (
        <p id={reasonId} className="text-sm text-pretty text-muted">
          {messageFor('result_confidential')}
        </p>
      )}
      {dialog !== null && (
        <ExportDialog
          key={dialog.kind}
          state={dialog}
          content={content}
          defaultTitle={proposedTitle(workflowName)}
          onSend={(choice) => void exporting.send(choice)}
          onAuthorized={exporting.authorized}
          onClose={exporting.close}
        />
      )}
    </div>
  )
}
