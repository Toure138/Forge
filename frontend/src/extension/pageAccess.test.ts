import { afterEach, describe, expect, it, vi } from 'vitest'
import { PAGE_TEXT, fakeChrome } from '../test/chrome'
import { MAX_TEXT, openPage } from './pageAccess'
import { forbid, isForbidden, keepLevel, levelOf, ownSites, siteOf } from './siteLevels'

const FORBIDDEN = ['mabanque.fr', 'example.org']
const PAGE = 'https://guide.example.com/eleve?id=42#paiements'
const forbidden = async () => ({ forbidden: FORBIDDEN, actionSites: ['crm.example.com'] })
const HERE = { tabId: 1, address: PAGE, elements: null }

afterEach(() => vi.unstubAllGlobals())

describe('avant de lire (AC-5)', () => {
  it.each([
    ['chrome://settings', 'browser_page'],
    ['about:blank', 'browser_page'],
    ['chrome-extension://abc/panel.html', 'browser_page'],
    ['view-source:https://example.com', 'browser_page'],
    ['file:///C:/salaires.html', 'local_file'],
    ['http://intranet.example.com/', 'not_secure'],
    ['http://localhost.example.com/', 'not_secure'],
    ['https://mabanque.fr/comptes', 'copilot_site_forbidden'],
    ['https://WWW.Mabanque.fr./', 'copilot_site_forbidden'],
    ['https://paie.example.org:8443/', 'copilot_site_forbidden'],
  ])('%s : refusée sans rien lire', async (url, refusal) => {
    const { ran } = fakeChrome({ 1: { url } })
    expect(await openPage(1, forbidden)).toEqual({ refusal })
    expect(ran).toEqual([])
  })

  it.each([
    [{ signs: { password: true } }, 'password'],
    [{ signs: { card: true } }, 'card'],
  ])('un champ %o : le texte n’est pas lu', async (tab, refusal) => {
    const { ran } = fakeChrome({ 1: { url: PAGE, ...tab } })
    expect(await openPage(1, forbidden)).toEqual({ refusal })
    expect(ran).toEqual(['inspect 1'])
  })

  it.each([
    [{ closed: true }, 'browser_page'],
    [{ read: null }, 'changed'],
    [{ read: { text: 'Trop court.' } }, 'empty'],
  ])('%o : rien', async (tab, refusal) => {
    fakeChrome({ 1: { url: PAGE, ...tab } })
    expect(await openPage(1, forbidden)).toEqual({ refusal })
  })

  it('un onglet fermé, ou des réglages illisibles : rien n’est lu', async () => {
    const { ran } = fakeChrome({ 1: { url: PAGE } })
    expect(await openPage(9, forbidden)).toEqual({ refusal: 'browser_page' })
    await expect(openPage(1, () => Promise.reject(new Error('cut')))).rejects.toThrow('cut')
    expect(ran).toEqual([])
  })
})

describe('la page lue', () => {
  it('son site sans adresse, son titre et son texte', async () => {
    fakeChrome({ 1: { url: PAGE } })
    expect(await openPage(1, forbidden)).toEqual({
      site: 'guide.example.com',
      title: 'Guide des achats',
      text: PAGE_TEXT,
      cut: false,
      selected: false,
      ...HERE,
    })
  })

  it.each([
    ['https://crm.example.com/fiche?id=TEMOIN', true],
    ['https://www.crm.example.com/', true],
    ['https://autre.crm.example.com/', false],
    ['https://crm.example.com:8443/', false],
    ['https://crm.example.com.evil.example/', false],
  ])('%s : ses champs ne sont relevés que sur un site de la liste (spec 043, AC-1)', async (url, isListed) => {
    const { orders } = fakeChrome({ 1: { url } })
    const read = await openPage(1, forbidden)
    expect('elements' in read && read.elements).toEqual(isListed ? [] : null)
    expect(orders).toEqual(isListed ? [{ do: 'look', address: url, most: 150 }] : [])
  })

  it('sur l’ordinateur lui-même, sans HTTPS', async () => {
    fakeChrome({ 1: { url: 'http://localhost:5173/' } })
    expect(await openPage(1, forbidden)).toMatchObject({ site: 'localhost:5173' })
  })

  it('coupée, et une sélection courte admise (AC-4)', async () => {
    fakeChrome({
      1: { url: PAGE, read: { text: 'a'.repeat(MAX_TEXT), cut: true, title: 't'.repeat(900) } },
      2: { url: PAGE, read: { text: '12 euros', selected: true } },
    })
    const long = await openPage(1, forbidden)
    expect(long).toMatchObject({ cut: true, text: 'a'.repeat(MAX_TEXT), title: 't'.repeat(300) })
    expect(await openPage(2, forbidden)).toMatchObject({ cut: false, text: '12 euros' })
  })
})

describe('mémoire des sites (FR-8, FR-9)', () => {
  it('un site vaut pour ses sous-domaines, par noms entiers', () => {
    expect(isForbidden('www.mabanque.fr', FORBIDDEN)).toBe(true)
    expect(isForbidden('mabanque.fr.exemple.com', FORBIDDEN)).toBe(false)
    expect(isForbidden('lamabanque.fr', FORBIDDEN)).toBe(false)
  })

  it('garde le niveau et la liste de la personne, jamais une adresse', async () => {
    const { local } = fakeChrome()
    expect(await levelOf('constructor')).toBeNull()
    await keepLevel(siteOf(PAGE), 'confidential')
    await keepLevel('autre.example', 'standard')
    expect(await levelOf('guide.example.com')).toBe('confidential')
    await forbid('www.prive.example:8443')
    expect(await ownSites()).toEqual(['prive.example'])
    expect(JSON.stringify([...local.kept])).not.toMatch(/id=42|eleve/)
  })
})
