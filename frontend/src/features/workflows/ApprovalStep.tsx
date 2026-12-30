import { type ReactNode, useId, useState } from 'react'
import type { ApprovalDocument, WorkflowApproval } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { eventWhen } from '../../lib/personalSources'
import { formatSpending } from '../../lib/models'
import { waitingLabel } from '../../lib/workflows'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import { Answer } from '../answer/Answer'
import { DocumentChoice } from '../chat/DocumentChoice'
import { Sources } from '../chat/Sources'
import { useArrival } from '../chat/useArrival'
import { useRunSourceViewer } from '../chat/useCitationViewer'

interface Props {
  orgId: string
  runId: string
  approval: WorkflowApproval
  /** An answer, or a new reading, on its way to the server. */
  busy: 'approving' | 'refusing' | 'reading' | null
  /** The code of the last refusal; the run still waits. */
  refusal: string | null
  /** With the documents kept only, at least one; null for a text. */
  onApprove: (documentIds: string[] | null) => void
  onRefuse: () => void
  /** Asks again for what could not be shown. */
  onRetry: () => void
}

/**
 * What waits for my agreement (FR-16 to FR-19): the documents found, which can be taken away, or
 * the text written, with its sources. Only what is shown can be approved. Names, message and text
 * are untrusted: React text only. The focus comes here when it appears.
 */
export function ApprovalStep({
  orgId,
  runId,
  approval,
  busy,
  refusal,
  onApprove,
  onRefuse,
  onRetry,
}: Props) {
  const titleId = useId()
  const moneyId = useId()
  const messageId = useId()
  const title = useArrival<HTMLHeadingElement>()
  /** What I ticked or unticked, by ID; the rest is as proposed. */
  const [chosen, setChosen] = useState<Readonly<Record<string, boolean>>>({})
  const { documents, text } = approval
  const isList = approval.kind !== 'text'
  const personal = personalListOf(approval)
  const listed =
    personal?.items ?? documents.map((d) => ({ id: d.document_id, proposed: true }))
  const isKept = ({ id, proposed }: { id: string; proposed: boolean }) => chosen[id] ?? proposed
  const kept = listed.filter(isKept).map((item) => item.id)
  const toggle = (id: string, keep: boolean) => setChosen((given) => ({ ...given, [id]: keep }))
  // Never why: a right taken away and a Drive that does not answer are not told apart (FR-28).
  const hidden = isList ? listed.length === 0 : text === null

  return (
    <section
      aria-labelledby={titleId}
      className="space-y-5 rounded-lg border border-edge p-4 split:p-5"
    >
      <div>
        <h2
          id={titleId}
          ref={title}
          tabIndex={-1}
          className="scroll-my-10 text-xl leading-snug font-bold outline-none"
        >
          {personal !== null ? personal.title : isList ? 'Documents à approuver' : 'Texte à approuver'}
        </h2>
        <p className="mt-1 text-sm text-pretty text-muted">
          {waitingLabel(approval)}. Vous pouvez fermer cette page : l'exécution vous attend dans
          « Agents ».
        </p>
      </div>
      {approval.message !== '' && (
        // Told apart from the words of Forge: it gives no agreement (spec 020, FR-10).
        <div role="group" aria-labelledby={messageId} className="rounded-lg bg-control px-4 py-3.5">
          <p id={messageId} className="mb-1 text-sm text-muted">
            Message de l'auteur du workflow
          </p>
          <p className="text-pretty wrap-anywhere whitespace-pre-line">{approval.message}</p>
        </div>
      )}

      {hidden ? (
        <p role="status" className="text-pretty text-warn">
          {isList ? 'La liste' : 'Le texte'} ne peut pas être {isList ? 'montrée' : 'montré'} pour le
          moment, donc pas approuvé{isList && 'e'}. Réessayez dans un instant.
        </p>
      ) : personal !== null ? (
        <fieldset disabled={busy !== null}>
          <legend className="font-semibold">{personal.found}</legend>
          <ul className="mt-2 border-t border-line">
            {personal.items.map(item => (
              <li key={item.id} className="border-b border-line py-3">
                <label className="flex items-start gap-3">
                  <input type="checkbox" checked={isKept(item)}
                    onChange={event => toggle(item.id, event.target.checked)} />
                  <span className="min-w-0 wrap-anywhere">
                    <span className="block font-semibold">{item.title}</span>
                    {item.from !== undefined && <span className="block">{item.from}</span>}
                    <span className="block text-sm text-muted">{item.when}</span>
                    {/* Unticked until I say otherwise (spec 029, FR-9). */}
                    {!item.proposed && <span className="block text-sm text-warn">Privé</span>}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <p role="status">{kept.length === 0 ? personal.none : `${kept.length} sur ${listed.length} ${personal.kept}`}</p>
        </fieldset>
      ) : isList ? (
        <fieldset disabled={busy !== null}>
          <legend className="font-semibold">Documents trouvés</legend>
          <ul className="mt-2 border-t border-line">
            {documents.map((document) => {
              const { document_id: id, name } = document
              const keeps = kept.includes(id)
              return (
                <DocumentChoice
                  key={id}
                  name={name}
                  note={keeps ? pagesOf(document) : 'ne sera pas utilisé'}
                  kept={keeps}
                  onToggle={(keep) => toggle(id, keep)}
                />
              )
            })}
          </ul>
          <p
            role="status"
            className={`mt-2 text-sm ${kept.length === 0 ? 'text-warn' : 'text-muted'}`}
          >
            {selectionSentence(kept.length, documents.length)}
          </p>
        </fieldset>
      ) : (
        <WrittenText orgId={orgId} runId={runId} approval={approval} />
      )}

      <div id={moneyId} className="space-y-1.5 text-[0.9375rem] text-pretty">
        <p>
          Déjà dépensé : {formatSpending(approval.spent_usd)}. Mis de côté pour la suite :{' '}
          {formatSpending(approval.reserved_usd)}, jusqu'à votre réponse ou jusqu'à l'heure limite.
        </p>
        {approval.may_stop_early && !hidden && (
          <p className="text-warn">
            Ce montant peut ne pas suffire pour tout lire. Le résultat dira alors ce qui manque.
          </p>
        )}
      </div>

      {refusal !== null && (
        <p role="alert" className="text-pretty text-danger">
          {messageFor(refusal, { purpose: 'workflow' })}
        </p>
      )}

      {/* `aria-disabled` while the answer is sent: a disabled button would lose the focus. */}
      <div className="flex flex-wrap gap-2">
        {hidden ? (
          <ReplyButton busy={busy} onClick={onRetry} className={BUTTON}>
            Réessayer
          </ReplyButton>
        ) : (
          <ReplyButton
            busy={busy}
            disabled={isList && kept.length === 0}
            describedBy={moneyId}
            onClick={() => onApprove(isList ? kept : null)}
            className={DARK_BUTTON}
          >
            Approuver
          </ReplyButton>
        )}
        <ReplyButton busy={busy} onClick={onRefuse} className={BUTTON}>
          Refuser
        </ReplyButton>
      </div>
      <p className="text-sm text-pretty text-muted">
        Refuser arrête l'exécution. Ce qui n'a pas été dépensé vous est rendu.
      </p>
    </section>
  )
}

/** The emails or the events found, in words; null for documents and for a text. */
function personalListOf(approval: WorkflowApproval) {
  if (approval.kind === 'emails') {
    return {
      title: 'Courriels à approuver',
      found: 'Courriels trouvés',
      none: 'Gardez au moins un courriel, ou refusez.',
      kept: 'courriels gardés.',
      items: approval.emails.map((email) => ({
        id: email.email_id,
        proposed: true,
        title: email.subject || '(sans objet)',
        from: email.sender,
        when: new Date(email.date).toLocaleString('fr-FR'),
      })),
    }
  }
  if (approval.kind !== 'events') return null
  return {
    title: 'Événements à approuver',
    found: 'Événements trouvés',
    none: 'Gardez au moins un événement, ou refusez.',
    kept: 'événements gardés.',
    items: approval.events.map((event) => ({
      id: event.event_id,
      proposed: !event.private,
      title: event.title,
      from: undefined,
      when: eventWhen(event),
    })),
  }
}

function ReplyButton({
  busy,
  disabled,
  describedBy,
  onClick,
  className,
  children,
}: {
  busy: Props['busy']
  disabled?: boolean
  describedBy?: string
  onClick: () => void
  className: string
  children: ReactNode
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      aria-disabled={busy !== null}
      aria-describedby={describedBy}
      onClick={() => busy === null && onClick()}
      className={className}
    >
      {children}
    </button>
  )
}

/** The text that waits: the same rules as a result, its sources read again at each opening. */
function WrittenText({
  orgId,
  runId,
  approval,
}: {
  orgId: string
  runId: string
  approval: WorkflowApproval
}) {
  const viewer = useRunSourceViewer(orgId, runId, approval.citations)
  return (
    <div>
      <div className="text-[1.0625rem] leading-[1.75]">
        <Answer
          text={approval.text ?? ''}
          blocks={approval.blocks}
          citationNumbers={approval.citations.map((c) => c.n)}
          openNumber={viewer.opened?.n}
          onCite={(n, marker) => viewer.open(n, { returnTo: marker, moveFocus: true })}
        />
      </div>
      <Sources
        orgId={orgId}
        sources={approval.citations}
        viewer={viewer}
        canDownload // `workflows:use` comes with `knowledge_bases:use`
      />
    </div>
  )
}

/** The pages are counted from the length of the text: « environ ». */
function pagesOf({ pages }: ApprovalDocument): string {
  return `environ ${pages} ${pages > 1 ? 'pages' : 'page'}`
}

function selectionSentence(kept: number, total: number): string {
  if (kept === 0) return 'Gardez au moins un document, ou refusez.'
  const count = `${kept} ${kept > 1 ? 'documents' : 'document'}`
  const used = kept > 1 ? 'seront utilisés' : 'sera utilisé'
  return kept === total
    ? `${count} ${used}. Décochez ceux que vous ne voulez pas.`
    : `${count} sur ${total} ${used}.`
}
