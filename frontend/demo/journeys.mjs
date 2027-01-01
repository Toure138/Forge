// The journeys of the demonstration (spec 054, FR-15). Each step is what a person does, then waits
// for what they must see: a journey that does not end throws.

const day = (ago) => new Date(Date.now() - ago * 86_400_000).toLocaleDateString('fr-FR')
const SALES = `Date;Client;Article;Montant;Etat
${day(1)};Awa;Riz 25 kg;12500;Payé
${day(2)};Koffi;Huile 5 L;7500;Payé
${day(3)};Moussa;Savon;4000;Annulé
${day(20)};Fatou;Sucre;9000;Payé
`
const notebook = {
  name: 'Cahier de ventes.csv',
  mimeType: 'text/csv',
  buffer: Buffer.from(SALES),
}

const seesTotal = async (page, total) => {
  const answer = page.locator('[data-conversation-thread]')
  await answer.getByRole('button', { name: /Calcul :/ }).first().waitFor()
  await answer.getByText(total).first().waitFor()
}

export const journeys = [
  {
    name: 'assistant',
    title: 'Créer mon assistant',
    who: 'member',
    async play({ page, click, shot }) {
      await click('button', 'Créer mon assistant')
      await click('button', 'Suivre mes ventes')
      await click('button', 'Dans un cahier')
      await page.getByRole('heading', { name: /page de votre cahier/ }).waitFor()
      await shot('question')
      await click('button', 'Prendre un exemple')
      await click('button', 'Continuer')
      await page.getByRole('heading', { name: 'Mes ventes' }).waitFor()
      await shot('proposition')
      await click('button', /vendu cette semaine/)
      await seesTotal(page, /69\s800/) // the example that Forge gives
      await shot('essai')
      await click('button', 'Créer mon assistant')
      await page.getByPlaceholder(/Joignez/).waitFor()
      await shot('cree')
    },
  },
  {
    name: 'fichier',
    title: 'Interroger un fichier temporaire',
    who: 'member',
    async play({ page, click, type, act, shot }) {
      await act(() => page.locator('input[type=file]').first().setInputFiles(notebook))
      await click('button', 'Standard')
      await page.getByText(/Effacé le/).waitFor()
      await shot('joint')
      await type('Message', 'Je veux savoir ce que j’ai vendu cette semaine')
      await click('button', 'Envoyer')
      await seesTotal(page, /20\s000/)
      await shot('reponse')
      await click('button', /Calcul :/)
      await click('button', /^Lignes d'origine/)
      await page.getByText('Awa').first().waitFor()
      await shot('calcul')
    },
  },
  {
    name: 'application',
    title: 'Utiliser une application',
    who: 'member',
    async play({ page, click, type, act, shot }) {
      await type('Message', 'Combien de places au total ?')
      await click('button', 'Utiliser une application')
      await page.getByRole('list', { name: 'Applications' }).waitFor()
      await shot('applications')
      await click('button', /Chercher des données/)
      const dialog = page.getByRole('dialog', { name: 'Données publiques' })
      await act(() => dialog.getByRole('searchbox').fill('marchés'))
      await act(() => page.keyboard.press('Enter'))
      await click('button', /Marchés de plein air/, dialog)
      await click('button', /^Voir.*marches-2026/, dialog)
      await dialog.getByRole('region', { name: 'Premières lignes' }).waitFor()
      await shot('apercu')
      await click('button', /^Utiliser ce fichier/, dialog)
      await page.getByText(/Fichiers joints \(1\)/).waitFor()
      await click('button', 'Envoyer')
      await seesTotal(page, /100/)
      await shot('reponse')
    },
  },
  {
    name: 'serveur',
    title: 'Brancher un serveur MCP',
    who: 'admin',
    async play({ page, click, act, shot, isPhone }) {
      if (isPhone) await click('button', /menu/i)
      await click('button', 'Réglages')
      await click('tab', 'Connecteurs')
      await click('button', 'Chercher dans le registre')
      const dialog = page.getByRole('dialog', { name: 'Registre MCP' })
      const servers = dialog.getByRole('list', { name: 'Serveurs du registre' })
      await dialog.getByRole('status').first().waitFor()
      if ((await servers.getByRole('button').count()) === 0)
        await click('button', 'Mettre à jour', dialog)
      await servers.getByRole('button').first().waitFor()
      await shot('registre')
      const name = isPhone ? 'Tickets' : 'Commandes'
      await click('button', new RegExp(`^${name}`), servers)
      await shot('fiche')
      await click('button', 'Ajouter', dialog)
      await act(() => page.getByLabel('Niveau').selectOption('standard'))
      await click('button', 'Enregistrer')
      await page.getByRole('region', { name }).getByText('Connecté').waitFor()
      await shot('connecte')
    },
  },
  {
    name: 'cle',
    title: 'Brancher une application avec une clé, et s\'en servir',
    who: 'admin',
    async play({ page, click, type, act, shot, isPhone }) {
      if (isPhone) await click('button', /menu/i)
      await click('tab', 'Applications')
      const keyed = page.getByRole('list', { name: 'À brancher' })
      await keyed.scrollIntoViewIfNeeded()
      await shot('applications')
      // The second device finds it there.
      const row = keyed.getByRole('listitem').filter({ hasText: 'Notion' })
      if (!(await row.getByText('Connecté').isVisible())) {
        await click('button', /^Brancher.*Notion$/, keyed)
        await act(() => page.getByLabel('Une clé partagée').check())
        await act(() => page.getByLabel('Niveau').selectOption('standard'))
        await act(() => page.getByLabel('Clé', { exact: true }).fill('cle-fictive'))
        await shot('formulaire')
        await click('button', 'Enregistrer')
        const notion = page.getByRole('region', { name: 'Notion' })
        await notion.getByText('Connecté').waitFor()
        await shot('connecte')
        await click('button', 'Ouvrir cet outil', notion)
        await notion.getByText('Outils (1/20 ouverts)').waitFor()
      }
      if (isPhone) await click('button', /menu/i)
      await click('tab', 'Nouvelle discussion')
      await type('Message', 'Cherche le loyer dans mon Notion')
      await click('button', 'Utiliser Notion')
      await shot('notion-choisi')
      await click('button', 'Envoyer')
      await page.getByRole('button', { name: 'Autoriser cet appel' }).waitFor()
      await shot('accord')
      await click('button', 'Autoriser cet appel')
      await page.getByText('900 euros').first().waitFor()
      await shot('reponse')
    },
  },
  {
    name: 'compte',
    title: 'Se connecter à une application avec son compte',
    who: 'admin',
    async play({ page, click, act, shot, isPhone }) {
      // The page of the publisher, in place of the redirection to it.
      await page.context().route('**/api/tool-servers/authorize', async (route) => {
        const sent = await route.fetch({ maxRedirects: 0 })
        const asked = new URL(sent.headers().location)
        const back = new URL(asked.searchParams.get('redirect_uri'))
        back.searchParams.set('code', asked.search.slice(1))
        back.searchParams.set('state', asked.searchParams.get('state'))
        back.searchParams.set('iss', asked.origin)
        return route.fulfill({
          contentType: 'text/html; charset=utf-8',
          body: `<h1>Éditeur fictif</h1><a href="${back.href.replaceAll('&', '&amp;')}">Autoriser</a>`,
        })
      })
      const menu = async (name) => {
        if (isPhone) await click('button', /menu/i)
        await click('tab', name)
      }
      const server = page.getByRole('region', { name: 'Linear' })
      const agreed = async (where) => {
        const opened = page.waitForEvent('popup')
        await click('button', /^Connecter.*Linear$/, where)
        const there = await opened
        await act(() => there.getByRole('link', { name: 'Autoriser' }).click())
      }
      await menu('Applications')
      const list = page.getByRole('list', { name: 'À brancher' })
      const row = list.getByRole('listitem').filter({ hasText: 'Linear' })
      await row.waitFor()
      if (await row.getByRole('button', { name: /^Brancher/ }).isVisible()) {
        await click('button', /^Brancher.*Linear$/, list)
        await act(() => page.getByLabel('Niveau').selectOption('standard'))
        await shot('formulaire')
        await click('button', 'Enregistrer')
        await server.getByText('Chacun avec son compte').waitFor()
        await shot('branche')
      } else {
        // The second device finds it connected: it leaves, then comes back.
        await click('button', /^Gérer.*Linear$/, list)
        await click('button', /^Se déconnecter/, server)
      }
      await agreed(server)
      await server.getByRole('button', { name: /^Se déconnecter/ }).waitFor()
      await server.getByText('Connecté', { exact: true }).waitFor()
      await shot('connecte')
    },
  },
  {
    name: 'mission',
    title: 'Quitter une mission au travail, puis la retrouver',
    who: 'member',
    async play({ page, click, type, act, shot, isPhone }) {
      await act(() => page.getByRole('combobox', { name: 'Assistant' }).selectOption('mission'))
      await act(() => page.getByRole('checkbox', { name: /^Contrats/ }).check())
      await type('Message', 'Résume le préavis du bail')
      await click('button', 'Envoyer')
      await click('button', 'Approuver et lancer')
      const atWork = page.getByRole('region', { name: 'Mission en cours' })
      await atWork.waitFor()
      await act(() => page.reload())
      if (isPhone) {
        // Somewhere else until it is over.
        await page.getByText('Votre mission est terminée').waitFor()
        await shot('terminee')
        await click('button', 'Voir')
        await page.getByText('Votre mission est terminée').waitFor({ state: 'detached' })
      } else {
        const recent = page.getByRole('list', { name: 'Conversations récentes' })
        await recent.getByRole('button', { name: /mission en cours$/ }).waitFor()
        await shot('reperee')
        await click('button', /mission en cours$/, recent)
        await atWork.waitFor()
        await shot('reprise')
      }
      await page.getByText(/Information relevée/).first().waitFor()
      await shot('resultat')
    },
  },
]
