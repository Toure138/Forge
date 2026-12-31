// Plays the journeys in the browser already installed (Edge or Chrome: nothing is downloaded), on a
// phone and on a computer, against the real application with fake services. Started by
// `scripts/demo.ps1`. Exit code: 0 if every journey ended.
//   a name  plays only the journeys named (`node demo/run.mjs cle`).
//   --open  instead, opens Forge in a window, signed in as an owner, until it is closed or Enter.

import { spawn } from 'node:child_process'
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { createServer as listen } from 'node:net'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium } from 'playwright-core'
import { createServer } from 'vite'
import { journeys } from './journeys.mjs'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const out = join(root, 'demo', 'results')
const DEVICES = {
  téléphone: { viewport: { width: 390, height: 740 }, hasTouch: true, colorScheme: 'light' },
  ordinateur: { viewport: { width: 1440, height: 900 }, colorScheme: 'dark' },
}

const freePort = () =>
  new Promise((resolve, reject) => {
    const server = listen()
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address()
      server.close(() => resolve(port))
    })
  })

// Nothing leaves this computer. The routes of a page do not see where a redirection goes.
const args = ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost']

async function browser(headless) {
  for (const channel of ['msedge', 'chrome'])
    try {
      return await chromium.launch({ channel, headless, args })
    } catch {
      // The next one.
    }
  throw new Error('Edge ou Chrome doit être installé.')
}

async function until(answers, isOver, seconds = 120) {
  for (let i = 0; i < seconds * 2; i++) {
    if (isOver()) break
    try {
      if ((await fetch(answers)).status < 500) return
    } catch {
      // Not yet.
    }
    await new Promise((resolve) => setTimeout(resolve, 500))
  }
  throw new Error("Le serveur de démonstration n'a pas démarré : voir ci-dessus.")
}

async function signedIn(app, world, who, options) {
  const context = await app.newContext({ ...options, locale: 'fr-FR' })
  await context.addCookies([
    { name: 'forge_session', value: world.sessions[who], domain: 'localhost', path: '/' },
  ])
  await context.addInitScript(
    (id) => localStorage.setItem('forge.activeOrganizationId', id),
    world.organization,
  )
  await context.route(
    (url) => url.hostname !== 'localhost',
    (route) => route.abort(),
  )
  return context
}

async function played(app, origin, world, journey, device) {
  const context = await signedIn(app, world, journey.who, DEVICES[device])
  const page = await context.newPage()
  page.setDefaultTimeout(30_000)
  const problems = []
  page.on('pageerror', (error) => problems.push(error.message))
  const done = { actions: 0, images: 0 }
  const shot = async (name) => {
    const tooWide = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    if (tooWide > 0) problems.push(`${name} : déborde de ${tooWide} px`)
    done.images += 1
    const file = `${journey.name}-${device}-${done.images}-${name}.png`
    await page.screenshot({ path: join(out, file), animations: 'disabled' })
  }
  const act = async (action) => {
    await action()
    done.actions += 1
  }
  const click = (role, name, where = page) =>
    act(() =>
      where.getByRole(role, { name, exact: typeof name === 'string' }).last().click(),
    )
  const type = (label, text) =>
    act(() => page.getByRole('textbox', { name: label, exact: true }).fill(text))
  let start = 0
  try {
    await page.goto(origin)
    await page.getByRole('textbox', { name: 'Message' }).waitFor()
    start = performance.now()
    await shot('accueil')
    await journey.play({ page, click, type, act, shot, isPhone: device === 'téléphone' })
  } catch (error) {
    problems.push(error.message.split('\n')[0])
    await page.screenshot({ path: join(out, `${journey.name}-${device}-ECHEC.png`) })
  }
  const seconds = Math.round((performance.now() - start) / 100) / 10
  await context.close()
  return { parcours: journey.title, appareil: device, actions: done.actions, seconds, problems }
}

const isOpen = process.argv.includes('--open')
const named = process.argv.slice(2).filter((one) => !one.startsWith('--'))
const chosen = journeys.filter((one) => named.length === 0 || named.includes(one.name))
const folder = await mkdtemp(join(tmpdir(), 'forge-demo-'))
const worldFile = join(folder, 'world.json')
if (!isOpen) {
  await rm(out, { recursive: true, force: true })
  await mkdir(out, { recursive: true })
}
const [apiPort, webPort] = [await freePort(), await freePort()]
const origin = `http://localhost:${webPort}`
const server = spawn(
  'uv',
  ['run', 'python', '-m', 'tests.demo.serve', String(apiPort), origin, worldFile],
  { cwd: join(root, '..', 'backend'), stdio: ['pipe', 'inherit', 'inherit'] },
)
let isOver = false
const ended = new Promise((resolve) => {
  server.once('error', () => resolve((isOver = true)))
  server.once('exit', () => resolve((isOver = true)))
})
let web
let app
const results = []
try {
  web = await createServer({
    root,
    logLevel: 'error',
    cacheDir: join(folder, 'vite'),
    server: {
      port: webPort,
      strictPort: true,
      host: 'localhost',
      proxy: { '/api': `http://127.0.0.1:${apiPort}` },
    },
  })
  await web.listen()
  await until(`http://127.0.0.1:${apiPort}/api/auth/session`, () => isOver)
  const world = JSON.parse(await readFile(worldFile, 'utf8'))
  app = await browser(!isOpen)
  for (const journey of isOpen ? [] : chosen)
    for (const device of Object.keys(DEVICES)) {
      const result = await played(app, origin, world, journey, device)
      results.push(result)
      const said = result.problems.length > 0 ? `ÉCHEC : ${result.problems.join(' ; ')}` : 'réussi'
      console.log(
        `${result.parcours}, ${device} : ${said}, ${result.actions} actions, ${result.seconds} s`,
      )
    }
  if (isOpen) {
    const context = await signedIn(app, world, 'admin', { viewport: null })
    const page = await context.newPage()
    await page.goto(origin)
    console.log('Forge est ouvert avec des données fictives. Fermez la fenêtre, ou Entrée, pour finir.')
    await new Promise((resolve) => {
      process.stdin.once('data', resolve)
      page.once('close', resolve)
      app.once('disconnected', resolve)
    })
  } else {
    await writeFile(join(out, 'results.json'), JSON.stringify(results, null, 2))
    console.log(`Images : ${out}`)
  }
} finally {
  await app?.close()
  await web?.close()
  server.stdin.on('error', () => {})
  server.stdin.end()
  await ended
  await rm(folder, { recursive: true, force: true })
}
process.exit((isOpen || results.length > 0) && results.every((one) => one.problems.length === 0) ? 0 : 1)
