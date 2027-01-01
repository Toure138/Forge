import { type FormEvent, useEffect, useRef, useState } from 'react'
import { type DiscoveredServer, discoverToolServers } from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { FIELD, MAIN_BUTTON, QUIET_BUTTON } from '../agents/styles'
import { type Asked, PickDialog, Shown, StepTitle } from '../applications/PickDialog'
import { Icon } from '../layout/Icon'
import { Fact, State } from './RegistryCatalogue'
import { nextStep } from './serverWords'

/**
 * The tools that do what the person describes, asked of Hugging Face (spec 062). Nothing is sent
 * before « Chercher ». To see one adds nothing. Its texts come from its publisher: text only.
 */
export function DiscoveryCatalogue({ orgId, onAdd, onClose }: {
  orgId: string
  /** To the form of a server, whose level is given there. */
  onAdd: (server: DiscoveredServer) => void
  onClose: () => void
}) {
  const field = useRef<HTMLInputElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const running = useRef<AbortController | null>(null)
  const [words, setWords] = useState('')
  const [asked, setAsked] = useState<Asked<DiscoveredServer[]> | null>(null)
  const [one, setOne] = useState<DiscoveredServer | null>(null)
  const isOnSheet = one !== null

  useEffect(() => () => running.current?.abort(), [])
  useEffect(() => {
    if (isOnSheet) title.current?.focus()
    else field.current?.focus()
  }, [isOnSheet])

  const search = () => {
    const wanted = words.trim()
    if (wanted.length < 2) return
    running.current?.abort()
    const controller = new AbortController()
    running.current = controller
    setAsked({ status: 'asking' })
    discoverToolServers(orgId, wanted, controller.signal).then(
      ({ servers }) =>
        !controller.signal.aborted && setAsked({ status: 'found', found: servers }),
      (error: unknown) =>
        !controller.signal.aborted &&
        setAsked({ status: 'refused', message: errorMessage(error) }),
    )
  }
  const onSearch = (e: FormEvent) => {
    e.preventDefault()
    search()
  }

  return (
    <PickDialog
      label="Hugging Face"
      onClose={onClose}
      footer={
        one !== null && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="min-w-0 flex-1 text-sm text-pretty">{nextStep(one)}</p>
            {one.state === 'verified' && (
              <button type="button" onClick={() => onAdd(one)} className={MAIN_BUTTON}>
                Ajouter
              </button>
            )}
          </div>
        )
      }
    >
      {one !== null ? (
        <div className="space-y-4">
          <button type="button" onClick={() => setOne(null)} className={`${QUIET_BUTTON} -ml-2`}>
            <Icon name="back" />
            Outils
          </button>
          <StepTitle titleRef={title} text={one.title} detail={one.name} />
          <State state={one.state} />
          {one.description !== '' && <p className="wrap-anywhere">{one.description}</p>}
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
            <Fact name="Éditeur" value={one.name.split('/')[0] ?? ''} />
            <Fact name="Adresse" value={one.url} />
          </dl>
        </div>
      ) : (
        <div className="space-y-4">
          <form onSubmit={onSearch} className="flex gap-2">
            <input
              ref={field}
              type="search"
              autoComplete="off"
              maxLength={200}
              aria-label="Demander à Hugging Face"
              placeholder="Par exemple, traduire un texte"
              value={words}
              onChange={(e) => setWords(e.target.value)}
              className={FIELD}
            />
            <button type="submit" disabled={words.trim().length < 2} className={MAIN_BUTTON}>
              Chercher
            </button>
          </form>
          {asked !== null && (
            <Shown waiting="Recherche…" asked={asked} onRetry={search}>
              {(found) =>
                found.length === 0 ? (
                  <p role="status" className="text-muted">
                    Aucun outil trouvé.
                  </p>
                ) : (
                  <ul aria-label="Outils trouvés" className="divide-y divide-line">
                    {found.map((server) => (
                      <li key={server.url}>
                        <button
                          type="button"
                          onClick={() => setOne(server)}
                          className="flex min-h-14 w-full cursor-pointer items-start justify-between gap-3 rounded-lg px-2 py-2.5 text-left hover:bg-control"
                        >
                          <span className="min-w-0 leading-snug wrap-anywhere">
                            <span className="block font-medium">{server.title}</span>
                            <span className="block text-sm text-muted">{server.description}</span>
                          </span>
                          <State state={server.state} />
                        </button>
                      </li>
                    ))}
                  </ul>
                )
              }
            </Shown>
          )}
        </div>
      )}
    </PickDialog>
  )
}
