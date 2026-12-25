import { describe, expect, it } from 'vitest'
import { type AddressWarning, addressWarnings, safeAddress } from './safeAddress'

/** The warnings of a link that can be opened. */
function warnings(written: string, text = 'le site'): AddressWarning[] {
  const address = safeAddress(written)
  if (address === undefined) throw new Error(`Refused: ${written}`)
  return addressWarnings(address, text)
}

describe('safeAddress', () => {
  it.each([
    'https://site.example',
    'http://site.example/page',
    'HTTPS://Site.Example:8443/Dossier/Page?a=1#suite',
    'https://site.example/contact@equipe',
    'https://école.example/été',
  ])('adresse complète, gardée telle quelle : %s', (written) => {
    expect(safeAddress(written)?.address).toBe(written)
  })

  // Written with escapes: an invisible character in a test could not be read either.
  it.each([
    ['un programme', 'javascript:alert(1)'],
    ['un programme, en majuscules', 'JaVaScRiPt:alert(1)'],
    ['un programme après une espace', ' javascript:alert(1)'],
    ['un programme coupé par une tabulation', 'java\tscript:alert(1)'],
    ['un programme déguisé en site', 'javascript://site.example/%0Aalert(1)'],
    ['des données', 'DATA:text/html,<script>alert(1)</script>'],
    ['un fichier', 'file:///C:/secret.txt'],
    ['un courriel', 'mailto:carole@site.example'],
    ['un autre protocole', 'ftp://site.example/fichier'],
    ['une adresse locale au navigateur', 'blob:https://site.example/1'],
    ['une adresse vide', ''],
    ['un site sans protocole', 'www.site.example'],
    ['un protocole sous-entendu', '//site.example/page'],
    ['un chemin', '/api/organizations'],
    ['un protocole sans site', 'https://'],
    ['un site oublié', 'https:///page'],
    ['une seule barre', 'https:/site.example'],
    ['aucune barre', 'https:site.example'],
    ['des barres inversées', 'https:\\\\site.example'],
    ['une barre inversée après le site', 'https://site.example\\@autre.example'],
    ['un port impossible', 'https://site.example:99999'],
    ['un nom impossible', 'https://site<.example'],
    ['un nom d’utilisateur', 'https://site-connu.example@autre.example'],
    ['un nom et un mot de passe', 'https://site-connu.example:443@autre.example/'],
    ['un nom d’utilisateur vide', 'https://@autre.example'],
    ['un nom d’utilisateur, protocole en majuscules', 'HTTPS://moi@autre.example'],
    ['une espace au début', ' https://site.example'],
    ['une espace à la fin', 'https://site.example '],
    ['une espace dans la page', 'https://site.example/a b'],
    ['une espace insécable', 'https://site.example/a\u00a0b'],
    ['un retour à la ligne', 'https://site.example/a\nb'],
    ['un caractère sans largeur dans le nom', 'https://site\u200b.example'],
    ['un trait d’union invisible', 'https://si\u00adte.example'],
    ['une lecture inversée', 'https://site.example/\u202egpj.exe'],
    ['une lettre coréenne vide', 'https://site.example/\u3164'],
    ['un nom écrit en codes', 'https://si%C2%ADte.example'],
  ])('adresse interdite, %s', (_case, written) => {
    expect(safeAddress(written)).toBeUndefined()
  })

  it('le nom du site : tel qu’écrit, et sans ambiguïté', () => {
    expect(safeAddress('https://Site.Example:8443/page?a=1')).toMatchObject({
      site: 'Site.Example',
      hostname: 'site.example',
    })
    // A Cyrillic « а », which nothing tells from a Latin one.
    expect(safeAddress('https://b\u0430nque.example')).toMatchObject({
      site: 'b\u0430nque.example',
      hostname: 'xn--bnque-4ve.example',
    })
  })
})

describe('addressWarnings', () => {
  it('aucun avertissement pour un lien ordinaire', () => {
    expect(warnings('https://site.example/page', 'La page (à lire), etc.')).toEqual([])
  })

  it.each([
    ['un autre site', 'site-connu.example', 'https://piege.example'],
    ['un autre site dans une phrase', 'Voir « https://site-connu.example/a ».', 'https://piege.example/a'],
    ['un nom plus long', 'site-connu.example', 'https://site-connu.example.piege.example'],
    ['une autre page', 'https://site.example/contrat', 'https://site.example/autre'],
    ['un nom coupé par un caractère invisible', 'site-connu\u200b.example', 'https://piege.example'],
    ['des signes pleine largeur', 'site-connu．example', 'https://piege.example'],
    ['le vrai site, puis un autre', 'site.example ou site-connu.example', 'https://site.example'],
  ])('le texte ressemble à une autre adresse : %s', (_case, text, written) => {
    expect(warnings(written, text)).toEqual(['other-address'])
  })

  it.each([
    ['site.example', 'https://site.example/page'],
    ['Site.Example.', 'https://site.example/page'],
    ['site.example', 'https://www.site.example'],
    ['https://site.example', 'https://site.example/'],
    ['https://site.example/page', 'https://site.example/page'],
    ['version 1.2, etc.', 'https://site.example'],
  ])('le texte « %s » n’est pas une autre adresse que %s', (text, written) => {
    expect(warnings(written, text)).toEqual([])
  })

  it.each([
    ['une lettre d’un autre alphabet', 'https://b\u0430nque.example'],
    ['un accent', 'https://école.example'],
    ['la forme codée, écrite telle quelle', 'https://xn--bnque-4ve.example'],
    ['un nombre qui cache une adresse', 'https://2130706433/'],
  ])('le nom du site peut en imiter un autre : %s', (_case, written) => {
    expect(warnings(written)).toEqual(['ambiguous-name'])
  })

  it('des informations après le nom de la page', () => {
    expect(warnings('https://site.example/page?d=SECRET')).toEqual(['extra-information'])
    // The site's own programs read what follows `#`.
    expect(warnings('https://site.example/page#SECRET')).toEqual(['extra-information'])
  })

  it('une connexion non chiffrée', () => {
    expect(warnings('http://site.example/page')).toEqual(['not-encrypted'])
  })

  it('tous à la fois, le plus trompeur en premier', () => {
    expect(warnings('http://b\u0430nque.example/?d=SECRET', 'banque.example')).toEqual([
      'other-address',
      'ambiguous-name',
      'extra-information',
      'not-encrypted',
    ])
  })
})
