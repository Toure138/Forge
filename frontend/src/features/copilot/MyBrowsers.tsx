import { type FormEvent, useCallback, useEffect, useId, useRef, useState } from 'react'
import {
  type CopilotLink,
  createCopilotLink,
  cutCopilotLink,
  listCopilotLinks,
} from '../../lib/api'
import { askChallenge, giveCode } from '../../lib/copilotExtension'
import { errorMessage } from '../../lib/errors'
import { ConfirmBox } from '../agents/ConfirmBox'
import { BUTTON, DANGER_BUTTON, FIELD, FIELD_LABEL, MAIN_BUTTON } from '../agents/styles'

const NAME_MAX = 60
const DAY = new Intl.DateTimeFormat('fr-FR', { dateStyle: 'long' })

function thisBrowser(): string {
  return /\bEdg\//.test(navigator.userAgent) ? 'Edge' : 'Chrome'
}

/**
 * « Mes navigateurs » (spec 042, FR-16, FR-18): the browsers linked to me, whatever the
 * organization, to link this one and to cut any of them. The link begins here, and only here: the
 * extension gives a challenge, I confirm, and Forge hands it a code that is good once.
 */
export function MyBrowsers() {
  const [links, setLinks] = useState<CopilotLink[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [challenge, setChallenge] = useState<string | null>(null)
  const [cutting, setCutting] = useState<CopilotLink | null>(null)
  const [isBusy, setBusy] = useState(false)
  const busy = useRef(false)
  const heading = useRef<HTMLHeadingElement>(null)

  const load = useCallback(
    () =>
      listCopilotLinks().then(setLinks, (err: unknown) => {
        setError(errorMessage(err))
      }),
    [],
  )
  useEffect(() => {
    void load()
  }, [load])

  /** One action at a time; its error is shown, and what was said before goes. */
  const act = async (action: () => Promise<void>) => {
    if (busy.current) return
    busy.current = true
    setBusy(true)
    setError(null)
    setMessage(null)
    try {
      await action()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      busy.current = false
      setBusy(false)
    }
  }

  const begin = () =>
    act(async () => {
      const given = await askChallenge()
      if (given === null) setError("L'extension Forge n'est pas installée dans ce navigateur.")
      else setChallenge(given)
    })

  const link = (name: string, mayAct: boolean) =>
    act(async () => {
      if (challenge === null) return
      setChallenge(null)
      heading.current?.focus()
      const { code } = await createCopilotLink(name, challenge, mayAct)
      if (await giveCode(code)) setMessage('Navigateur relié.')
      else setError("Le navigateur n'a pas pu être relié. Recommencez.")
      await load()
    })

  const cut = (linked: CopilotLink) =>
    act(async () => {
      setCutting(null)
      heading.current?.focus()
      await cutCopilotLink(linked.id)
      setMessage(`« ${linked.name} » n'est plus relié.`)
      await load()
    })

  return (
    <section className="max-w-2xl space-y-4">
      <h2 ref={heading} tabIndex={-1} className="text-lg font-semibold outline-none">
        Mes navigateurs
      </h2>
      <p role="status" className="text-sm text-ok empty:hidden">
        {message}
      </p>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {links === null && error === null && <p className="text-sm text-muted">Chargement…</p>}
      {links?.length === 0 && <p className="text-muted">Aucun navigateur relié</p>}
      {links !== null && links.length > 0 && (
        <ul className="divide-y divide-line">
          {links.map((linked) => (
            <li key={linked.id} className="space-y-3 py-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium break-words">{linked.name}</p>
                  <p className="text-sm text-muted">
                    Utilisé le {DAY.format(new Date(linked.last_used_at))}
                    {linked.may_act && ' · peut agir sur les pages'}
                  </p>
                </div>
                <button
                  type="button"
                  aria-label={`Couper ${linked.name}`}
                  aria-disabled={isBusy}
                  onClick={() => !isBusy && setCutting(linked)}
                  className={DANGER_BUTTON}
                >
                  Couper
                </button>
              </div>
              {cutting?.id === linked.id && (
                <ConfirmBox
                  title={`Couper « ${linked.name} » ?`}
                  confirmLabel="Couper"
                  cancelLabel="Annuler"
                  onConfirm={() => void cut(linked)}
                  onCancel={() => setCutting(null)}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {challenge === null ? (
        <button
          type="button"
          aria-disabled={isBusy}
          onClick={() => void begin()}
          className={MAIN_BUTTON}
        >
          Relier ce navigateur
        </button>
      ) : (
        <LinkForm onLink={(...given) => void link(...given)} onCancel={() => setChallenge(null)} />
      )}
    </section>
  )
}

/** The person confirms, knowing what this browser will be able to do. */
function LinkForm({
  onLink,
  onCancel,
}: {
  onLink: (name: string, mayAct: boolean) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(thisBrowser)
  const [mayAct, setMayAct] = useState(false)
  const id = useId()
  const field = useRef<HTMLInputElement>(null)
  useEffect(() => {
    field.current?.focus()
    field.current?.select()
  }, [])
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (name.trim() !== '') onLink(name.trim(), mayAct)
  }
  return (
    <form
      onSubmit={submit}
      aria-describedby={`${id}-gives`}
      className="space-y-3 rounded-lg border border-line p-4"
    >
      <label htmlFor={id} className={FIELD_LABEL}>
        Nom de ce navigateur
      </label>
      <input
        ref={field}
        id={id}
        value={name}
        maxLength={NAME_MAX}
        onChange={(e) => setName(e.target.value)}
        className={FIELD}
      />
      <p id={`${id}-gives`} className="text-sm text-muted">
        Il pourra poser des questions et lire vos bases en votre nom.
      </p>
      <label className="flex min-h-11 items-center gap-2 text-sm">
        <input type="checkbox" checked={mayAct} onChange={(e) => setMayAct(e.target.checked)} />
        Il pourra aussi agir sur les pages
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={name.trim() === ''} className={MAIN_BUTTON}>
          Relier
        </button>
        <button type="button" onClick={onCancel} className={BUTTON}>
          Annuler
        </button>
      </div>
    </form>
  )
}
