# Revue de la spec 016 : une interface plus simple, d'un même style partout

**Verdict : prête.** Relecture du 2026-12-29 : chaque critère face à ses tests, puis un parcours au navigateur.

| Critère | Preuve | État |
| --- | --- | --- |
| AC-1 | `ChatPanel.test.tsx` (question, champ, modèle ; le même champ garde le focus) ; vu au navigateur | Prouvé |
| AC-2 | `Composer.test.tsx`, `ChatPanel.test.tsx` (assistant, « Documents », Analyste, sans `attachments:add`, sans bases, serveur externe), `ConfiguredConversation.test.tsx` (Dave), `HistoryConversation.test.tsx` | Prouvé |
| AC-3 | `Composer.test.tsx` | Prouvé |
| AC-4 | `ChatPanel.test.tsx` | Prouvé |
| AC-5 | `mention.test.ts`, `ChatPanel.test.tsx` ; vu au navigateur | Prouvé |
| AC-6 | `App.test.tsx`, `RecentConversations.test.tsx` | Prouvé, avec la garde d'un agent non enregistré ; un dépôt en cours passe par le même code |
| AC-7 | `RecentConversations.test.tsx` | Prouvé |
| AC-8 | `styles.test.ts` | Prouvé |
| AC-9 | `styles.test.ts` (contrastes des couleurs communes) ; 24 écrans aux deux largeurs et dans les deux thèmes ([captures](captures/)) | Prouvé, sauf un vrai lecteur d'écran |
| AC-10 | Aucun fichier de `backend/` dans les commits de la 016 ; tests de permissions de l'interface verts | Prouvé |

## Parcours au navigateur

Version construite, vrai serveur, base jetable, modèles factices. Carole puis Alice.

- 24 écrans par combinaison : aucun défilement horizontal de la page, aucune erreur dans la console, aucune requête hors de Forge.
- Sur chaque écran, un script compare chaque texte à son fond : aucun sous 4,5:1 (3:1 pour les grands titres), hors éléments désactivés.
- Écrire deux lignes, choisir « Documents » par « @doc », fermer « Ajouter » par Échap et envoyer, au clavier : le texte et le focus restent. Une case a été cochée à la souris. Le champ descend sans se décaler sur le côté.

## Pas vu

- Un vrai lecteur d'écran, un téléphone réel, un clavier de composition (Asie) : prouvé par un test seulement.
- Firefox et Safari. Sans `field-sizing`, le champ garde une ligne et défile.
- Des noms d'agents ou de bases très longs dans « @ » et sous le champ : coupés par le style, non regardés.

## Écarts

- Les tableaux larges (Membres, Journal, Modèles) défilent dans leur cadre à 360 px, comme avant : hors périmètre (Q6).

## Clôture

**Contrôle complet du 2026-12-29 : vert** sur `828f7c1`, le code fusionné : format, ruff, mypy, scripts d'infra, 6 813 tests backend (60 sautés : essais `live`, `models` et `infra`) ; lint, typage et 1 985 tests de l'interface. Un premier passage avait montré 23 échecs backend : 22 attentes de tests en retard et la source d'un résultat scellé, que l'interface rend maintenant telle quelle ; ni fuite, ni droit en trop.
