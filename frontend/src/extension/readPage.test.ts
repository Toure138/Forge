import { afterEach, describe, expect, it } from 'vitest'
import { inspectPage, readPage } from './readPage'

// jsdom has neither layout nor its own visibility: those cases are read in a real Chrome
// (`runReadPage.mjs`).
function show(html: string) {
  document.title = 'Fiche'
  document.body.innerHTML = html
}
const read = (limit = 60_000) => readPage(location.href, limit)

afterEach(() => {
  getSelection()?.removeAllRanges()
  document.body.innerHTML = ''
})

describe('texte lu (AC-3)', () => {
  it('le texte vu, sans ce qui est saisi ni masqué', () => {
    show(`<h1>Fiche   d'élève</h1><p>Solde : <b>120</b> euros</p>
      <table><tr><td>Mai</td><td>40</td></tr></table>
      <script>TEMOIN1</script><style>.a{color:TEMOIN2}</style><noscript>TEMOIN3</noscript>
      <input value="TEMOIN4" placeholder="TEMOIN5"><textarea>TEMOIN6</textarea>
      <select><option>TEMOIN7</option></select>
      <div contenteditable="true">TEMOIN8</div><div role="textbox">TEMOIN9</div>
      <p style="display:none">TEMOIN10</p><p style="visibility:hidden">TEMOIN11</p>
      <p style="opacity:0">TEMOIN12</p><p hidden>TEMOIN13</p>
      <iframe srcdoc="TEMOIN14"></iframe><img alt="TEMOIN15" src="x"><!-- TEMOIN16 -->`)
    const { title, text, selected, cut } = read()!
    expect(text).toBe("Fiche d'élève\nSolde : 120 euros\nMai\t40")
    expect([title, selected, cut]).toEqual(['Fiche', false, false])
  })

  it('la sélection seule, même au milieu des phrases', () => {
    show('<p id="a">Avant le début.</p><p>Au milieu.</p><p id="b">La fin après.</p><input value="NON">')
    const [from, to] = ['a', 'b'].map((id) => document.getElementById(id)!.firstChild!)
    getSelection()!.setBaseAndExtent(from, 9, to, 6)
    expect(read()).toEqual({ title: 'Fiche', text: 'début.\nAu milieu.\nLa fin', selected: true, cut: false })
  })

  it('une page changée depuis le geste ne donne rien', () => {
    show('<p>Texte</p>')
    expect(readPage('https://ailleurs.example/', 100)).toBeNull()
  })

  it('une page sans fin est lue jusqu’à la borne, et le dit (AC-4)', () => {
    show('<p>0123456789</p>'.repeat(5_000))
    const { text, cut } = read(1_000)!
    expect([text.length <= 1_000, text.length > 980, cut]).toEqual([true, true, true])
  })
})

describe('champs qui interdisent la page (AC-5)', () => {
  it.each([
    ['<input type="password">', { password: true, card: false }],
    ['<div hidden><input type="password"></div>', { password: true, card: false }],
    ['<input autocomplete="current-password">', { password: true, card: false }],
    ['<input autocomplete="cc-number">', { password: false, card: true }],
    ['<input name="cardNumber">', { password: false, card: true }],
    ['<input aria-label="Numéro de carte">', { password: false, card: true }],
    ['<input id="cvc">', { password: false, card: true }],
    ['<iframe src="https://js.stripe.com/v3/x"></iframe>', { password: false, card: true }],
    ['<input name="email"><input type="search"><p>cvc</p>', { password: false, card: false }],
    ['<iframe src="https://notstripe.com/"></iframe>', { password: false, card: false }],
  ])('%s', (html, expected) => {
    show(html)
    expect(inspectPage()).toEqual(expected)
  })

  it('jusque dans un composant fermé sur lui-même', () => {
    show('<div id="host"></div>')
    const root = document.getElementById('host')!.attachShadow({ mode: 'open' })
    root.innerHTML = '<input type="password">'
    expect(inspectPage().password).toBe(true)
  })
})
