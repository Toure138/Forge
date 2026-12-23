# Sécurité et texte brut

Détail des conventions du frontend. Les règles essentielles sont dans `frontend/CLAUDE.md`.

## Sécurité côté interface (spec 001)
- **Le serveur est la seule autorité.** L'interface masque les écrans et les choix non permis, mais elle ne protège rien : chaque action reste contrôlée par le backend.
- **Tester des permissions, jamais des rôles** : `organization.permissions.includes("members:manage")`, et non `role === "admin"`. Seul `lib/roles.ts` connaît la correspondance rôle → permission de gestion, pour filtrer les listes déroulantes. Pour une base, ce sont ses `permissions` (`kb:read`, `kb:write`, `kb:manage`, renvoyées par `GET /knowledge-bases/{id}`), jamais son rôle affiché.
- **Jeton CSRF** : obtenu par `GET /api/auth/session`, gardé **en mémoire du module** `lib/api.ts` (jamais `localStorage` ni `sessionStorage`), ajouté par `request()` en `X-CSRF-Token` sur toute méthode non sûre.
- **Organisation active** : passée **explicitement** (`orgId`) à chaque fonction d'organisation, envoyée en `X-Organization-Id`. Elle est propre à l'onglet. La seule clé `localStorage` autorisée est `forge.activeOrganizationId`, qui sert à choisir l'organisation d'un nouvel onglet et est toujours revalidée contre la liste des organisations.
- **401** : `setOnUnauthenticated` ramène à la page de connexion avec « Votre session a pris fin ».
- **Messages d'erreur** : n'afficher que `messageFor(code)` / `errorMessage(err)`, jamais `error.message` ni un texte brut du serveur (FR-47). Un événement SSE `error` s'affiche aussi avec un message générique.
- **Clés des fournisseurs** : l'écran Modèles ne reçoit que `configured: boolean` par fournisseur ; aucune partie de clé n'existe côté interface.

## Texte brut (spec 004, constitution XII ; `RichText`, spec 012)
- **Tout texte venu du serveur** (réponse, brouillon, passage, nom de document, nom de base, titre, email) est rendu comme **texte React** (`{text}`) : jamais `dangerouslySetInnerHTML`, jamais de rendu HTML, jamais un `<img>` ni un `<a href>` construit depuis ce texte. Une image ou un lien écrit dans une réponse reste du texte.
- **Mise en forme : seulement par `RichText`**, et seulement pour le résultat de l'Analyste (FR-10). Il connaît quatre formes, rendues en éléments React : titres (`#` devient `h3`, sous la demande qui est un `h2`), listes, tableaux et gras. Tout le reste (lien, image, HTML) reste du texte, tel qu'il est écrit. Un bloc de code n'est pas reconnu : ses lignes sont lues comme les autres. `rag`, l'assistant et les agents configurés restent en texte brut. Ne pas y ajouter une forme qui porte une adresse.
- `RichText` lit un texte non fiable et parfois long : analyse linéaire, sans expression régulière à retour en arrière coûteux, profondeur des listes bornée. Un tableau dont une ligne a trop de cases reste en texte : une case sous la mauvaise colonne serait une fausse comparaison.
- Seuls les marqueurs `[n]` d'une citation **vérifiée** deviennent des boutons (`CitedText`, partagé par `AnswerText` et `RichText`) ; tout autre texte entre crochets reste du texte.
- Une citation affiche le numéro, le nom et l'adresse reçus avec `final`, mais **jamais son texte** tant qu'elle n'est pas ouverte : chaque ouverture appelle `openCitation` (droits revérifiés, aucun cache) et affiche le passage relu, ou le message de `document_deleted` / `access_removed` sans texte.
- Le seul lien créé est celui de `saveBlob` (téléchargement d'un original reçu en `Blob`), ajouté hors de React, cliqué puis retiré.
- Les tests le prouvent avec des contenus piégés (balises, images et liens distants) : aucun élément créé et aucune requête émise (la garde « requête non simulée » de `src/test/setup.ts`).
