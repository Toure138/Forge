import { useEffect, useRef, useState } from 'react'
import {
  type WebSetting,
  type WebSettings as Settings,
  getWebSettings,
  setWebSettings,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { MoreAbout } from '../layout/MoreAbout'
import { SiteList } from '../organizations/SiteList'
import { ALLOWED_SITES, FORBIDDEN_SITES } from '../organizations/siteWords'

const LISTS = [
  [false, 'Tous, sauf les sites interdits'],
  [true, 'Seulement les sites permis'],
] as const

/**
 * What the organization allows of the web (spec 037, FR-14), for whoever has `web:manage`. Stopped
 * until allowed; the server records each change, which holds from the next sending.
 */
export function WebSettings({ orgId }: { orgId: string }) {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [isBusy, setBusy] = useState(false)
  const busy = useRef(false)
  /** The list left by a change of its meaning, by `only_listed`: coming back gives it back. */
  const left = useRef(new Map<boolean, string[]>())

  useEffect(() => {
    let isCurrent = true
    getWebSettings(orgId).then(
      (read) => isCurrent && setSettings(read),
      (err: unknown) => isCurrent && setError(errorMessage(err)),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId])

  const record = async (known: Settings, change: Partial<WebSetting>) => {
    const { enabled, only_listed, sites } = known
    setSettings(await setWebSettings(orgId, { enabled, only_listed, sites, ...change }))
  }
  const choose = async (known: Settings, change: Partial<WebSetting>) => {
    if (busy.current) return
    busy.current = true
    setBusy(true)
    setError(null)
    try {
      await record(known, change)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      busy.current = false
      setBusy(false)
    }
  }

  /** A refused site must never become an allowed one: each meaning has its own list. */
  const chooseList = async (known: Settings, only: boolean) => {
    left.current.set(known.only_listed, known.sites)
    await choose(known, { only_listed: only, sites: left.current.get(only) ?? [] })
  }

  return (
    <section className="space-y-2">
      <h3 className="font-semibold">Web</h3>
      {settings !== null && !settings.available && (
        <p className="text-sm text-warn">Non disponible : aucun moteur de recherche configuré.</p>
      )}
      {settings !== null && (
        <>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={settings.enabled}
              // Not `disabled`: a focused box that becomes disabled loses the focus (regles.md).
              aria-disabled={isBusy}
              onChange={(e) => void choose(settings, { enabled: e.target.checked })}
              className="size-4"
            />
            Permettre de chercher sur le web
          </label>
          <MoreAbout about="le web">
            <p>
              Les missions des membres peuvent chercher sur le web et lire des pages. Rien de ce qui
              vient d'un document ne part sans l'accord de la personne, et rien d'une base
              confidentielle ne part jamais. Le moteur Brave garde les recherches 90 jours.
            </p>
          </MoreAbout>
        </>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {settings?.enabled === true && (
        <>
          <fieldset className="space-y-2 pt-1">
            <legend className="mb-2 text-sm font-medium">Sites</legend>
            {LISTS.map(([only, label]) => (
              <label key={label} className="flex items-center gap-2 text-sm">
                <input
                  type="radio"
                  name="web-sites"
                  checked={settings.only_listed === only}
                  aria-disabled={isBusy}
                  onChange={() => void chooseList(settings, only)}
                />
                {label}
              </label>
            ))}
          </fieldset>
          <SiteList
            key={String(settings.only_listed)}
            sites={settings.sites}
            words={settings.only_listed ? ALLOWED_SITES : FORBIDDEN_SITES}
            save={(sites) => record(settings, { sites })}
          />
          {settings.only_listed && settings.sites.length === 0 && (
            <p className="text-sm text-warn">Aucun site permis : rien ne peut être lu.</p>
          )}
        </>
      )}
    </section>
  )
}
