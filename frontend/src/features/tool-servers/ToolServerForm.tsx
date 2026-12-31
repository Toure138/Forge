import { useEffect, useRef, useState } from 'react'
import type { ToolServerAdmin, ToolServerInput, ToolServerLevel, ToolSignIn } from '../../lib/api'
import { BUTTON, FIELD, MAIN_BUTTON } from '../agents/styles'
import { CopyButton } from '../chat/CopyButton'

const LABEL = 'block text-sm font-semibold'
const INPUT = `${FIELD} mt-1 text-base font-normal`

/** What is already known of a new server: its address is not typed again. */
export interface ServerStart {
  name: string
  /** null: each organization has its own, whose shape is `example`. */
  url: string | null
  example?: string | null
  /** What its publisher accepts, the first one proposed; unknown for another server. */
  sign_ins?: readonly ToolSignIn[]
  /** How to make the key, at the publisher; the key is then needed (spec 055). */
  key_guide?: string | null
  /** How to declare an application there; it is then needed for the accounts (spec 056). */
  app_guide?: string | null
  /** Its name in the registry (spec 054). */
  registryName?: string
}

const SIGN_INS: Readonly<Record<ToolSignIn, string>> = {
  person: 'Chacun avec son compte',
  shared: 'Une clé partagée',
}
const EITHER: readonly ToolSignIn[] = ['shared', 'person']

/** `appNeeded`: the publisher has just refused that Forge declares itself. */
export function ToolServerForm({ server, start, busy, redirectUri = null, appNeeded = false, onSave, onCancel }: {
  server?: ToolServerAdmin
  start?: ServerStart
  busy: boolean
  redirectUri?: string | null
  appNeeded?: boolean
  onSave: (value: ToolServerInput) => Promise<boolean>
  onCancel: () => void
}) {
  const first = useRef<HTMLInputElement>(null)
  const [name, setName] = useState(server?.name ?? start?.name.slice(0, 80) ?? '')
  const [url, setUrl] = useState(server?.url ?? start?.url ?? '')
  const [level, setLevel] = useState<ToolServerLevel | ''>(server?.level ?? '')
  const [secret, setSecret] = useState('')
  const offered = start?.sign_ins ?? EITHER
  const [signIn, setSignIn] = useState<ToolSignIn>(offered[0] ?? 'shared')
  const [clientId, setClientId] = useState('')
  const [clientSecret, setClientSecret] = useState('')
  const byPerson = signIn === 'person'
  const needsKey = !byPerson && Boolean(start?.key_guide)
  const needsApp = byPerson && (appNeeded || Boolean(start?.app_guide))
  const isWhole =
    level !== '' && name.trim() !== '' && url.trim() !== '' && (!needsKey || secret !== '') && (!needsApp || clientId.trim() !== '')
  useEffect(() => first.current?.focus(), [])
  return (
    <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={(e) => {
      e.preventDefault()
      if (isWhole) {
        void onSave({
          name: name.trim(), url: url.trim(), level,
          ...(!byPerson && secret ? { secret } : {}),
          ...(byPerson ? { sign_in: signIn } : {}),
          ...(byPerson && clientId.trim() ? { client_id: clientId.trim() } : {}),
          ...(byPerson && clientId.trim() && clientSecret ? { client_secret: clientSecret } : {}),
          ...(start?.registryName ? { registry_name: start.registryName } : {}),
        }).then((ok) => { if (ok) { setSecret(''); setClientSecret('') } })
      }
    }}>
      <label className={LABEL}>Nom<input ref={first} autoComplete="off" className={INPUT} required maxLength={80}
        value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className={LABEL}>Adresse HTTPS<input className={INPUT} required type="url" readOnly={typeof start?.url === 'string' || server?.sign_in === 'person'}
        placeholder={start?.example ?? undefined}
        value={url} onChange={(e) => setUrl(e.target.value)} /></label>
      <label className={LABEL}>Niveau<select className={INPUT} required value={level}
        onChange={(e) => setLevel(e.target.value as ToolServerLevel | '')}>
        <option value="">Choisir un niveau</option>
        <option value="standard">Standard</option><option value="confidential">Confidentiel</option>
      </select></label>
      {!server && offered.length > 1 && <fieldset>
        <legend className={LABEL}>Connexion</legend>
        <div className="mt-1 flex flex-wrap gap-x-5">
          {offered.map((one) => <label key={one} className="flex items-center gap-2 py-1 pointer-coarse:py-3">
            <input type="radio" name="sign-in" className="size-4 accent-ink" checked={signIn === one}
              onChange={() => setSignIn(one)} />{SIGN_INS[one]}</label>)}
        </div>
      </fieldset>}
      {!server && !byPerson && <><label className={LABEL}>{needsKey ? 'Clé' : 'Secret partagé'}<input className={INPUT} type="password" required={needsKey}
        autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)} /></label>
        {start?.key_guide && <Guide href={start.key_guide}>Créer la clé</Guide>}
        <p className="text-sm text-muted">Toutes les personnes qui utilisent ce serveur agissent avec les droits de {needsKey ? 'cette clé' : 'ce secret'}.</p></>}
      {!server && needsApp && <>
        {redirectUri !== null && <div>
          <p className={LABEL}>Adresse de retour à déclarer chez l'éditeur</p>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <code className="text-sm break-all">{redirectUri}</code><CopyButton text={redirectUri} />
          </div>
        </div>}
        {start?.app_guide && <Guide href={start.app_guide}>Déclarer l'application</Guide>}
        <label className={LABEL}>Identifiant de l'application<input className={INPUT} required autoComplete="off" spellCheck={false}
          maxLength={512} value={clientId} onChange={(e) => setClientId(e.target.value)} /></label>
        <label className={LABEL}>Secret de l'application<input className={INPUT} type="password" autoComplete="new-password"
          value={clientSecret} onChange={(e) => setClientSecret(e.target.value)} /></label>
      </>}
      <div className="flex flex-wrap gap-2">
        <button className={MAIN_BUTTON} disabled={busy || !isWhole}>{busy ? 'Un instant…' : 'Enregistrer'}</button>
        <button type="button" className={BUTTON} disabled={busy} onClick={onCancel}>Annuler</button>
      </div>
    </form>
  )
}

function Guide({ href, children }: { href: string; children: string }) {
  return <a href={href} target="_blank" rel="noreferrer"
    className="inline-block text-sm underline pointer-coarse:py-3">{children}</a>
}
