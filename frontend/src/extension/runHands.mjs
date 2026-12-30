/**
 * Acts on witness pages with the real `hands` in a real Chrome, without a window (spec 043, plan P5;
 * AC-3, AC-6, AC-7, AC-9): jsdom has no layout, so that what is hidden, covered or moved is only
 * known here. A few seconds, by hand, from `frontend/`:
 *
 *     node src/extension/runHands.mjs
 */
import { setTimeout as pause } from 'node:timers/promises'
import { withChrome } from './chrome.mjs'
import { hands } from './hands.ts'

const FORM = `<form onsubmit="event.preventDefault(); document.title = 'ENVOYÉ'; said.textContent = 'Bien reçu'">
  <label>Nom <input id="name" value="Ancien"></label>
  <label>Pays <select id="country"><option value="">—</option><option>France</option></select></label>
  <label><input type="checkbox" id="active"> Actif</label>
  <label>Date <input type="date" id="day"></label>
  <label>Note <textarea id="note"></textarea></label>
  <input type="hidden" name="jeton" value="x"><button>Envoyer</button></form><p role="status" id="said"></p>`
const fill = (n, value) => ({ do: 'act', n, kind: 'fill', value })
const labels = (seen) => seen.map((one) => one.label)

/** Each: a page, what is done, and whether it is right. `ask` sends an order; `run` is the page. */
const CASES = [
  {
    name: 'ne montre que ce qui est vu',
    html: `<input aria-label="Vu"><input aria-label="NON" style="display:none"><input aria-label="NON" type="hidden">
      <input aria-label="NON" style="opacity:0"><div style="opacity:.1"><input aria-label="NON"></div>
      <input aria-label="NON" style="position:absolute;left:-9999px"><input aria-label="NON" style="visibility:hidden">
      <input aria-label="NON" style="width:1px;height:1px;border:0;padding:0"><input aria-label="NON" disabled><input aria-label="NON" readonly>
      <div style="position:relative"><input aria-label="NON"><div style="position:absolute;inset:0;background:#fff;width:400px;height:40px"></div></div>
      <div inert><input aria-label="NON"></div><button disabled>Pas encore</button><div style="height:3000px"></div><input aria-label="Plus bas">`,
    async test({ seen }) {
      return [labels(seen), ['Vu', 'Pas encore', 'Plus bas']]
    },
  },
  {
    name: 'remplit, relit, puis remet comme avant',
    html: FORM,
    async test({ ask, run, seen }) {
      const done = [
        await ask({ do: 'start' }),
        await ask(fill(1, 'Pangolin')),
        await ask({ do: 'act', n: 2, kind: 'choose', value: 'France' }),
        await ask({ do: 'act', n: 3, kind: 'check', value: '' }),
        await ask(fill(4, '2026-03-03')),
        await ask(fill(5, 'Deux\nlignes')),
      ]
      const values = `[name.value, country.value, active.checked, day.value, note.value].join('|')`
      const after = await run(values.replace('name.value', `document.getElementById('name').value`))
      const undone = await ask({ do: 'undo' })
      const before = await run(values.replace('name.value', `document.getElementById('name').value`))
      return [
        [labels(seen), seen[0].value, done, after, undone, before, await run('document.title')],
        [
          ['Nom', 'Pays', 'Actif', 'Date', 'Note', 'Envoyer'],
          'Ancien',
          [true, 'done', 'done', 'done', 'done', 'done'],
          'Pangolin|France|true|2026-03-03|Deux\nlignes',
          { restored: 5, kept: 0 },
          'Ancien||false||',
          'Témoin',
        ],
      ]
    },
  },
  {
    name: 'un formulaire piégé ne cache rien de ce qui part',
    html: `<form action="https://ailleurs.example/x" onsubmit="event.preventDefault()"><select name="elements" aria-label="Piège"><option>a</option></select>
      <input aria-label="Dedans" value="un"><button>Envoyer</button></form><input form="autre" aria-label="Dehors" value="non">
      <form>${Array.from({ length: 62 }, (_, at) => `<input aria-label="C${at}" value="v">`).join('')}<button>Beaucoup</button></form>`,
    async test({ ask, seen }) {
      const of = async (label) => ask({ do: 'form', n: seen.find((one) => one.label === label).n })
      const trap = await of('Envoyer')
      const many = await of('Beaucoup')
      return [
        [trap.fields.map((f) => f.label), trap.to, many.fields.length, many.more],
        [['Piège', 'Dedans'], 'ailleurs.example', 60, 2],
      ]
    },
  },
  {
    name: 'dit ce qui part, clique une fois, et cite la page',
    html: FORM,
    async test({ ask, run }) {
      await ask(fill(1, 'Pangolin'))
      const form = await ask({ do: 'form', n: 6 })
      const clicked = await ask({ do: 'act', n: 6, kind: 'click', value: '' })
      return [
        [form.fields.map((f) => [f.label, f.value]), form.hidden, form.to, clicked, await ask({ do: 'said' }), await run('document.title')],
        [[['Nom', 'Pangolin']], 1, null, 'done', ['Bien reçu'], 'ENVOYÉ'],
      ]
    },
  },
  {
    name: 'un envoi vers un autre site se dit',
    html: '<form action="https://ailleurs.example/x"><input aria-label="Nom"><button>Envoyer</button></form>',
    test: async ({ ask }) => [(await ask({ do: 'form', n: 2 })).to, 'ailleurs.example'],
  },
  {
    name: 'renommé, déplacé, remplacé, changé : arrêt',
    html: [1, 2, 3, 4, 5].map((n) => `<p><label id="l${n}">Champ ${n} <input id="i${n}"></label></p>`).join(''),
    async test({ ask, run }) {
      await run(`l1.firstChild.data = 'Code secret'; l2.parentNode.append(i2); i3.outerHTML = '<input id="i3">';
        i4.value = 'autre'; i5.type = 'password'`)
      const done = []
      for (const n of [1, 2, 3, 4, 5]) done.push(await ask(fill(n, 'x')))
      return [
        [done, await run('[i1, i2, i3, i4, i5].map((i) => i.value).join()')],
        [Array(5).fill('changed'), ',,,autre,'],
      ]
    },
  },
  {
    name: 'une autre adresse arrête tout',
    isBlank: true, // Chrome lets no page change the address of a `data:`
    html: '<input id="a" aria-label="Nom">',
    async test({ ask, run }) {
      await run(`location.hash = 'autre'`)
      return [[await ask(fill(1, 'x')), await run('a.value')], ['changed', '']]
    },
  },
  {
    name: 'recouvert ou masqué après l’accord : jamais rempli',
    html: `<input id="a" aria-label="Un"><p style="height:60px"></p><input id="b" aria-label="Deux"><p style="height:60px"></p><input id="c" aria-label="Trois">`,
    async test({ ask, run }) {
      await run(`document.body.insertAdjacentHTML('beforeend', '<div style="position:fixed;inset:0;background:#fff"></div>')`)
      const covered = await ask(fill(1, 'x'))
      await run(`document.body.lastElementChild.remove(); b.style.opacity = 0; c.style.clipPath = 'inset(50%)'`)
      return [
        [covered, await ask(fill(2, 'x')), await ask(fill(3, 'x')), await run('a.value + b.value + c.value')],
        ['unseen', 'unseen', 'unseen', ''],
      ]
    },
  },
  {
    name: 'une page qui réécrit, qui refuse, ou un texte trop long',
    html: `<input aria-label="Un" onchange="this.value = 'autre'"><input aria-label="Deux" onchange="this.value = ''">
      <input id="c" aria-label="Trois" maxlength="3">`,
    async test({ ask, run }) {
      return [
        [await ask(fill(1, 'x')), await ask(fill(2, 'x')), await ask(fill(3, 'long')), await run('c.value')],
        ['uncertain', 'refused', 'refused', ''],
      ]
    },
  },
  {
    name: 'une frappe ou un clic de la personne arrête ; un faux, non',
    html: '<input id="a" aria-label="Un"><input id="b" aria-label="Deux">',
    async test({ ask, run, send }) {
      await ask({ do: 'start' })
      await run(`dispatchEvent(new KeyboardEvent('keydown', { key: 'a' }))`)
      const first = await ask(fill(1, 'x'))
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Shift' })
      return [[first, await ask(fill(2, 'x')), await run('b.value')], ['done', 'interrupted', '']]
    },
  },
  {
    name: 'entoure sans rien dire à la page',
    html: '<input aria-label="Un"><input aria-label="Deux">',
    async test({ ask, run }) {
      await ask({ do: 'mark', marks: [{ n: 1, tag: '1' }, { n: 2, tag: '2' }] })
      const last = await run(`[document.documentElement.lastElementChild.shadowRoot, typeof __forgeHands].map(String).join()`)
      const typed = await ask(fill(1, 'x')) // the outline is not in front
      await ask({ do: 'forget' })
      return [[last, typed, await run('document.documentElement.children.length')], ['null,undefined', 'done', 2]]
    },
  },
  {
    name: 'ce qui nomme un bouton, et ce qu’il fait',
    html: `<button aria-label="Voir" id="pay-now">Payer</button><button id="trash"><svg width="20" height="20"></svg></button>
      <a href="https://ailleurs.example/">Aide</a><a href="#ici">Ici</a><a href="f.pdf" download>F</a><a href="mailto:a@b.fr">Écrire</a>
      <details><summary>Plus</summary>x</details><div role="tablist"><span role="tab">Un</span></div>
      <form><button>Valider</button><button type="button">Simple</button></form>`,
    async test({ seen }) {
      const told = seen.map(({ label, signs: s }) =>
        [label, s.shape, s.sends && 'sends', s.leads && 'leads', s.away && 'away', s.downloads && 'file']
          .filter(Boolean).join(' '),
      )
      return [
        [told, seen[0].signs.names, seen[1].signs.names],
        [
          ['Payer', '', 'Aide leads away', 'Ici', 'F leads away file', 'Écrire leads away', 'Plus fold', 'Un tab', 'Valider sends', 'Simple'],
          'Payer Voir pay-now',
          'trash',
        ],
      ]
    },
  },
  {
    name: 'boutons ronds, composants, texte riche',
    html: `<fieldset><legend>Civilité</legend><label><input type="radio" name="c" id="m" checked> M.</label>
      <label><input type="radio" name="c" id="f"> Mme</label></fieldset>
      <x-a></x-a><div contenteditable id="rich" aria-label="Message" style="min-height:30px"></div>
      <div contenteditable aria-label="NON"><b>déjà</b></div><script>
      document.querySelector('x-a').attachShadow({ mode: 'open' }).innerHTML = '<input id="in" aria-label="Dedans">'</script>`,
    async test({ ask, run, seen }) {
      const inside = `document.querySelector('x-a').shadowRoot.getElementById('in').value`
      const at = (label) => seen.find((one) => one.label === label).n
      const done = [
        await ask({ do: 'act', n: at('Civilité : Mme'), kind: 'check', value: '' }),
        await ask(fill(at('Dedans'), 'x')),
        await ask(fill(at('Message'), 'Bonjour')),
      ]
      const after = await run(`[f.checked, ${inside}, rich.innerText].join()`)
      const undone = await ask({ do: 'undo' })
      return [
        [labels(seen).includes('NON'), done, after, undone, await run(`[m.checked, ${inside}, rich.innerText.trim()].join()`)],
        [false, ['done', 'done', 'done'], 'true,x,Bonjour', { restored: 3, kept: 0 }, 'true,,'],
      ]
    },
  },
]

let failed = 0
await withChrome(async (send) => {
  await send('Page.enable')
  for (const { name, html, test, isBlank } of CASES) {
    const page = `<!doctype html><title>Témoin</title><body>${html}`
    const { frameId } = await send('Page.navigate', {
      url: isBlank ? 'about:blank' : `data:text/html;charset=utf-8,${encodeURIComponent(page)}`,
    })
    if (isBlank) await send('Page.setDocumentContent', { frameId, html: page })
    await pause(300)
    // The world of the extension, apart from that of the page.
    const { executionContextId } = await send('Page.createIsolatedWorld', { frameId, worldName: 'forge' })
    const evaluate = async (expression, contextId) => {
      const { result, exceptionDetails } = await send('Runtime.evaluate', {
        expression,
        contextId,
        returnByValue: true,
        awaitPromise: true,
      })
      if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? 'failed')
      return result.value
    }
    const run = (expression) => evaluate(expression)
    const ask = (order) => evaluate(`(${hands})(${JSON.stringify(order)})`, executionContextId)
    let found
    let expected
    try {
      const seen = await ask({ do: 'look', address: await run('location.href'), most: 150 })
      ;[found, expected] = await test({ ask, run, seen, send })
    } catch (error) {
      ;[found, expected] = [String(error), 'no error']
    }
    const isRight = JSON.stringify(found) === JSON.stringify(expected)
    if (!isRight) failed += 1
    console.log(`${isRight ? 'ok    ' : 'FAILED'} ${name}`)
    if (!isRight) console.log(`  found    ${JSON.stringify(found)}\n  expected ${JSON.stringify(expected)}`)
  }
})
process.exit(failed === 0 ? 0 : 1)
