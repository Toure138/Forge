import { describe, expect, it } from 'vitest'
import { type Block, type Inline, readAnswer } from './readAnswer'
import { cellText } from './tableText'
import cases from './tables.cases.json'

const blocks = (text: string): Block[] => readAnswer(text).map(({ block }) => block)

/** The tree on a few lines, close to HTML: easier to read here than its objects. */
const shape = (text: string): string => blocks(text).map(blockShape).join('\n')

function blockShape(block: Block): string {
  switch (block.type) {
    case 'paragraph':
      return `<p>${inlineShape(block.children)}</p>`
    case 'heading':
      return `<h${block.level}>${inlineShape(block.children)}</h${block.level}>`
    case 'list': {
      const items = block.items.map(({ number, checked, blocks }) => {
        const box = checked === undefined ? '' : checked ? '[x]' : '[ ]'
        return `<li ${number ?? '-'}>${box}${blocks.map(blockShape).join('')}</li>`
      })
      return `<${block.ordered ? 'ol' : 'ul'}>${items.join('')}</${block.ordered ? 'ol' : 'ul'}>`
    }
    case 'quote':
      return `<quote>${block.blocks.map(blockShape).join('')}</quote>`
    case 'code':
      return `<pre ${block.language ?? '?'}>${block.text}</pre>`
    case 'table': {
      const row = (cells: Inline[][]) => cells.map(inlineShape).join(' | ')
      return [`<table ${block.align.join()}>`, row(block.header), ...block.rows.map(row)].join('\n')
    }
    case 'separator':
      return '<hr>'
  }
}

function inlineShape(children: Inline[]): string {
  return children
    .map((node) => {
      switch (node.type) {
        case 'text':
          return node.text
        case 'code':
          return `<code>${node.text}</code>`
        case 'break':
          return '<br>'
        case 'source':
          return `<source ${node.n}>`
        case 'formula':
          return `<formula>${node.text}</formula>`
        case 'link':
          return `<link ${node.address.address}>${inlineShape(node.children)}</link>`
        default:
          return `<${node.type}>${inlineShape(node.children)}</${node.type}>`
      }
    })
    .join('')
}

/** Every table, those of the lists and quotations included, as the shared file writes them. */
const tablesOf = (read: readonly Block[]): { line: number; rows: string[][] }[] =>
  read.flatMap((block) => {
    if (block.type === 'quote') return tablesOf(block.blocks)
    if (block.type === 'list') return tablesOf(block.items.flatMap((item) => item.blocks))
    if (block.type !== 'table') return []
    const rows = [block.header, ...block.rows]
    return [{ line: block.line, rows: rows.map((row) => block.header.map((_, i) => cellText(row[i] ?? []))) }]
  })

describe('readAnswer', () => {
  it('tableaux : cas communs avec le serveur', () => {
    // Spec 027: the format of this file is told in `test_tables.py`, which reads it too.
    const wrong = cases.flatMap(({ name, text, tables }) => {
      const read = tablesOf(readAnswer(text, [1, 2, 3]).map(({ block }) => block))
      const expected = tables.map(({ line, rows }) => ({
        line,
        rows: rows.map((row) => row.map((cell) => (typeof cell === 'string' ? cell : cell.shown))),
      }))
      return JSON.stringify(read) === JSON.stringify(expected) ? [] : [{ name, read, expected }]
    })
    expect(wrong).toEqual([])
    expect(cases.length).toBeGreaterThan(20)
  })

  it.each([
    ['titres', '# Un\n## Deux\n###### Six #', '<h1>Un</h1>\n<h2>Deux</h2>\n<h6>Six</h6>'],
    ['paragraphes', 'Un,\ndeux.\r\nTrois.\n\nQuatre.', '<p>Un,\ndeux.\nTrois.</p>\n<p>Quatre.</p>'],
    [
      'gras, italique, barré',
      '**a** *b* ~~c~~ __d__ _e_ ***f***',
      '<p><strong>a</strong> <emphasis>b</emphasis> <delete>c</delete> <strong>d</strong> <emphasis>e</emphasis> <emphasis><strong>f</strong></emphasis></p>',
    ],
    ['code dans une phrase', 'Lire `prix[1] **x**`.', '<p>Lire <code>prix[1] **x**</code>.</p>'],
    [
      'listes imbriquées',
      '- a\n  1. b\n  2. c\n- d',
      '<ul><li -><p>a</p><ol><li 1><p>b</p></li><li 2><p>c</p></li></ol></li><li -><p>d</p></li></ul>',
    ],
    // The numbers written, not counted again.
    ['numéros écrits', '3. a\n5. b\n5. c', '<ol><li 3><p>a</p></li><li 5><p>b</p></li><li 5><p>c</p></li></ol>'],
    ['cases à cocher', '- [x] a\n- [ ] b', '<ul><li ->[x]<p>a</p></li><li ->[ ]<p>b</p></li></ul>'],
    ['citation', '> a\n>\n> - b', '<quote><p>a</p><ul><li -><p>b</p></li></ul></quote>'],
    ['séparateur', 'a\n\n---\n\nb', '<p>a</p>\n<hr>\n<p>b</p>'],
    ['bloc de code', '```SQL\nSELECT 1;\n\n  x\n```', '<pre SQL>SELECT 1;\n\n  x</pre>'],
    ['bloc de code pas encore fermé', 'a\n```\nb', '<p>a</p>\n<pre ?>b</pre>'],
    [
      'tableau aligné',
      '| a | b | c |\n|:--|:-:|--:|\n| **1** | x \\| y |  |',
      '<table left,center,right>\na | b | c\n<strong>1</strong> | x | y | ',
    ],
    ['retour à la ligne', 'a<br>b<BR />c  \nd', '<p>a<br>b<br>c<br>d</p>'],
    [
      'liens',
      '[le **site**](https://a.example/x) https://b.example/y. <http://c.example>',
      '<p><link https://a.example/x>le <strong>site</strong></link> <link https://b.example/y>https://b.example/y</link>. <link http://c.example>http://c.example</link></p>',
    ],
    [
      'adresse après un signe « inférieur »',
      'Si x<y, voir https://b.example/y',
      '<p>Si x<y, voir <link https://b.example/y>https://b.example/y</link></p>',
    ],
  ])('lit chaque forme de FR-3 : %s', (_form, text, expected) => {
    expect(shape(text)).toBe(expected)
  })

  it.each([
    ['balises', '<script>alert(1)</script>'],
    ['balise au début d’une ligne', '<div>\n<b onclick="x">a</b>\n</div>'],
    ['adresse dans une balise', '<img src="https://piege.example/x.png">'],
    ['adresse dans une balise, sans guillemets', 'a < b <a rel=x href=https://piege.example/ >ici</a>'],
    ['commentaire', '<!-- caché -->'],
    ['définition qui détournerait un numéro', '[1]: page\nLa source [1].'],
    ['image', 'Voir ![graphique](https://piege.example/?d=SECRET).'],
    ['titre sans texte', '#'],
    ['texte souligné de signes', 'Un titre ?\n==='],
    ['texte suivi d’un tiret en cours d’arrivée', 'Une phrase\n-'],
    // `safeAddress` reads the address as it is written, never as Markdown completes or decodes it.
    ['adresse sans protocole', 'Voir www.site.example, ou [ici](www.site.example).'],
    ['courriel', 'Écrire à eve@site.example.'],
    ['adresse interdite', '[Contrat](https://site-connu.example@piege.example/?d=SECRET)'],
    ['programme', '[ici](javascript:alert(1)) <javascript:alert(1)>'],
    ['adresse écrite avec des codes', '[ici](https&#58;//piege.example) [là](https://a.example/?a&amp;b)'],
    ['adresse avec un signe protégé', '[ici](https://a.example/x\\_y)'],
    ['lien sans texte', '[](https://piege.example)'],
    ['lien qui imite un numéro de source', '[&#49;](https://piege.example)'],
  ])('reste du texte : %s', (_case, text) => {
    expect(shape(text)).toBe(`<p>${text}</p>`)
  })

  it('retraits : quatre espaces ne font pas un code', () => {
    expect(shape('a\n\n    b')).toBe('<p>a</p>\n<p>b</p>')
  })

  it('tableaux : trop de cases, texte ; texte collé dessous, paragraphe', () => {
    const tooWide = '| a | b |\n|---|---|\n| 1 | 2 |\n| 1 | 2 | 3 |'
    expect(shape(`${tooWide}\n\n**fin**`)).toBe(`<p>${tooWide}</p>\n<p><strong>fin</strong></p>`)
    expect(shape('| a | b |\n|---|---|\n| 1 | 2 |\nLa **suite**\net | sa fin')).toBe(
      '<table ,>\na | b\n1 | 2\n<p>La <strong>suite</strong>\net | sa fin</p>',
    )
  })

  it('plus de dix niveaux : le texte tel qu’il est écrit, sans rien perdre', () => {
    const deep = (n: number) => `${'> '.repeat(n)}**a**`
    expect(shape(deep(10))).toContain('<strong>a</strong>')
    expect(shape(deep(11))).toBe(`${'<quote>'.repeat(10)}<p>> **a**</p>${'</quote>'.repeat(10)}`)
    const nested = `${'**a *b '.repeat(8)}c${'* **'.repeat(8)}`
    expect(shape(nested)).toContain('c')
  })

  it('chaque bloc garde son texte source', () => {
    expect(readAnswer('# a\n\nb **c**\n').map(({ source }) => source)).toEqual(['# a', 'b **c**'])
    expect(readAnswer(' \n')).toEqual([])
  })

  it('une marque d’ordre des octets au début ne décale rien', () => {
    expect(readAnswer('\ufeff![x](https://a.example/y.png) fin')[0].source).toBe('![x](https://a.example/y.png) fin')
    expect(shape('\ufeff![x](https://a.example/y.png) fin')).toBe('<p>![x](https://a.example/y.png) fin</p>')
  })

  it('textes hostiles : lecture bornée, sinon texte brut', () => {
    // Measured one by one in the Journal of T005; here, wide: only a time that explodes fails.
    const size = 60_000
    const patterns = [
      ...['>', '> ', '- ', '1. ', '> - ', '>a\n\n', '- a\n\nb\n\n', '- a\n  - b\n', '1. 1. 1. a\n'],
      ...['*', '_', '*a', 'a*', '*a_ ', '** a', '**[', '~~a', 'a**b', '***a* ', '** a\n'],
      ...['|', '| a ', 'a|b\n-|-\n1|2|3\n', '`', '`a``', '```\n', '\\', '&', '#', '# ', '\n', ' ', 'a\n', 'xx a\n'],
      ...['[', '[a]', '[a](', '![', '](', '[a](<b', '<', '<a', 'https://', 'https://a.example/ ', 'a@b.c'],
    ]
    for (const pattern of patterns) {
      const text = pattern.repeat(Math.ceil(size / pattern.length)).slice(0, size)
      const time = () => {
        const started = performance.now()
        readAnswer(`${text}\n\n**a**`)
        return performance.now() - started
      }
      let spent = time()
      // A busy computer may slow one reading; a costly pattern slows both.
      if (spent >= 8_000) spent = time()
      expect(spent, JSON.stringify(pattern)).toBeLessThan(8_000)
    }

    // Refused, it is shown whole, as it is written.
    for (const refused of ['*a '.repeat(20_000), '1. '.repeat(5_000), 'mot '.repeat(50_000), 'a\n'.repeat(3_001)]) {
      expect(readAnswer(refused)).toEqual([
        {
          block: { type: 'paragraph', children: [{ type: 'text', text: refused }] },
          source: refused,
          written: [{ type: 'text', text: refused }],
        },
      ])
    }
  }, 120_000)

  it('les lignes se comptent par paragraphe : une ligne vide remet le compte à zéro', () => {
    const half = 'a\n'.repeat(2_000)
    expect(blocks(`${half}\n${half}`)).toMatchObject([{ type: 'paragraph' }, { type: 'paragraph' }])
  })

  it('une longue réponse ordinaire n’est jamais refusée', () => {
    const part = `## Partie\n\n${'Du **gras**, `du code` et _du reste_. '.repeat(8)}\n\n${'- un **point**\n  - un autre\n'.repeat(5)}\n> citation\n\n| a | b |\n|---|---|\n${'| **1** | *2* |\n'.repeat(6)}\n`
    const read = blocks(part.repeat(Math.ceil(60_000 / part.length)))
    expect(read[0]).toMatchObject({ type: 'heading' })
    expect(read.filter(({ type }) => type === 'table').length).toBeGreaterThan(50)
  })
})
