import { useState } from 'react'
import type { ToolServerAdmin, ToolServerInput, ToolServerLevel } from '../../lib/api'

export const field = 'w-full rounded-lg border border-edge bg-page p-2 text-ink'
export const button = 'min-h-11 rounded-lg border border-edge px-3 py-2 hover:bg-control disabled:opacity-50'
export const primary = 'min-h-11 rounded-lg bg-brand px-3 py-2 text-on-brand disabled:opacity-50'

export function ToolServerForm({ server, busy, onSave, onCancel }: {
  server?: ToolServerAdmin
  busy: boolean
  onSave: (value: ToolServerInput) => Promise<boolean>
  onCancel: () => void
}) {
  const [name, setName] = useState(server?.name ?? '')
  const [url, setUrl] = useState(server?.url ?? '')
  const [level, setLevel] = useState<ToolServerLevel | ''>(server?.level ?? '')
  const [secret, setSecret] = useState('')
  return (
    <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={(e) => {
      e.preventDefault()
      if (level && name.trim() && url.trim()) {
        void onSave({ name: name.trim(), url: url.trim(), level, ...(secret ? { secret } : {}) })
          .then((ok) => { if (ok) setSecret('') })
      }
    }}>
      <label className="block">Nom<input autoComplete="off" className={field} required maxLength={80}
        value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className="block">Adresse HTTPS<input className={field} required type="url"
        value={url} onChange={(e) => setUrl(e.target.value)} /></label>
      <label className="block">Niveau<select className={field} required value={level}
        onChange={(e) => setLevel(e.target.value as ToolServerLevel | '')}>
        <option value="">Choisir un niveau</option>
        <option value="standard">Standard</option><option value="confidential">Confidentiel</option>
      </select></label>
      {!server && <><label className="block">Secret partagé<input className={field} type="password"
        autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)} /></label>
        <p className="text-sm text-muted">Ce secret est partagé par les personnes de votre organisation qui utilisent ce serveur.</p></>}
      <div className="flex flex-wrap gap-2">
        <button className={primary} disabled={busy || !level || !name.trim() || !url.trim()}>Enregistrer</button>
        <button type="button" className={button} disabled={busy} onClick={onCancel}>Annuler</button>
      </div>
    </form>
  )
}
