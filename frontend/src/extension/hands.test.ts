import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Order, type SeenElement, hands } from './hands'

// jsdom has no layout: every element is given one here, in front. What is hidden, covered or drawn
// over is seen in a real Chrome (`runHands.mjs`).
beforeEach(() => {
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 100, 20))
  const scrolled = vi.fn()
  Element.prototype.scrollIntoView = scrolled
  document.elementFromPoint = () => (scrolled.mock.contexts.at(-1) as Element | undefined) ?? null
})
afterEach(() => {
  void hands({ do: 'forget' })
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

function look(html: string, most = 150) {
  document.body.innerHTML = html
  // On the screen, what is not in front is left out: here, all of it is out of the screen.
  vi.stubGlobal('innerHeight', 0)
  const seen = hands({ do: 'look', address: location.href, most }) as SeenElement[]
  vi.unstubAllGlobals()
  return seen
}
const ask = async (order: Order) => await hands(order)
const field = (id: string) => document.getElementById(id) as HTMLInputElement

describe('regarder', () => {
  it('donne un numéro, un genre, un nom et des options, sans ce qui est caché', () => {
    const seen = look(`<label for="a">Nom</label><input id="a" value="Ancien"><input type="hidden" value="x">
      <select aria-label="Pays"><option value="">—</option><option>France</option></select>
      <input type="password" value="TEMOIN"><button>Envoyer</button><input aria-label="Non" style="display:none">`)
    expect(seen.map(({ n, kind, label, filled }) => [n, kind, label, filled])).toEqual([
      [1, 'text', 'Nom', true],
      [2, 'choice', 'Pays', false],
      [3, 'text', '', false],
      [4, 'button', 'Envoyer', false],
    ])
    expect(seen[1].options).toEqual(['—', 'France'])
    expect(JSON.stringify(seen)).not.toContain('TEMOIN')
  })

  it('trop d’éléments : les champs d’abord, puis les boutons, puis les liens', () => {
    const seen = look('<a href="/a">Lien</a><button>Bouton</button><input aria-label="Champ">', 2)
    expect(seen.map((one) => one.label)).toEqual(['Bouton', 'Champ'])
  })

  it('une page changée depuis le geste ne donne rien', () => {
    expect(hands({ do: 'look', address: 'https://ailleurs.example/', most: 5 })).toBeNull()
  })
})

describe('faire', () => {
  it('un envoi vers un autre site, ou vers celui-ci sous un autre protocole, se dit', async () => {
    const other = `${location.protocol === 'http:' ? 'https' : 'http'}://${location.host}`
    for (const [action, to] of [['/x', null], [`${other}/x`, other], ['https://ailleurs.example/x', 'ailleurs.example']]) {
      look(`<form action="${action}"><button>Envoyer</button></form>`)
      expect(await ask({ do: 'form', n: 1 })).toEqual({ to, fields: [], more: 0, hidden: 0 })
    }
  })

  it('écrit la valeur donnée, prévient la page, puis la remet (AC-3, AC-7)', async () => {
    look('<input id="a" aria-label="Nom" value="Ancien">')
    const told: string[] = []
    for (const type of ['input', 'change']) field('a').addEventListener(type, () => told.push(type))
    expect(await ask({ do: 'act', n: 1, kind: 'fill', value: 'Nouveau' })).toBe('done')
    expect([field('a').value, told]).toEqual(['Nouveau', ['input', 'change']])
    expect(await ask({ do: 'undo' })).toEqual({ restored: 1, kept: 0 })
    expect(field('a').value).toBe('Ancien')
  })

  it('un champ que la personne a corrigé depuis garde sa correction', async () => {
    look('<input id="a" aria-label="Nom">')
    await ask({ do: 'act', n: 1, kind: 'fill', value: 'Nouveau' })
    field('a').value = 'Corrigé'
    expect(await ask({ do: 'undo' })).toEqual({ restored: 0, kept: 1 })
    expect(field('a').value).toBe('Corrigé')
  })

  it.each([
    ['renommé', () => field('a').setAttribute('aria-label', 'Autre')],
    ['remplacé', () => field('a').replaceWith(field('a').cloneNode())],
    ['déplacé', () => document.body.append(document.createElement('p').appendChild(field('a')).parentNode!)],
    ['déjà changé', () => (field('a').value = 'x')],
    ['devenu un mot de passe', () => (field('a').type = 'password')],
  ])('un élément %s arrête (AC-6)', async (_, change) => {
    look('<input id="a" aria-label="Nom">')
    change()
    const before = field('a').value
    expect(await ask({ do: 'act', n: 1, kind: 'fill', value: 'Nouveau' })).toBe('changed')
    expect(field('a').value).toBe(before)
  })

  it.each([
    [1, 'click'],
    [2, 'fill'],
    [1, 'open'],
    [1, 'check'],
  ])('un geste qui ne va pas à son élément n’est pas fait (%s, %s)', async (n, kind) => {
    look('<input id="a" aria-label="Nom"><button>Envoyer</button>')
    const clicked = vi.spyOn(HTMLElement.prototype, 'click')
    expect(await ask({ do: 'act', n, kind, value: 'x' })).toBe('refused')
    expect([field('a').value, clicked.mock.calls]).toEqual(['', []])
  })

  it('oublié, il ne fait plus rien', async () => {
    look('<input id="a" aria-label="Nom">')
    await ask({ do: 'forget' })
    expect(await ask({ do: 'act', n: 1, kind: 'fill', value: 'x' })).toBe('changed')
    expect(await ask({ do: 'mark', marks: [{ n: 1, tag: '1' }] })).toBeNull()
  })
})
