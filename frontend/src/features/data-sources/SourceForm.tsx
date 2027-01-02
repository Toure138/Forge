import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from 'react'
import {
  type AttachmentLevel,
  type DataAudience,
  type DataConnection,
  type DataSourceAdmin,
  type DataSourceKind,
  type DataSourceUpdate,
  type Member,
  listMembers,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { LEVEL_LABELS } from '../../lib/knowledgeBases'
import { BUTTON, FIELD, MAIN_BUTTON } from '../agents/styles'
import { SOURCE_NAMES } from '../applications/originWords'
import { connectionAddressOf } from './connectionAddress'
import { AUDIENCE_LABELS } from './sourceWords'

const LABEL = 'mb-1.5 block font-semibold'
const LEGEND = 'mb-1 font-semibold'
const LEVELS: readonly AttachmentLevel[] = ['standard', 'confidential']

interface Props {
  orgId: string
  source?: DataSourceAdmin
  /** The connection goes whole, with its password (FR-5); the rest changes without it. */
  parts: readonly ('connection' | 'settings')[]
  hosts: readonly string[]
  submit: string
  /** False when it opens by itself: the focus stays where it was. */
  takesFocus?: boolean
  /** Null when there is nothing to go back to. */
  onCancel: (() => void) | null
  /** Throws what the server refuses; only the parts asked for are filled in. */
  onSave: (given: { connection: DataConnection; settings: DataSourceUpdate }) => Promise<void>
}

export function SourceForm({ orgId, source, parts, hosts, submit, takesFocus = true, onCancel, onSave }: Props) {
  const [kind, setKind] = useState<DataSourceKind>(source?.kind ?? 'postgresql')
  const known = source === undefined ? '' : `${source.host}:${source.port}`
  const [host, setHost] = useState(hosts.includes(known) ? known : hosts.length === 1 ? hosts[0] : '')
  const [database, setDatabase] = useState(source?.database ?? '')
  const [username, setUsername] = useState(source?.username ?? '')
  const [password, setPassword] = useState('')
  const [certificate, setCertificate] = useState('')
  const [name, setName] = useState(source?.name ?? '')
  const [level, setLevel] = useState<AttachmentLevel | null>(source?.level ?? null)
  const [audience, setAudience] = useState<DataAudience>(source?.audience ?? 'admins')
  const [people, setPeople] = useState<readonly string[]>(source?.people ?? [])
  const [pasted, setPasted] = useState('')
  const [pasteError, setPasteError] = useState<string | null>(null)
  const [isSaving, setIsSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const isThere = useRef(true)
  const id = useId()
  useEffect(() => {
    isThere.current = true
    return () => {
      isThere.current = false
    }
  }, [])

  /** All at once. The text has the password: it leaves the screen as soon as it is read. */
  const paste = (text: string) => {
    const found = connectionAddressOf(text)
    if (found === null) {
      setPasted(text)
      setPasteError(
        text.trim() === '' ? null : 'Elle commence par postgresql:// et contient utilisateur, mot de passe et base.',
      )
      return
    }
    const isAllowed = hosts.includes(found.host)
    setPasted('')
    setPasteError(
      isAllowed ? null : `${found.host} n'est pas permise : l'exploitant l'ajoute dans DATA_SOURCE_HOSTS.`,
    )
    setKind(found.kind)
    setHost(isAllowed ? found.host : '')
    setDatabase(found.database)
    setUsername(found.username)
    setPassword(found.password)
    // A name that the person typed stays.
    if (name === '' || name === database) setName(found.database.slice(0, 80))
  }

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (isSaving) return
    const cut = host.lastIndexOf(':')
    setIsSaving(true)
    setError(null)
    try {
      await onSave({
        connection: {
          kind,
          host: host.slice(0, cut),
          port: Number(host.slice(cut + 1)),
          database: database.trim(),
          username: username.trim(),
          password,
          certificate: certificate.trim() === '' ? null : certificate.trim(),
        },
        settings: {
          name: name.trim(),
          level: level ?? 'confidential', // the form asks for it before it can be sent
          audience,
          people: audience === 'chosen' ? [...people] : [],
        },
      })
    } catch (err) {
      if (isThere.current) setError(errorMessage(err))
    }
    if (isThere.current) setIsSaving(false)
  }

  const isWhole = parts.length > 1
  return (
    <form
      onSubmit={(e) => void save(e)}
      aria-label={isWhole ? 'Ajouter une base' : 'Modifier la base'}
      className={`space-y-4 ${isWhole ? 'rounded-xl border border-line p-4' : 'border-t border-line pt-4'}`}
    >
      {parts.includes('connection') && (
        <>
          <div>
            <label htmlFor={`${id}-paste`} className={LABEL}>
              Coller l'adresse de connexion <span className="font-normal text-muted">(facultatif)</span>
            </label>
            <input
              id={`${id}-paste`}
              type="text"
              autoFocus={takesFocus}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              placeholder="postgresql://utilisateur:motdepasse@adresse:5432/base"
              value={pasted}
              onChange={(e) => paste(e.target.value)}
              aria-describedby={pasteError === null ? undefined : `${id}-paste-error`}
              className={FIELD}
            />
            <p
              id={`${id}-paste-error`}
              role="status"
              className={pasteError === null ? 'sr-only' : 'mt-1 text-sm wrap-anywhere text-warn'}
            >
              {pasteError}
            </p>
          </div>
          <Options
            legend="Service"
            name={`${id}-kind`}
            value={kind}
            options={Object.entries(SOURCE_NAMES) as [DataSourceKind, string][]}
            onChange={setKind}
          />
          <div className="grid gap-4 split:grid-cols-2">
            <div className="split:col-span-2">
              <label htmlFor={`${id}-host`} className={LABEL}>
                Adresse
              </label>
              <select
                id={`${id}-host`}
                required
                value={host}
                onChange={(e) => setHost(e.target.value)}
                className={`${FIELD} min-h-11`}
              >
                {!hosts.includes(host) && <option value="">Choisir une adresse</option>}
                {hosts.map((one) => (
                  <option key={one}>{one}</option>
                ))}
              </select>
            </div>
            <Text label="Nom de la base" value={database} onChange={setDatabase} />
            <Text label="Utilisateur" value={username} onChange={setUsername} />
            <Text label="Mot de passe" type="password" maxLength={1000} value={password} onChange={setPassword} />
          </div>
          <details open={kind === 'supabase' || source?.has_certificate}>
            <summary className="w-fit cursor-pointer py-1 text-sm underline pointer-coarse:py-3">
              Certificat du serveur
            </summary>
            <textarea
              aria-label="Certificat du serveur"
              rows={4}
              maxLength={20_000}
              spellCheck={false}
              placeholder="-----BEGIN CERTIFICATE-----"
              value={certificate}
              onChange={(e) => setCertificate(e.target.value)}
              className={`${FIELD} mt-1 font-mono text-sm`}
            />
            {source?.has_certificate === true && (
              <p className="text-sm text-warn">Vide : le certificat enregistré est retiré.</p>
            )}
          </details>
        </>
      )}
      {parts.includes('settings') && (
        <>
          <Text label="Nom affiché" maxLength={80} value={name} onChange={setName} />
          <Options
            legend="Niveau"
            name={`${id}-level`}
            value={level}
            options={LEVELS.map((one) => [one, LEVEL_LABELS[one]])}
            onChange={setLevel}
          />
          <Options
            legend="Qui peut l'utiliser"
            name={`${id}-audience`}
            value={audience}
            options={Object.entries(AUDIENCE_LABELS) as [DataAudience, string][]}
            onChange={setAudience}
          />
          {audience === 'chosen' && <People orgId={orgId} chosen={people} onChange={setPeople} />}
        </>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-pretty text-danger">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" aria-disabled={isSaving} className={`${MAIN_BUTTON} aria-disabled:opacity-60`}>
          {submit}
        </button>
        {onCancel !== null && (
          <button type="button" onClick={onCancel} className={BUTTON}>
            Annuler
          </button>
        )}
        <p role="status" className="text-sm text-muted">
          {isSaving && (parts.includes('connection') ? 'Essai de la connexion…' : 'Enregistrement…')}
        </p>
      </div>
    </form>
  )
}

function Text({
  label,
  value,
  type = 'text',
  maxLength = 63,
  onChange,
}: {
  label: string
  value: string
  type?: 'text' | 'password'
  maxLength?: number
  onChange: (value: string) => void
}) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <input
        id={id}
        type={type}
        required
        autoComplete={type === 'password' ? 'new-password' : 'off'}
        autoCapitalize="none"
        spellCheck={false}
        maxLength={maxLength}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={FIELD}
      />
    </div>
  )
}

function Options<Value extends string>({
  legend,
  name,
  value,
  options,
  onChange,
}: {
  legend: ReactNode
  name: string
  /** Null: nothing is chosen in place of the person. */
  value: Value | null
  options: readonly (readonly [Value, string])[]
  onChange: (value: Value) => void
}) {
  return (
    <fieldset>
      <legend className={LEGEND}>{legend}</legend>
      <div className="flex flex-wrap gap-x-5">
        {options.map(([key, label]) => (
          <label key={key} className="flex min-h-11 cursor-pointer items-center gap-2 wide:pointer-fine:min-h-9">
            <input
              type="radio"
              name={name}
              required
              checked={value === key}
              onChange={() => onChange(key)}
              className="size-4"
            />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

/** The names of the members: React text only. */
function People({
  orgId,
  chosen,
  onChange,
}: {
  orgId: string
  chosen: readonly string[]
  onChange: (next: readonly string[]) => void
}) {
  const [members, setMembers] = useState<Member[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let isCurrent = true
    listMembers(orgId).then(
      (found) => {
        // A guest has no file, thus no data either.
        if (isCurrent) setMembers(found.filter(({ role }) => role !== 'guest'))
      },
      (err: unknown) => isCurrent && setError(errorMessage(err)),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId])
  if (error !== null) {
    return (
      <p role="alert" className="text-sm text-danger">
        {error}
      </p>
    )
  }
  if (members === null) return <p className="text-sm text-muted">Chargement des membres…</p>
  return (
    <fieldset className="max-h-60 overflow-y-auto rounded-lg border border-line px-3 py-2">
      <legend className="sr-only">Personnes choisies</legend>
      {members.map(({ user_id, name, email }) => (
        <label key={user_id} className="flex min-h-11 cursor-pointer items-center gap-2.5 leading-snug wide:pointer-fine:min-h-9">
          <input
            type="checkbox"
            checked={chosen.includes(user_id)}
            onChange={(e) =>
              onChange(e.target.checked ? [...chosen, user_id] : chosen.filter((one) => one !== user_id))
            }
            className="size-4 shrink-0"
          />
          <span className="min-w-0 wrap-anywhere">
            {name} <span className="text-sm text-muted">{email}</span>
          </span>
        </label>
      ))}
    </fieldset>
  )
}
