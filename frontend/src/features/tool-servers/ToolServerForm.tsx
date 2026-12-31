import { useEffect, useRef, useState } from 'react'
import type { RegistryServer, ToolServerAdmin, ToolServerInput, ToolServerLevel } from '../../lib/api'
import { BUTTON, FIELD, MAIN_BUTTON } from '../agents/styles'

const LABEL = 'block text-sm font-semibold'
const INPUT = `${FIELD} mt-1 text-base font-normal`

export function ToolServerForm({ server, found, busy, onSave, onCancel }: {
  server?: ToolServerAdmin
  /** Chosen in the registry (spec 054): its address is not typed again. */
  found?: RegistryServer
  busy: boolean
  onSave: (value: ToolServerInput) => Promise<boolean>
  onCancel: () => void
}) {
  const first = useRef<HTMLInputElement>(null)
  const [name, setName] = useState(server?.name ?? found?.title.slice(0, 80) ?? '')
  const [url, setUrl] = useState(server?.url ?? found?.url ?? '')
  const [level, setLevel] = useState<ToolServerLevel | ''>(server?.level ?? '')
  const [secret, setSecret] = useState('')
  useEffect(() => first.current?.focus(), [])
  return (
    <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={(e) => {
      e.preventDefault()
      if (level && name.trim() && url.trim()) {
        void onSave({
          name: name.trim(), url: url.trim(), level,
          ...(secret ? { secret } : {}), ...(found ? { registry_name: found.name } : {}),
        }).then((ok) => { if (ok) setSecret('') })
      }
    }}>
      <label className={LABEL}>Nom<input ref={first} autoComplete="off" className={INPUT} required maxLength={80}
        value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className={LABEL}>Adresse HTTPS<input className={INPUT} required type="url" readOnly={found !== undefined}
        value={url} onChange={(e) => setUrl(e.target.value)} /></label>
      <label className={LABEL}>Niveau<select className={INPUT} required value={level}
        onChange={(e) => setLevel(e.target.value as ToolServerLevel | '')}>
        <option value="">Choisir un niveau</option>
        <option value="standard">Standard</option><option value="confidential">Confidentiel</option>
      </select></label>
      {!server && <><label className={LABEL}>Secret partagé<input className={INPUT} type="password"
        autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)} /></label>
        <p className="text-sm text-muted">Ce secret sert à toutes les personnes de votre organisation qui utilisent ce serveur.</p></>}
      <div className="flex flex-wrap gap-2">
        <button className={MAIN_BUTTON} disabled={busy || !level || !name.trim() || !url.trim()}>{busy ? 'Essai du serveur…' : 'Enregistrer'}</button>
        <button type="button" className={BUTTON} disabled={busy} onClick={onCancel}>Annuler</button>
      </div>
    </form>
  )
}
