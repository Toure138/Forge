import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type ReceivedSupportRequest,
  type SupportDecision,
  type SupportRequests,
  decideSupport,
  listReceivedSupport,
  replaceSupportCode,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { formatDate } from '../../lib/format'
import { ConfirmBox } from '../agents/ConfirmBox'
import { BUTTON, DANGER_BUTTON, MAIN_BUTTON } from '../agents/styles'
import { CopyButton } from '../chat/CopyButton'
import { MoreAbout } from '../layout/MoreAbout'
import { hoursLabel, statusLabel } from './supportWords'

interface Props {
  orgId: string
  /** Changes when a decision was taken elsewhere on the page: read again. */
  version: number
  onDecided: () => void
}

const SAID: Readonly<Record<SupportDecision, string>> = {
  accept: 'Accès de support accepté.',
  refuse: 'Demande refusée.',
  stop: 'Accès de support arrêté.',
}

/**
 * The support access, for an Owner (spec 031, FR-5, FR-7, FR-14): the code to give, and the
 * requests with their reason, an untrusted text shown as it is.
 */
export function SupportSettings({ orgId, version, onDecided }: Props) {
  const [shown, setShown] = useState<SupportRequests | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [isReplacing, setReplacing] = useState(false)
  const busy = useRef(false)
  /** The next change of `version` comes from here. */
  const isMine = useRef(false)
  const heading = useRef<HTMLHeadingElement>(null)

  const read = useCallback(
    () =>
      listReceivedSupport(orgId).then(setShown, (err: unknown) => setError(errorMessage(err))),
    [orgId],
  )
  useEffect(() => {
    // Decided in the banner: what was said here is no longer true.
    if (!isMine.current) setMessage(null)
    isMine.current = false
    void read()
  }, [read, version])

  /** One action at a time. What was pressed goes away: the focus is on the title. */
  const act = async (action: () => Promise<void>, said: string) => {
    if (busy.current) return
    busy.current = true
    setError(null)
    setMessage(null)
    try {
      await action()
      setMessage(said)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      busy.current = false
      heading.current?.focus()
      void read()
    }
  }
  const decide = (request: ReceivedSupportRequest, decision: SupportDecision) =>
    act(async () => {
      await decideSupport(orgId, request.id, decision)
      isMine.current = true
      onDecided()
    }, SAID[decision])
  const replace = () => {
    setReplacing(false)
    void act(async () => {
      const code = await replaceSupportCode(orgId)
      setShown((before) => before && { ...before, code })
    }, 'Code remplacé.')
  }

  return (
    <section className="space-y-3">
      <h3 ref={heading} tabIndex={-1} className="font-semibold outline-none">
        Accès de support
      </h3>
      <MoreAbout about="l'accès de support" label="Ce que voit le support">
        <p>
          Le nom de l'organisation et ses réglages, le nombre de membres et de documents, les
          raisons des erreurs et la dépense du mois. Jamais une conversation, un document, ni le
          nom d'une personne.
        </p>
      </MoreAbout>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <p role="status" className="text-sm text-ok empty:hidden">
        {message}
      </p>
      {shown === null && error === null && <p className="text-sm text-muted">Chargement…</p>}
      {shown !== null && (
        <>
          <p className="text-sm">
            <span className="text-muted">Code de support</span>
            <br />
            <code className="text-base font-semibold break-all">
              {shown.code.match(/.{1,4}/g)?.join(' ')}
            </code>
          </p>
          <div className="flex flex-wrap gap-2">
            <CopyButton text={shown.code} subject="le code de support" />
            <button
              type="button"
              aria-label="Remplacer le code de support"
              onClick={() => setReplacing(true)}
              className={BUTTON}
            >
              Remplacer
            </button>
          </div>
          {isReplacing && (
            <ConfirmBox
              title="Remplacer le code de support ?"
              confirmLabel="Remplacer"
              cancelLabel="Annuler"
              onConfirm={replace}
              onCancel={() => setReplacing(false)}
            >
              L'ancien code ne fonctionnera plus.
            </ConfirmBox>
          )}
          {shown.requests.length > 0 && (
            <ul aria-label="Demandes de support" className="max-w-2xl divide-y divide-line">
              {shown.requests.map((request) => (
                <Request key={request.id} request={request} onDecide={decide} />
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  )
}

function Request({
  request,
  onDecide,
}: {
  request: ReceivedSupportRequest
  onDecide: (request: ReceivedSupportRequest, decision: SupportDecision) => Promise<void>
}) {
  const who = request.operator_email
  return (
    <li className="space-y-2 py-3 text-sm">
      <p className="font-medium wrap-anywhere">{who}</p>
      <p className="whitespace-pre-wrap wrap-anywhere">{request.reason}</p>
      <p className="text-muted">
        {hoursLabel(request.hours)}, demandé le {formatDate(request.created_at)}
        <br />
        {statusLabel(request)}
      </p>
      {request.status === 'pending' && (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            aria-label={`Accepter la demande de ${who}`}
            onClick={() => void onDecide(request, 'accept')}
            className={MAIN_BUTTON}
          >
            Accepter
          </button>
          <button
            type="button"
            aria-label={`Refuser la demande de ${who}`}
            onClick={() => void onDecide(request, 'refuse')}
            className={BUTTON}
          >
            Refuser
          </button>
        </div>
      )}
      {request.status === 'open' && (
        <button
          type="button"
          aria-label={`Arrêter l'accès de ${who}`}
          onClick={() => void onDecide(request, 'stop')}
          className={DANGER_BUTTON}
        >
          Arrêter
        </button>
      )}
    </li>
  )
}
