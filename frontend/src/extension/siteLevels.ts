/**
 * What the copilot remembers of the sites, in this browser only (spec 042, FR-8, FR-9): the level
 * that the person gave to each one, and those they never want read. Never a text nor an address.
 */
import type { PageLevel } from './copilotApi'

const LEVELS = 'levels'
const OWN_SITES = 'ownSites'

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

/** The host of an address, with its port if it has one: all that leaves of an address (FR-5). */
export function siteOf(address: string): string {
  return new URL(address).host.replace(/\.(?=:|$)/, '')
}

/** Same rule as `copilot_sites.is_forbidden` of the server: a site stands for its sub-domains, by
 * whole labels. */
export function isForbidden(site: string, sites: readonly string[]): boolean {
  const labels = site.toLowerCase().replace(/:\d*$/, '').replace(/\.$/, '').split('.')
  return labels.some((_, at) => sites.includes(labels.slice(at).join('.')))
}

async function levels(): Promise<Record<string, unknown>> {
  const { [LEVELS]: kept } = await chrome.storage.local.get(LEVELS)
  return isObject(kept) ? kept : {}
}

/** Null: never asked. */
export async function levelOf(site: string): Promise<PageLevel | null> {
  const kept = await levels()
  const level = Object.hasOwn(kept, site) ? kept[site] : undefined
  return level === 'standard' || level === 'confidential' ? level : null
}

export async function keepLevel(site: string, level: PageLevel): Promise<void> {
  await chrome.storage.local.set({ [LEVELS]: { ...(await levels()), [site]: level } })
}

export async function ownSites(): Promise<string[]> {
  const { [OWN_SITES]: kept } = await chrome.storage.local.get(OWN_SITES)
  return Array.isArray(kept) ? kept.filter((site) => typeof site === 'string') : []
}

/** The site without its port nor `www.`, like those of the organization. */
export async function forbid(site: string): Promise<string[]> {
  const host = site.replace(/:\d*$/, '').replace(/^www\./, '')
  const sites = [...new Set([...(await ownSites()), host])].sort()
  await chrome.storage.local.set({ [OWN_SITES]: sites })
  return sites
}

export async function allowAgain(site: string): Promise<string[]> {
  const sites = (await ownSites()).filter((other) => other !== site)
  await chrome.storage.local.set({ [OWN_SITES]: sites })
  return sites
}
