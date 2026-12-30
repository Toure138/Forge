import { type FormEvent, useId, useRef, useState } from 'react'
import { errorMessage } from '../../lib/errors'
import { BUTTON, FIELD } from '../agents/styles'
import type { SiteWords } from './siteWords'

interface Props {
  /** Null until read. */
  sites: readonly string[] | null
  /** Why the list could not be read. */
  unread?: string | null
  words: SiteWords
  /** Records the whole list, and shows the one that the server kept: what is typed comes back as
   * the site it means. */
  save: (next: string[]) => Promise<void>
}

/** A list of sites that an organization keeps, for its copilot (spec 042) or for the web (037). */
export function SiteList({ sites, unread = null, words, save }: Props) {
  const [typed, setTyped] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const busy = useRef(false)
  const field = useRef<HTMLInputElement>(null)
  const id = useId()

  const record = async (next: string[], said: string) => {
    if (busy.current) return
    busy.current = true
    setError(null)
    setMessage(null)
    try {
      await save(next)
      setMessage(said)
      setTyped('')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      busy.current = false
      field.current?.focus()
    }
  }
  const add = (e: FormEvent) => {
    e.preventDefault()
    if (sites !== null && typed.trim() !== '') void record([...sites, typed.trim()], words.added)
  }
  const wrong = error ?? unread

  return (
    <div className="space-y-2 pt-2">
      <form noValidate onSubmit={add} className="space-y-2">
        <label htmlFor={id} className="block text-sm font-medium">
          {words.label}
        </label>
        <div className="flex flex-wrap gap-2">
          <input
            ref={field}
            id={id}
            value={typed}
            maxLength={253}
            autoComplete="off"
            placeholder="exemple.com"
            onChange={(e) => setTyped(e.target.value)}
            className={`${FIELD} max-w-sm`}
          />
          <button type="submit" disabled={sites === null || typed.trim() === ''} className={BUTTON}>
            {words.add}
          </button>
        </div>
      </form>
      {wrong !== null && (
        <p role="alert" className="text-sm text-danger">
          {wrong}
        </p>
      )}
      <p role="status" className="text-sm text-ok empty:hidden">
        {message}
      </p>
      {sites !== null && sites.length > 0 && (
        <ul aria-label={words.list} className="max-w-sm divide-y divide-line text-sm">
          {sites.map((site) => (
            <li key={site} className="flex items-center justify-between gap-2 py-1.5">
              <span className="min-w-0 break-all">{site}</span>
              <button
                type="button"
                aria-label={`${words.remove} ${site}`}
                onClick={() =>
                  void record(
                    sites.filter((other) => other !== site),
                    words.removed,
                  )
                }
                className={BUTTON}
              >
                {words.remove}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
