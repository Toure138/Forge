import { type ReactNode, useCallback, useEffect, useState } from 'react'
import {
  DRIVE_AUTHORIZE_URL,
  DRIVE_EXPORT_AUTHORIZE_URL,
  type Application,
  type ApplicationKey,
  type Applications,
  type ForgeScreen,
  type KeyedApplication,
  type PlannedApplication,
  type PlannedReason,
  getApplications,
  getPublicDataStatus,
} from '../../lib/api'
import { errorMessage, messageFor } from '../../lib/errors'
import { ACCEPT_ATTRIBUTE } from '../../lib/knowledgeBases'
import { AUTHORIZATIONS } from '../../lib/personalSources'
import { BADGE, BUTTON, FIELD, QUIET_BUTTON, SMALL_BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { State as ServerState } from '../tool-servers/RegistryCatalogue'
import type { Picking } from '../chat/useAttachments'
import { type GoogleAuthorization, useGoogleAuthorization } from '../workflows/useGoogleAuthorization'
import { FAMILY_LABELS, REASON_LABELS, isAbout, isNamed, wordsOf } from './words'

/** What a discussion opens with. */
export interface Wish {
  files?: readonly File[]
  picking?: Picking
  /** The external servers are chosen with the assistant. */
  servers?: boolean
}

interface Props {
  orgId: string
  /** Opens a new discussion. */
  onChat: (wish: Wish) => void
  onScreen: (screen: ForgeScreen) => void
  /** To the form of a server, whose key is given there (spec 055). */
  onPlug: (application: KeyedApplication) => void
}

type Loaded =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; found: Applications }

/** Whether the public service answers now: asked only when it is offered. */
type Answers = 'asking' | 'yes' | 'no'

/** What Forge can use, and in what state it is for me (spec 051). The server says each state. */
export function ApplicationsPanel({ orgId, onChat, onScreen, onPlug }: Props) {
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' })
  const [answers, setAnswers] = useState<Answers>('asking')
  const [query, setQuery] = useState('')
  const [asked, setAsked] = useState(0)

  useEffect(() => {
    let isCurrent = true
    getApplications(orgId).then(
      (found) => isCurrent && setLoaded({ status: 'ready', found }),
      (error: unknown) =>
        isCurrent && setLoaded({ status: 'error', message: errorMessage(error) }),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId, asked])

  const offersPublic =
    loaded.status === 'ready' &&
    loaded.found.applications.some(({ key, state }) => key === 'public_data' && state === 'ready')
  useEffect(() => {
    if (!offersPublic) return
    let isCurrent = true
    getPublicDataStatus(orgId).then(
      (status) => isCurrent && setAnswers(status.answers ? 'yes' : 'no'),
      () => isCurrent && setAnswers('no'),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId, offersPublic, asked])

  const reload = useCallback(() => {
    setAnswers('asking')
    setAsked((n) => n + 1)
  }, [])

  if (loaded.status === 'loading') {
    return (
      <p role="status" className="text-muted">
        Chargement…
      </p>
    )
  }
  if (loaded.status === 'error') {
    return (
      <div className="space-y-3">
        <p role="alert" className="text-danger">
          {loaded.message}
        </p>
        <button type="button" onClick={reload} className={BUTTON}>
          Réessayer
        </button>
      </div>
    )
  }
  const { applications, keyed, planned } = loaded.found
  const plugged = keyed?.filter(({ name }) => isNamed(query, name)) ?? []
  const shown = applications.filter((one) => isAbout(query, one))
  return (
    <div className="space-y-5">
      <h2 className="sr-only">Applications</h2>
      <input
        type="search"
        aria-label="Rechercher une application"
        placeholder="Facture, courriel, données publiques…"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        className={`${FIELD} max-w-md`}
      />
      <p role="status" className={shown.length + plugged.length === 0 ? 'text-muted' : 'sr-only'}>
        {shown.length + plugged.length === 0
          ? 'Aucune application ne correspond.'
          : query.trim() !== '' &&
            `${shown.length + plugged.length} ${shown.length + plugged.length > 1 ? 'applications' : 'application'}`}
      </p>
      {shown.length > 0 && (
        <ul aria-label="Applications" className="grid gap-3 split:grid-cols-2">
          {shown.map((one) => (
            <Card
              key={one.server_id ?? one.source_id ?? one.key}
              application={one}
              answers={one.key === 'public_data' ? answers : 'yes'}
              onReload={reload}
              onChat={onChat}
              onScreen={onScreen}
            />
          ))}
        </ul>
      )}
      {plugged.length > 0 && (
        <Keyed applications={plugged} onPlug={onPlug} onManage={() => onScreen('tool_servers')} />
      )}
      {planned !== null && planned.length > 0 && <Planned applications={planned} />}
    </div>
  )
}

function Card({
  application,
  answers,
  onReload,
  onChat,
  onScreen,
}: {
  application: Application
  answers: Answers
  onReload: () => void
  onChat: Props['onChat']
  onScreen: Props['onScreen']
}) {
  const { key, state, account, fix } = application
  const { name, publisher, icon, use, rights } = wordsOf(application)
  const isReady = state === 'ready'
  return (
    <li className="flex flex-col gap-2.5 rounded-xl border border-line p-4">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-control">
          <Icon name={icon} className="size-5" />
        </span>
        <div className="min-w-0 flex-1 leading-snug wrap-anywhere">
          <h3 className="font-semibold">{name}</h3>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1">
            {publisher !== '' && <p className="text-sm text-muted">{publisher}</p>}
            <State state={state} answers={answers} isMine={fix !== null} />
          </div>
        </div>
      </div>
      <p className="text-[0.9375rem] text-pretty">{use}</p>
      {account !== null && (
        <p className="text-sm break-all text-muted">{`Compte : ${account}`}</p>
      )}
      <details className="text-sm text-muted">
        <summary className="relative w-fit cursor-pointer py-1 underline pointer-coarse:py-3">
          Droits demandés
          <span className="sr-only"> : {name}</span>
        </summary>
        <p className="text-pretty">{rights}</p>
      </details>
      <div className="mt-auto flex flex-wrap items-center gap-2 empty:hidden">
        {isReady && answers === 'no' && (
          <button type="button" onClick={onReload} className={SMALL_BUTTON}>
            Réessayer
            <span className="sr-only"> : {name}</span>
          </button>
        )}
        {isReady && answers !== 'no' && (
          <UseIt application={application} name={name} onChat={onChat} onScreen={onScreen} />
        )}
        {(state === 'to_connect' || state === 'reconnect') && (
          <Connect application={key} name={name} state={state} onReload={onReload} onScreen={onScreen} />
        )}
        {isReady && account !== null && (
          <button type="button" onClick={() => onScreen('drive')} className={QUIET_BUTTON}>
            Gérer
            <span className="sr-only"> : {name}</span>
          </button>
        )}
        {fix === 'organization' && (
          <button type="button" onClick={() => onScreen('organization')} className={SMALL_BUTTON}>
            Activer dans Organisation
            <span className="sr-only"> : {name}</span>
          </button>
        )}
        {fix === 'databases' && (
          <button type="button" onClick={() => onScreen('data_sources')} className={SMALL_BUTTON}>
            Ajouter une base
            <span className="sr-only"> : {name}</span>
          </button>
        )}
        {fix === 'operator' && (
          <p className="text-sm text-muted">À activer dans la configuration de l'installation.</p>
        )}
      </div>
    </li>
  )
}

/** `isMine`: the person may settle what is missing. */
function State({
  state,
  answers,
  isMine,
}: {
  state: Application['state']
  answers: Answers
  isMine: boolean
}) {
  const [text, tone] =
    state === 'to_connect'
      ? ['À connecter', '']
      : state === 'reconnect'
        ? ['À reconnecter', 'text-warn']
        : state === 'ask_admin'
          ? [isMine ? 'À activer' : 'À activer par un administrateur', 'text-muted']
          : answers === 'asking'
            ? ['Vérification…', 'text-muted']
            : answers === 'no'
              ? ['Ne répond pas', 'text-danger']
              : ['Prêt', 'text-ok']
  return <p className={`${BADGE} ${tone}`}>{text}</p>
}

/** Where each one is used; the words say what happens (FR-2: no card without an effect). */
const USES: Readonly<
  Record<Exclude<ApplicationKey, 'files'>, { label: string; go: Wish | ForgeScreen }>
> = {
  result_files: { label: 'Demander un document', go: {} },
  public_data: { label: 'Chercher des données', go: { picking: { what: 'public' } } },
  web: { label: 'Poser une question', go: {} },
  google_drive: { label: 'Choisir un fichier', go: { picking: { what: 'drive' } } },
  google_docs: { label: 'Demander un document', go: {} },
  gmail: { label: 'Poser une question', go: {} },
  google_calendar: { label: 'Poser une question', go: {} },
  gmail_send: { label: 'Préparer un courriel', go: {} },
  browser: { label: 'Relier un navigateur', go: 'browsers' },
  postgresql: { label: 'Choisir des données', go: { picking: { what: 'company' } } },
  supabase: { label: 'Choisir des données', go: { picking: { what: 'company' } } },
  tool_server: { label: 'Utiliser', go: { servers: true } },
}

function UseIt({
  application: { key, source_id },
  name,
  onChat,
  onScreen,
}: {
  application: Application
  name: string
  onChat: Props['onChat']
  onScreen: Props['onScreen']
}) {
  if (key === 'files') {
    return (
      <label
        className={`${SMALL_BUTTON} relative has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink`}
      >
        Choisir un fichier
        <input
          type="file"
          multiple
          accept={ACCEPT_ATTRIBUTE}
          className="sr-only"
          onChange={(e) => {
            const chosen = Array.from(e.currentTarget.files ?? [])
            if (chosen.length > 0) onChat({ files: chosen })
          }}
        />
      </label>
    )
  }
  const { label } = USES[key]
  const go = source_id === null ? USES[key].go : { picking: { what: 'company', sourceId: source_id } as const }
  return (
    <button
      type="button"
      onClick={() => (typeof go === 'string' ? onScreen(go) : onChat(go))}
      className={SMALL_BUTTON}
    >
      {label}
      <span className="sr-only"> : {name}</span>
    </button>
  )
}

const AUTHORIZED: Readonly<
  Partial<Record<ApplicationKey, { kind: GoogleAuthorization; url: string }>>
> = {
  google_drive: { kind: 'drive', url: DRIVE_AUTHORIZE_URL },
  google_docs: { kind: 'export', url: DRIVE_EXPORT_AUTHORIZE_URL },
  gmail: { kind: 'mail', url: AUTHORIZATIONS.mail.authorizeUrl },
  google_calendar: { kind: 'calendar', url: AUTHORIZATIONS.calendar.authorizeUrl },
  gmail_send: { kind: 'mail_sending', url: AUTHORIZATIONS.mail_sending.authorizeUrl },
}

interface ConnectProps {
  application: ApplicationKey
  name: string
  state: 'to_connect' | 'reconnect'
  onReload: () => void
  onScreen: Props['onScreen']
}

/** At Google, in a window apart. */
function Connect(props: ConnectProps) {
  const authorized = AUTHORIZED[props.application]
  if (authorized !== undefined) return <Authorize {...props} {...authorized} />
  return (
    <ConnectButton {...props} onClick={() => props.onScreen('drive')} disabled={false} />
  )
}

function ConnectButton({
  name,
  state,
  onClick,
  disabled,
}: Pick<ConnectProps, 'name' | 'state'> & { onClick: () => void; disabled: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} className={SMALL_BUTTON}>
      {state === 'reconnect' ? 'Reconnecter' : 'Connecter'}
      <span className="sr-only"> : {name}</span>
    </button>
  )
}

export function Authorize({
  kind,
  url,
  onReload,
  ...button
}: Pick<ConnectProps, 'name' | 'state' | 'onReload'> & {
  kind: GoogleAuthorization
  url: string
}) {
  const { state, start, cancel } = useGoogleAuthorization(kind, onReload)
  const isWaiting = state.status === 'waiting' || state.status === 'starting'
  return (
    <>
      <ConnectButton {...button} onClick={() => void start()} disabled={isWaiting} />
      {isWaiting && (
        <button type="button" onClick={cancel} className={QUIET_BUTTON}>
          Annuler
        </button>
      )}
      <Said state={state} url={url} />
    </>
  )
}

function Said({
  state,
  url,
}: {
  state: ReturnType<typeof useGoogleAuthorization>['state']
  url: string
}): ReactNode {
  switch (state.status) {
    case 'waiting':
      return (
        <p role="status" className="basis-full text-sm">
          Autorisation en attente.{' '}
          {state.blocked && (
            <a href={url} target="_blank" rel="noreferrer" className="underline">
              Ouvrir Google
            </a>
          )}
        </p>
      )
    case 'expired':
      return (
        <p role="alert" className="basis-full text-sm text-warn">
          L'autorisation n'a pas été donnée à temps.
        </p>
      )
    case 'failed':
      return (
        <p role="alert" className="basis-full text-sm text-danger">
          {messageFor(state.code)}
        </p>
      )
    default:
      return null
  }
}

/** Spec 055: administrators only. The key is made at the publisher, then given in the form. */
function Keyed({
  applications,
  onPlug,
  onManage,
}: {
  applications: readonly KeyedApplication[]
  onPlug: Props['onPlug']
  onManage: () => void
}) {
  return (
    <section aria-labelledby="keyed-title" className="border-t border-line pt-4">
      <h3 id="keyed-title" className="font-semibold">
        À brancher avec une clé
      </h3>
      <ul aria-labelledby="keyed-title" className="mt-1 grid gap-x-8 split:grid-cols-2">
        {applications.map((one) => {
          const { name, host, guide, state } = one
          return (
            <li
              key={name}
              className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-line py-2.5"
            >
              <div className="min-w-0 leading-snug">
                <p className="flex flex-wrap items-center gap-2 font-medium">
                  {name}
                  {state !== null && state !== 'discovered' && state !== 'verified' && (
                    <ServerState state={state} />
                  )}
                </p>
                <a
                  href={guide}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-block py-1 text-sm underline pointer-coarse:py-3"
                >
                  Créer la clé<span className="sr-only"> : {name}</span>
                </a>
              </div>
              {state === 'discovered' ? (
                <p className="min-w-0 text-sm wrap-anywhere text-muted">{`Hôte à permettre : ${host}`}</p>
              ) : state === null || state === 'verified' ? (
                <button type="button" onClick={() => onPlug(one)} className={SMALL_BUTTON}>
                  Brancher<span className="sr-only"> : {name}</span>
                </button>
              ) : (
                <button type="button" onClick={onManage} className={SMALL_BUTTON}>
                  Gérer<span className="sr-only"> : {name}</span>
                </button>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

const REASONS = Object.keys(REASON_LABELS) as PlannedReason[]

/** FR-5: administrators only, apart, and nothing to press: none of these works in Forge. */
function Planned({ applications }: { applications: readonly PlannedApplication[] }) {
  const families = [...new Set(applications.map(({ family }) => family))]
  return (
    <details className="border-t border-line pt-4">
      <summary className="w-fit cursor-pointer py-1 font-semibold pointer-coarse:py-3">
        {`À l'étude (${applications.length})`}
      </summary>
      <dl className="mt-3 grid gap-4 split:grid-cols-2">
        {families.map((family) => (
          <div key={family}>
            <dt className="font-medium">{FAMILY_LABELS[family]}</dt>
            {REASONS.map((reason) => {
              const names = applications
                .filter((one) => one.family === family && one.reason === reason)
                .map(({ name }) => name)
              return (
                names.length > 0 && (
                  <dd key={reason} className="text-sm text-pretty">
                    {names.join(', ')} <span className="text-muted">· {REASON_LABELS[reason]}</span>
                  </dd>
                )
              )
            })}
          </div>
        ))}
      </dl>
    </details>
  )
}
