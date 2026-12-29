# Frontend : conventions

React 19 · TypeScript (strict) · Vite 8 · Tailwind v4 · Vitest + Testing Library · oxlint · pnpm. Toutes les commandes se lancent depuis `frontend/`.

Ce fichier contient les règles à respecter dans toute modification. Les détails sont dans `docs/frontend/`.

## À lire avant de toucher à…

| Sujet | Fichier (depuis la racine) |
|---|---|
| Où se trouve quoi dans `src/`, proxy Vite | `docs/frontend/structure.md` |
| Session, CSRF, organisation active, texte brut, réponses mises en forme, liens, citations | `docs/frontend/securite.md` |
| Écran Modèles, choix du modèle, codes d'erreur des modèles, `StreamEvent` | `docs/frontend/modeles.md` |
| Bases, dépôt, membres, chat RAG, agents configurés, citations, journal, recherche | `docs/frontend/bases-de-connaissances.md` |
| Google Drive | `docs/frontend/drive.md` |
| Tests, minuteurs, accessibilité, style | `docs/frontend/regles.md` |

Lis le fichier du sujet **avant** la première modification, pas après un échec.

## Sécurité (jamais d'exception)

- **Le serveur est la seule autorité** : l'interface masque, elle ne protège rien.
- **Permissions, jamais des rôles** : `organization.permissions.includes("…")`, ou les `permissions` `kb:*` d'une base, ou `is_owner` pour un agent configuré. Seul `lib/roles.ts` connaît les rôles.
- **Texte brut** : tout texte venu du serveur ou de Google est du texte React (`{text}`). Jamais `dangerouslySetInnerHTML`, HTML, `<img>` ni `<a href>` construits depuis ce texte. Aucune image distante. Mise en forme seulement par `Answer` (`features/answer/`), pour la réponse d'un modèle. Un lien de réponse est un bouton, ouvert après confirmation (`LinkDialog`). Seuls autres liens : `saveBlob`, « Ouvrir dans Drive » (`driveOpenUrl`, identifiant validé) et « Ouvrir dans Google Docs / Sheets » (`exportFileUrl` : adresse refaite sur `docs.google.com` depuis un identifiant validé, du type demandé, sinon aucun lien).
- **Citations** : seuls les marqueurs `[n]` vérifiés deviennent des boutons, jamais dans un code ni une formule (`zones.ts`, même règle que `rag/zones.py`). Le passage n'est jamais affiché avant l'ouverture, et chaque ouverture appelle `openCitation`, sans cache.
- **Brouillon** : le texte de `token` n'est pas vérifié. `final` le remplace ; sans `final` valide, il est effacé et une erreur s'affiche. Après « Arrêter », il est effacé aussi ; seul le texte de l'assistant reste.
- **CSRF** : jeton en mémoire de `lib/api.ts` seulement. La seule clé `localStorage` autorisée est `forge.activeOrganizationId`.
- **Organisation active** : passée explicitement (`orgId`) à chaque fonction d'organisation.
- **Erreurs** : seulement `messageFor(code)` / `errorMessage(err)`, jamais `error.message` ni un texte brut du serveur. Tout nouveau code reçoit son message français dans `lib/errors.ts`.
- **Drive, aucun oracle** : ne jamais dire ni laisser deviner qu'un fichier est exclu, même devant une liste vide. Navigation vers l'adresse fixe `/api/drive/authorize`, jamais vers une adresse reçue ; l'autorisation d'envoi (022) s'ouvre dans une fenêtre à part sur l'adresse fixe `/api/drive/export-authorize`, et la page relit l'autorisation (2 s, 5 min au plus) sans jamais renvoyer seule un envoi refusé.
- **Journal** : une entrée `document.*` ou `agent.*` n'affiche que ses clés connues ; les champs `drive_*` d'une entrée d'usage ne s'affichent jamais.
- **Clés des fournisseurs** : l'interface ne connaît que `configured: boolean`.

## Architecture

- Chaque appel au backend passe par `lib/api.ts`, avec une adresse `/api/...` sans hôte. Ses types reflètent exactement `backend/app/schemas/` : une modification de l'un impose l'autre dans la même tâche.
- Les événements SSE sont typés par `StreamEvent` et validés à la lecture ; un événement mal formé est ignoré en entier.
- L'état d'une fonctionnalité vit dans un hook (`useX`), et le composant l'affiche. Pas de routeur ni de cache de requêtes (constitution VII).
- `model_id` et les bases ne sont envoyés qu'au premier message d'une conversation. Le serveur décide.
- Pas de `any`, pas de `!` non justifié. Fins de ligne LF.

## Tests et accessibilité

- Tester le comportement visible (`getByRole`, `getByLabelText`, `findByText`). `mockFetch` et `callsTo` (`src/test/fetch.ts`) : une requête non simulée fait échouer le test.
- Tout test qui affiche le chat simule `GET /api/agents/assistant/models` (avec `agents:use`) et `GET /api/configured-agents` (avec `configured_agents:use`).
- Temps : minuteurs simulés (`vi.useFakeTimers()`), jamais d'attente réelle.
- **Garde vue rouge** : un test nouveau échoue d'abord, au besoin par une mutation temporaire du code, restaurée, vérifiée par empreinte et notée au Journal de la tâche.
- Textes visibles en français. Clavier complet : onglets WAI-ARIA, labels, `role="status"`, focus rendu après une navigation ou une fermeture.

## Commandes

```powershell
pnpm dev                                   # /api est redirigé vers le backend (:8000)
pnpm lint ; pnpm typecheck ; pnpm test     # tous verts avant de dire « fini »
pnpm add <pkg>                             # jamais npm ni yarn
```

- **Historique (014)** : recherche dans le titre envoyée en corps JSON ; réponse masquée sans
  contenu ; reprise avec l'identifiant fixé par le serveur. Toujours du texte React.
- **Fichiers joints (017)** : niveau jamais présélectionné, rien n'est envoyé avant « Joindre » ;
  refus par `messageFor` avec `purpose: 'attachment'` ; noms en texte React.
- **Aperçus (028)** : le seul `<img>` est `previews/PreviewImage`, rempli par `fetchPreview` ; jamais
  d'adresse dans `src`, aucune mémoire entre deux affichages.
- **Champ de message et couleurs (016)** : ce qui complète une question va dans « Ajouter »
  (`Composer`), et ce qui est choisi reste visible ; seulement les couleurs de `index.css`, sur tous
  les écrans (`styles.test.ts`).
- **Extension du copilote (042)** : `src/extension/`, construite par `pnpm build:extension`. Une lecture par geste ; le
  texte de la page reste dans l'état de React, jamais dans `chrome.storage` ; aucune permission de plus sans ADR.
