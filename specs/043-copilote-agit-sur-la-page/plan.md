---
spec: "043"
status: planned
created: 2026-12-30
---

# Plan 043 — Le copilote agit sur la page

> ADR : [ADR-0036](../../docs/adr/0036-le-copilote-agit-sur-la-page.md). Part de `feat/045-envois-selon-une-regle` (documents seulement). Migration `0039`.

## Approche

### P1. Regarder

Quand la personne partage une page (geste de la 042) et que l'action est permise sur ce site, l'extension relève aussi ses éléments, avec la **même** lecture. Une seule fonction injectée, `hands`, porte tous les gestes : `look`, `mark`, `act`, `form`, `undo`, `forget`. Son état vit dans le monde isolé de l'extension, que la page ne lit pas.

- 150 éléments au plus, visibles, numérotés : genre (`text`, `long_text`, `number`, `date`, `choice`, `check`, `button`), nom, options, vide ou rempli. **Jamais ce qui est déjà écrit** dans un champ : cela reste dans le panneau.
- Visible veut dire : dessiné, opacité réelle suffisante, au moins 4 pixels de côté, dans la page, et non recouvert quand il est à l'écran.
- « Voir ce qui part » montre aussi ces éléments.

### P2. Proposer (serveur)

`POST /copilot/actions`, un seul appel à un modèle, agent caché `hands`, outil `ProposeActions`, une seule reprise si la réponse est inutilisable.

- Entrée : la demande, la page, les éléments, 0 à 10 bases **standard**. Une base confidentielle refuse la demande (FR-15) : 409 `copilot_actions_confidential`.
- Les passages viennent de la recherche habituelle, avec les droits du moment et Drive en direct. La recherche part de la demande seule.
- Contrôle, tout ou rien : 1 à 10 gestes, élément connu et non interdit, genre permis pour cet élément, un seul geste par champ, option existante, longueur.
- **Origine, vérifiée par le code** : `person`, la valeur est mot pour mot dans la demande ; `page`, dans le texte partagé ; `document`, dans le passage cité ; `written`, texte rédigé, dans un champ de texte seulement, sans nombre de trois chiffres ou plus, adresse, lien ni e-mail qui ne serait pas dans la demande ou un passage. Dates et nombres se comparent par leur valeur. Une option ou une case ont pour origine la demande, un passage, ou la page.
- « À signaler » : la valeur vient de la page, ou le nom du champ n'a aucun mot commun avec la demande ni avec le passage cité, sauf si la demande parle du formulaire entier.
- `by_hand` : les éléments interdits que la demande visait. L'écran dit « À faire vous-même : « Payer » ».

### P3. Ce qui est interdit, ce qui engage (extension)

`rules.ts`, pur, appliqué à toute proposition, et de nouveau juste avant le geste :

- `forbidden(element)` : mot de passe, code reçu, carte, compte bancaire, fichier, test « robot » ; payer, signer, accepter, supprimer, partager, sécurité du compte, télécharger, déposer ; lien vers un autre site. Par genre, `autocomplete` et mots, en français et en anglais, sans accents.
- `forbiddenValue(value)` : numéro de carte (Luhn) ou IBAN, dans n'importe quel champ.
- `engages(element)` : vrai, sauf un onglet, un dépliant ou un tri reconnus, hors formulaire d'envoi, avec un nom, sans mot qui engage. Un champ avec `onchange` écrit dans la page engage aussi.

### P4. Montrer et approuver

La liste dans le panneau : numéro, nom, ancienne et nouvelle valeur, origine (avec l'extrait du document), signalement. La personne corrige une valeur (l'origine devient « Vous ») ou retire un geste. Les éléments sont entourés et numérotés dans la page, sans aucune valeur (ADR-0036, point 6). « Remplir N champs » donne l'accord et, au premier usage, demande à Chrome l'accès au site.

### P5. Faire

Un geste à la fois : onglet actif, même adresse, droit du site, règles, même élément, mêmes nom et valeur de départ, visible **au centre de l'écran** et non recouvert. Puis relecture : « Fait », « Refusé par la page », « Incertain ».

- Toute frappe ou clic réel (`isTrusted`) de la personne dans la page, un changement d'onglet ou « Arrêter » interrompt avant le geste suivant.
- Ce qui engage vient à la fin. Pour chacun, une confirmation : texte du bouton, site, et la liste des champs du formulaire avec leur valeur, lue à cet instant. Après le clic : « Clic fait », et ce que la page affiche de nouveau dans une zone d'annonce, entre guillemets. Jamais refait.
- « Remettre comme avant » rend les anciennes valeurs, tant qu'aucun clic qui engage n'a été fait.
- À la fin, tout est oublié. Une autre demande exige un nouveau geste sur l'icône, comme toute lecture (042).

### P6. Droits et réglages (migration 0039)

| Table | Changement |
|---|---|
| `organizations` | `copilot_acts boolean`, faux par défaut |
| `copilot_action_sites` (**nouvelle**) | comme `copilot_forbidden_sites` : RLS forcé, 200 au plus. Un site vaut pour **lui seul**, sans ses sous-domaines ; `www.` retiré |
| `copilot_links` | `may_act boolean`, faux par défaut, fixé à la création |
| `conversation_messages` | issue `acted` |

- Permission `copilot:act` : Propriétaire, Admin, Membre. Le lien doit porter `may_act` : 403 `copilot_link_cannot_act`, avec « Reliez de nouveau ce navigateur ».
- Le serveur refuse, dans cet ordre : lien, permission, copilote coupé, actions coupées, site interdit, site hors liste, bases. L'extension refuse les mêmes, avant toute lecture des éléments.
- La fiche de support gagne le réglage, pas la liste.

### P7. Garder

`POST /copilot/actions/done` reçoit des **nombres** : champs remplis, choix, cases, clics, confirmations, refus, incertains, et comment cela a fini. Forge écrit alors l'échange de l'historique : « Action sur une page », « 6 champs remplis, 1 envoi confirmé ». Ni la demande, ni le site, ni une valeur.

- `agent.run` (agent `hands`) à la proposition ; `copilot.acted` à la fin ; `organization.copilot_actions_changed` pour le réglage et le nombre de sites.
- Sans ce second appel (panneau fermé), rien n'est écrit dans l'historique : le journal garde la proposition.

## Contrat API

| Méthode | Chemin | Accès | Corps et réponse |
|---|---|---|---|
| POST | `/copilot/actions` | lien `may_act`, `copilot:act` | `{question, page, elements, knowledge_base_ids, model_id}` → `{actions: [{element, kind, value, origin, source, flagged}], by_hand, model}` |
| POST | `/copilot/actions/done` | lien `may_act`, `copilot:act` | nombres et `ending` → 204 |
| GET | `/copilot/setup` | lien | gagne `acts`, `may_act`, `action_sites` |
| POST | `/copilot/links` | session | gagne `may_act` |
| GET, PUT | `/organization/copilot/actions` | `copilot:manage` | `{enabled, sites}` |

Erreurs : 403 `copilot_actions_off`, `copilot_link_cannot_act`, `copilot_site_not_listed` ; 409 `copilot_actions_confidential` ; 502 `copilot_no_proposal`.

## Conformité à la constitution

| Principe | Réponse |
|---|---|
| III | Modèle factice ; pages fictives, dans un vrai Chrome sans fenêtre pour ce que jsdom ne voit pas |
| IV | Un accord sur la liste, puis un par clic qui engage ; les règles sont du code |
| V | `ranked_model` puis `get_chat_model` |
| VII | Aucune dépendance, un seul point d'injection |
| X, XI | Table avec RLS forcé et test de fuite ; droits relus à chaque appel |
| XII | Page, éléments et passages dans des zones échappées ; un modèle qui obéit à la page ne peut proposer que des gestes contrôlés puis montrés |

## Écarts proposés à la spec

1. **FR-6** : l'ancienne et la nouvelle valeur sont dans le panneau, pas dans la page (ADR-0036, point 6).
2. **FR-4** : une demande dont tout est interdit rend zéro geste et « À faire vous-même ».
3. Les cases dessinées par le site (case réelle cachée) ne se cochent pas : FR-17 l'emporte.

## Tests par critère

| AC | Test |
|---|---|
| AC-1 | `api/test_copilot_actions.py`, `extension/useHands.test.tsx` |
| AC-2 | `agents/test_hands.py` |
| AC-3 | `useHands.test.tsx`, `runHands.mjs` |
| AC-4, AC-5 | `extension/rules.test.ts` (les 40 boutons, chaque geste interdit) |
| AC-6, AC-7, AC-9 | `extension/hands.test.ts`, `runHands.mjs` (pages piégées dans Chrome) |
| AC-8 | `api/test_copilot_actions.py` |
| AC-10 | `manifest.test.ts`, `api/test_copilot_actions.py`, `api/test_copilot_links.py`, matrice des permissions |
| AC-11 | `api/test_copilot_actions_leaks.py`, `useHands.test.tsx` |
| AC-12 | `HandsPanel.test.tsx`, parcours |

`api/test_copilot_actions*.py` et `agents/test_hands.py` rejoignent `SECURITY`.

## Risques

| Risque | Réponse |
|---|---|
| Le monde isolé ne garde pas son état entre deux injections | T001 le vérifie dans Chrome avant le reste |
| Une page réécrit le champ juste après | Relecture : « Refusé par la page » |
| Un champ d'un cadre d'un autre site | Jamais vu : seul le cadre principal est lu |
| La fenêtre d'accord de Chrome ne se teste pas sans fenêtre | Vérifiée par l'utilisateur, au premier essai réel |

Aucune dépendance nouvelle.
