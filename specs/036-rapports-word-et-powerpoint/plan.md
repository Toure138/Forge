---
spec: "036"
status: planned
created: 2026-12-30
---

# Plan 036 — Rapports Word et présentations PowerPoint

> **Cadre** : [spec](spec.md), [plan 035](../035-calculs-exacts-et-excel/plan.md) (rien n'est gardé, tout est refait), [plan 022](../022-envoyer-vers-google/plan.md) (sceau d'un résultat de workflow). Aucun nouvel ADR.

## Approche

```
résultat vérifié ──> content.py ──> liste de blocs ──> word.py   ──> check.py (rouvrir, comparer) ──> fichier
 (texte, blocs,      (Markdown,                    └─> slides.py ─┘
  sources, niveau)    sans HTML)
```

- Un paquet `app/result_files/`, sans base de données, sans réseau, sans modèle. Il lit le texte une seule fois en une liste de blocs ; Word et PowerPoint partent de cette même liste.
- Le fichier est fait à chaque demande, avec les droits du moment, et n'est gardé nulle part.
- `python-docx` et `python-pptx` sont déjà installés par Docling ; ils sont **déclarés** dans `pyproject.toml`. Aucune installation nouvelle.

## Décisions

### P1. D'où vient le résultat

| Résultat | Source | Contrôle |
|---|---|---|
| Analyste, Mission | relu en base par `conversation_reading`, comme à la réouverture d'une conversation | auteur seul, conversation non expirée, chaque source relue (Drive en direct) |
| Workflow | renvoyé par le navigateur, avec le sceau de la 022 | sceau, exécution, bases et documents cités relus, comme un envoi vers Google |

Les titres des sources viennent toujours de la base, jamais du navigateur. Une réponse cachée ne donne rien : 409 `result_access_lost`.

### P2. Les blocs

`content.py` réutilise la lecture de la 022 (`markdown-it-py`, HTML coupé, formules mises de côté). Blocs : titre, paragraphe, point de liste (niveau, numéro), citation, tableau, code, trait. Un texte est une suite de morceaux : gras, italique, barré, chasse fixe, numéro de source.

- Un lien devient « libellé (adresse) », une image son texte de remplacement.
- **Caractères** : ce que XML refuse et ce qui ne se voit pas (largeur nulle, changement de sens) est écrit `U+202E`, comme dans un bloc de code de l'écran. Les liaisons utiles à l'arabe et aux emojis restent.
- **Sens** : première lettre de chaque bloc, règle de `direction.ts`.

### P3. Word

- Styles Word vrais : Titre, Titres 1 à 3, listes à numérotation propre à chaque liste, ligne d'en-tête répétée, Arial 11. Le modèle vide de la bibliothèque est nettoyé : miniature, XML ajouté, propriétés.
- Pied de page : numéro de page. En-tête : « Confidentiel » si besoin. « Résultat incomplet » sous le titre.
- Section « Sources » : `[n] titre`, et `[n] Calcul : titre` pour un calcul de la 035.

### P4. PowerPoint

- 16:9, Arial, fond blanc. Un titre de niveau 1 ou 2 ouvre une diapositive ; un titre plus bas devient une ligne en gras.
- **Rien ne déborde** : la hauteur de chaque bloc est calculée avec des largeurs de caractères comptées par excès, puis le contenu est réparti. Au plus 6 points par diapositive ; un tableau se coupe entre deux lignes et répète son en-tête ; un point trop long se coupe entre deux mots. Suite : même titre et « (suite) ».
- Les numéros de source sortent du texte et vont en bas de la diapositive : « Sources : 1, 3 ».
- Plus de 25 diapositives : 422 `presentation_too_long`, avec leur nombre.

### P5. Graphiques

Seulement les blocs « prêts » de la 027 et de la 035 : un nombre non retrouvé n'est jamais dessiné. Barres si le bloc les permet, sinon courbe.

- **Barres** : une ligne par nom, un rectangle à l'échelle, la valeur en texte. En Word, le rectangle est une image d'un pixel étirée, dans un tableau sans bord ; en PowerPoint, une forme.
- **Courbe** : une image PNG (Pillow) qui ne contient que des chiffres ; légende, dates et unité en vrai texte.
- Chaque dessin a son texte de remplacement (« Tableau 2 en barres »). Le tableau suit toujours.

### P6. Rouvrir et comparer

`check.py` rouvre le fichier avec `zipfile` et `lxml`, sans les bibliothèques qui l'ont écrit :

- les textes, dans l'ordre du document, sont exactement ceux des blocs, chacun une fois ;
- seules des parties d'une liste fermée existent ; aucune relation externe, aucun objet, aucune macro, aucun lien, aucun texte caché ; un seul champ permis, le numéro de page ;
- 20 Mo au plus. Sinon 500 `result_file_failed`, rien n'est envoyé, le texte reste à l'écran.

### P7. Une présentation dans une Mission

- `MissionPlan.slides: bool`, proposé par le modèle, montré par le livrable. Le plan est dans son JSON : pas de migration pour cela.
- La consigne de préparation (v4) : Word et PowerPoint sont des boutons sous le résultat, jamais « non possible » ; `slides` si la personne veut une présentation.
- La tâche Rédiger qui donne le résultat reçoit en plus une consigne de forme (v4) : `##` par diapositive, 1 à 6 points courts ou un tableau, 20 diapositives au plus.
- Un texte qui ne suit pas la forme donne quand même un fichier juste : le répartiteur ne suppose rien.

### P8. API

| Route | Corps | Réponse |
|---|---|---|
| `GET /conversations/{id}/messages/{message_id}/file` | — | `ResultFileCheck` : `confidential`, `title` proposé |
| `POST /conversations/{id}/messages/{message_id}/file` | `format`, `title`, `with_sources` | le fichier |
| `GET /workflow-runs/{run_id}/file` | — | `ResultFileCheck` |
| `POST /workflow-runs/{run_id}/file` | `title`, `with_sources`, `result` (scellé) | le Word |
| `PUT /organization/result-files` | `enabled` | `ActiveOrganization` |

- Permissions : `results:download` (Propriétaire, Admin, Membre), `results:manage_export` pour le réglage. Coupé : 403 `result_files_disabled`. Le classeur de la 035 suit la même règle.
- Titre proposé : premier titre du texte, sinon « Résultat » et la date. Jamais la demande. Pour un workflow, dont Forge n'a pas le résultat, `title` est vide et l'écran propose le nom du workflow et la date. Nom du fichier : le titre, sans `\ / : * ? " < > |`, sans point final ni nom réservé par Windows, 120 caractères.
- Les propriétés du fichier restent vides.

### P9. Données

Migration **0031** : `organizations.result_files_enabled boolean NOT NULL DEFAULT true`. Depuis la 0026, `forge_app` a `UPDATE` colonne par colonne : la migration le lui donne pour celle-ci, et `SELECT` à `forge_support`, dont la fiche (031) montre le réglage. `analyses.truncated boolean NOT NULL DEFAULT false` : un texte coupé avant la fin est dit dans le fichier, y compris relu dans l'historique.

### P10. Journal

`result.file_made`, cible `agent` ou `workflow` : `kind` (`word`, `slides`, `excel`), `reason`, `sections`, `slides`, `tables`, `with_sources`. `organization.result_files_changed` : `enabled`. Aucun titre, nom ou contenu.

## Fichiers

| Fichier | Rôle |
|---|---|
| `backend/app/result_files/{content,charts,word,layout,slides,check,names}.py` | paquet pur |
| `backend/app/services/result_files.py`, `conversation_reading.py`, `result_exports.py` | droits, reprise du résultat |
| `backend/app/schemas/result_files.py`, `api/routes/{conversations,workflow_runs,organizations,missions}.py` | contrat |
| `backend/app/agents/mission/{plan,prompts,tasks}.py`, `schemas/missions.py` | présentation |
| `backend/migrations/versions/0031_result_files.py`, `db/tables.py`, `core/authz.py` | réglage |
| `frontend/src/features/files/*`, `lib/{api,errors}.ts`, réglages, journal | écran |

## Tests par critère

| AC | Test |
|---|---|
| 1, 4, 5, 10 | `tests/result_files/test_word.py` |
| 2, 3, 4, 5, 10 | `tests/result_files/test_slides.py` |
| 6 | `tests/result_files/test_check.py`, `test_names.py` |
| 1, 2, 3 | `tests/api/test_result_files.py`, `tests/agents/test_mission_slides.py` |
| 7, 8 | `tests/api/test_result_file_rights.py` (SECURITY) |
| 9 | `tests/api/test_result_file_logs.py` (SECURITY) |
| 1, 8, 10 | `frontend/src/features/files/ResultFiles.test.tsx`, parcours |

## Risques

| Risque | Réponse |
|---|---|
| Un fichier qu'Office juge abîmé, que nos tests ne voient pas | Ouvert une fois dans Word et PowerPoint, avant la clôture |
| Largeurs de police sous-estimées | Comptées par excès, et comparées aux vraies largeurs d'Arial quand la police est là |
| Le modèle n'écrit pas des diapositives | Le répartiteur accepte tout texte |
