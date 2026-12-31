import { useEffect, useRef, useState } from 'react'
import type { ToolServerAdmin, ToolServerInput, ToolServerLevel } from '../../lib/api'
import { BUTTON, FIELD, MAIN_BUTTON } from '../agents/styles'

const LABEL = 'block text-sm font-semibold'
const INPUT = `${FIELD} mt-1 text-base font-normal`

/** What is already known of a new server: its address is not typed again. */
export interface ServerStart {
  name: string
  /** null: each organization has its own, whose shape is `example`. */
  url: string | null
  example?: string | null
  /** How to make the key, at the publisher; the key is then needed (spec 055). */
  guide?: string
  /** Its name in the registry (spec 054). */
  registryName?: string
}

export function ToolServerForm({ server, start, busy, onSave, onCancel }: {
  server?: ToolServerAdmin
  start?: ServerStart
  busy: boolean
  onSave: (value: ToolServerInput) => Promise<boolean>
  onCancel: () => void
}) {
  const first = useRef<HTMLInputElement>(null)
  const [name, setName] = useState(server?.name ?? start?.name.slice(0, 80) ?? '')
  const [url, setUrl] = useState(server?.url ?? start?.url ?? '')
  const [level, setLevel] = useState<ToolServerLevel | ''>(server?.level ?? '')
  const [secret, setSecret] = useState('')
  const needsKey = start?.guide !== undefined
  useEffect(() => first.current?.focus(), [])
  return (
    <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={(e) => {
      e.preventDefault()
      if (level && name.trim() && url.trim() && (!needsKey || secret)) {
        void onSave({
          name: name.trim(), url: url.trim(), level,
          ...(secret ? { secret } : {}), ...(start?.registryName ? { registry_name: start.registryName } : {}),
        }).then((ok) => { if (ok) setSecret('') })
      }
    }}>
      <label className={LABEL}>Nom<input ref={first} autoComplete="off" className={INPUT} required maxLength={80}
        value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className={LABEL}>Adresse HTTPS<input className={INPUT} required type="url" readOnly={typeof start?.url === 'string'}
        placeholder={start?.example ?? undefined}
        value={url} onChange={(e) => setUrl(e.target.value)} /></label>
      <label className={LABEL}>Niveau<select className={INPUT} required value={level}
        onChange={(e) => setLevel(e.target.value as ToolServerLevel | '')}>
        <option value="">Choisir un niveau</option>
        <option value="standard">Standard</option><option value="confidential">Confidentiel</option>
      </select></label>
      {!server && <><label className={LABEL}>{needsKey ? 'Clé' : 'Secret partagé'}<input className={INPUT} type="password" required={needsKey}
        autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)} /></label>
        {start?.guide !== undefined && <a href={start.guide} target="_blank" rel="noreferrer"
          className="inline-block text-sm underline pointer-coarse:py-3">Créer la clé</a>}
        <p className="text-sm text-muted">Toutes les personnes qui utilisent ce serveur agissent avec les droits de {needsKey ? 'cette clé' : 'ce secret'}.</p></>}
      <div className="flex flex-wrap gap-2">
        <button className={MAIN_BUTTON} disabled={busy || !level || !name.trim() || !url.trim() || (needsKey && !secret)}>{busy ? 'Essai du serveur…' : 'Enregistrer'}</button>
        <button type="button" className={BUTTON} disabled={busy} onClick={onCancel}>Annuler</button>
      </div>
    </form>
  )
}
