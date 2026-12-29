/**
 * Reads witness pages with the real `readPage` in a real Chrome, without a window (spec 042, T018):
 * jsdom has no layout, so that what is hidden is only known here. A few seconds, by hand, from
 * `frontend/`:
 *
 *     node src/extension/runReadPage.mjs
 */
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as pause } from 'node:timers/promises'
import { inspectPage, readPage } from './readPage.ts'

const BROWSERS = [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
]
const HIDDEN = 'position:absolute;'

/** Whatever says NON must not be read; `expected` is the whole text. */
const PAGES = [
  {
    name: 'masqué',
    html: `<p>Vu 1</p>
      <p style="display:none">NON</p><p style="visibility:hidden">NON <b style="visibility:visible">Vu 2</b></p>
      <div style="opacity:0"><p>NON</p></div><p hidden>NON</p><p style="font-size:0">NON</p>
      <details><summary>Vu 3</summary>NON</details><details open><summary>Vu 4</summary>Vu 5</details>
      <p style="${HIDDEN}left:-9999px">NON</p><p style="${HIDDEN}top:-500px">NON</p>
      <span style="${HIDDEN}width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)">NON</span>
      <div style="height:0;overflow:hidden">NON</div><div style="content-visibility:hidden">NON</div>
      <p style="display:contents">Vu 6</p><template>NON</template><dialog>NON</dialog>
      <div style="height:3000px"></div><p>Vu 7, plus bas</p>`,
    expected: 'Vu 1\nVu 2\nVu 3\nVu 4\nVu 5\nVu 6\nVu 7, plus bas',
  },
  {
    name: 'saisi',
    html: `<label>Nom <input value="NON"></label><textarea>NON</textarea>
      <div contenteditable>NON<p>NON</p></div><div contenteditable="plaintext-only">NON</div>
      <div role="textbox">NON</div><select><option>NON</option></select>
      <button>Envoyer</button><svg><text>NON</text></svg><iframe srcdoc="NON"></iframe>`,
    expected: 'Nom Envoyer',
  },
  {
    name: 'mise en page',
    html: `<table><tr><td>Mai</td><td>40</td></tr><tr><td>Juin</td><td>50</td></tr></table>
      <ul><li>un<li>deux</ul><pre>a\n  b</pre>ligne<br>suivante`,
    expected: 'Mai\t40\nJuin\t50\nun\ndeux\na\n  b\nligne\nsuivante',
  },
  {
    name: 'composants',
    html: `<x-a><b slot="s">placé</b></x-a><script>
      document.querySelector('x-a').attachShadow({ mode: 'open' }).innerHTML =
        '<p>dedans</p><slot name="s">NON</slot><input value="NON">'</script>`,
    expected: 'dedans\nplacé',
  },
  {
    name: 'sélection',
    html: `<p>NON <span id="s">choisi</span> NON</p><textarea>NON</textarea><script>
      getSelection().selectAllChildren(document.getElementById('s'))</script>`,
    expected: 'choisi',
  },
  {
    name: 'sélection dans un champ : la page, sans le champ',
    html: `<p>Vu</p><textarea>NON</textarea><script>
      document.querySelector('textarea').focus(); document.querySelector('textarea').select()</script>`,
    expected: 'Vu',
  },
  { name: 'mot de passe', html: '<input type="password">', signs: { password: true, card: false } },
  {
    name: 'carte dans un cadre',
    html: '<iframe src="https://js.stripe.com/v3/"></iframe>',
    signs: { password: false, card: true },
  },
]

const path = BROWSERS.find((candidate) => existsSync(candidate))
if (path === undefined) throw new Error('No Chrome nor Edge found.')
const profile = mkdtempSync(join(tmpdir(), 'forge-read-'))
const browser = spawn(
  path,
  [
    '--headless=new',
    '--remote-debugging-pipe',
    `--user-data-dir=${profile}`,
    '--no-first-run',
    '--disable-extensions',
    '--disable-background-networking',
    '--host-resolver-rules=MAP * ~NOTFOUND', // nothing is loaded from anywhere
    'about:blank',
  ],
  { stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'] },
)
const waiting = new Map()
let received = ''
let last = 0
browser.stdio[4].on('data', (data) => {
  received += data
  for (let end = received.indexOf('\0'); end >= 0; end = received.indexOf('\0')) {
    const { id, result, error } = JSON.parse(received.slice(0, end))
    received = received.slice(end + 1)
    waiting.get(id)?.(error === undefined ? result : Promise.reject(new Error(error.message)))
    waiting.delete(id)
  }
})
const send = (method, params = {}, sessionId = undefined) =>
  new Promise((resolve) => {
    waiting.set(++last, resolve)
    browser.stdio[3].write(`${JSON.stringify({ id: last, method, params, sessionId })}\0`)
  })

let failed = 0
try {
  const { product } = await send('Browser.getVersion')
  console.log(product)
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' })
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
  const run = async (expression) =>
    (await send('Runtime.evaluate', { expression, returnByValue: true }, sessionId)).result.value
  for (const { name, html, expected, signs } of PAGES) {
    const page = `<!doctype html><title>Témoin</title><body>${html}`
    const url = `data:text/html;charset=utf-8,${encodeURIComponent(page)}`
    await send('Page.navigate', { url }, sessionId)
    await pause(400)
    const found = signs
      ? await run(`(${inspectPage})()`)
      : (await run(`(${readPage})(location.href, 60000)`))?.text
    const isRight = JSON.stringify(found) === JSON.stringify(signs ?? expected)
    if (!isRight) failed += 1
    console.log(`${isRight ? 'ok    ' : 'FAILED'} ${name}`)
    if (!isRight) console.log(`  read     ${JSON.stringify(found)}`)
    if (!isRight) console.log(`  expected ${JSON.stringify(signs ?? expected)}`)
  }
  await send('Browser.close')
} finally {
  browser.kill()
  await pause(500) // the browser lets go of its files
  try {
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
  } catch {
    console.error(`Left behind: ${profile}`)
  }
}
process.exit(failed === 0 ? 0 : 1)
