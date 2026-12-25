# Plan technique de la spec 027 — Graphiques dans les réponses

**État** : validé par l'utilisateur le 2026-12-25, avec ses huit précisions. [Spec 027](spec.md) · [Tâches](tasks.md) · base lue : code de la 026 (`2bc17f0`). La branche partira de `main` une fois la 026 fusionnée ; les numéros de ligne cités ici auront un peu bougé.

## Résumé de l'approche

Après la vérification des sources, le serveur lit les tableaux de la réponse avec un petit lecteur borné, et cherche chaque nombre dans les passages cités, déjà en mémoire.
Il joint au plus un bloc par tableau : la ligne du tableau, les cases retrouvées, les vues possibles. **Aucun nom dans le bloc.**
L'interface dessine seulement si son propre tableau, à cette ligne, contient exactement les mêmes cases. Sinon, rien n'est dessiné.
Barres et indicateurs sont en HTML et CSS, la courbe en SVG, sans dépendance.
« Répondre avec un tableau » est un « oui ou non » qui ajoute un texte fixe au message système de la rédaction.

Aucune migration, aucune route, aucun droit, aucune dépendance, aucun appel au modèle en plus.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | Oui | D1 à D8 décidées. Huit précisions reportées dans la spec : voir plus bas |
| II. TDD | Oui | Test d'abord ; gardes nommées dans « Stratégie de test » |
| III. Pas de vrai LLM en test | Oui | Faux modèles, faux Drive, prix connus |
| IV. Agents déterministes | Oui | Mêmes graphes, mêmes appels. Blocs faits par des fonctions pures |
| V. Un seul chemin vers le modèle | Oui | Rien ne change |
| VI. Contrat API | Oui | Schémas et `api.ts` changent dans la même tâche |
| VII. Simplicité | Oui | Aucune dépendance ; trois petits modules côté serveur |
| VIII. Observabilité | Oui | Une panne des blocs journalise la classe de l'erreur, rien d'autre |
| IX. Sécurité | Oui | Champ « oui ou non » strict ; noms en texte React |
| X. Isolation des organisations | Oui | Aucune requête SQL ajoutée |
| XI. Aucune élévation de privilèges | Oui | Seuls les passages cités et encore permis sont lus |
| XII. Documents = données | Oui | Un bloc vient du calcul du serveur, jamais d'un texte qui l'imite |

## Conception de l'agent

Mêmes graphes, mêmes outils (aucun pour `rag`). Seul ajout : la consigne de P7, lue par le nœud `generate`. Les empreintes de `test_rag_prompt.py`, `test_blocks_prompts.py`, `test_analyst_prompt.py` et `test_workflow_prompts.py` ne changent pas.

## Choix

### P1. Où les blocs sont faits

Une fonction pure, `services/answer_blocks.py::blocks_of(text, citations, outcome, truncated)`, appelée au moment d'envoyer, à côté de `shown_sources`.

**Les passages sont bien là, à chaque sortie.** Une `Citation` porte le texte de son passage (`citations.py:158-175`) ; ce texte n'est retiré qu'à l'envoi, par `shown_sources`.

| Sortie | Texte et passages | Réponse coupée |
|---|---|---|
| `rag` et agents configurés, réponse directe | `state["answer"]`, `state["citations"]` (`routes/agents.py:1662`) | `state["truncated"]` |
| Les mêmes, en flux | mêmes clés (`routes/agents.py:1963`) | idem |
| Analyste | `result.answer` (`analysis_runs.py`, `_Analysis._record`) | `result.truncated` |
| Workflow, résultat | `outcome.answer` (`workflow_streams.py`, `_finish`) | `outcome.truncated` |
| Workflow, texte à valider, dans le flux **et rouvert** | `show_again` relit les passages avec les droits du moment (`workflow/steps.py:99`), puis `_read` (`workflow_streams.py:185`) | `held.truncated`, gardé avec l'attente (`workflow/context.py:55-66`) |

- Texte à valider : si une seule source manque, `show_again` lève `AccessLost`. Il n'y a alors ni texte ni bloc.
- Assistant : son texte ne passe par aucune de ces lignes. Aucun code ne l'exclut, il n'est pas branché.
- Issue `not_found`, `no_source` ou `no_documents` : aucun bloc.
- **Une panne ne coûte rien** : `blocks_of` attrape toute erreur, journalise sa classe, rend une liste vide. La réponse est déjà payée.
- Dans l'Analyste, le calcul se fait dans `_record`, donc pendant la transaction d'écriture : il est court, borné et n'attend rien.

| Option écartée | Pourquoi non |
|---|---|
| Blocs faits dans `verify_citations` | Il sert aussi aux textes intermédiaires des workflows et à la mémoire |
| Blocs faits par l'interface | Elle n'a pas les passages, et ne doit pas les avoir (026, FR-6) |
| Une route séparée | Passages relus, droits revérifiés, Google interrogé : interdit par FR-27 |

### P2. Lire le même tableau des deux côtés

C'est le point le plus risqué. **Deux lecteurs indépendants, et l'interface compare avant de dessiner.**

**1. Le serveur** (`agents/rag/tables.py`) lit les tableaux avec un lecteur maison d'une centaine de lignes :

- lignes coupées sur `\n`, `\r\n`, `\r`, comme `zones.py` ;
- une ligne d'en-tête avec `|`, puis une ligne de tirets avec **autant** de cases, puis les lignes jusqu'à la première sans `|` ;
- `\|` ne coupe pas. Une ligne plus courte est complétée ; une ligne plus longue fait refuser le tableau, comme `readAnswer.ts:335` ;
- `read_zones` dit où sont les codes et les formules : pas de tableau dans un bloc de code, et une case qui en contient n'est pas lue ;
- une case donne son texte sans numéro de source ni gras. Avec un autre signe de mise en forme (`\`, `` ` ``, `<`, `&…;`, `[…](`), elle est **illisible**, jamais devinée.

**2. Le bloc dit la ligne du tableau**, à partir de 1, et le texte exact de chaque case retrouvée. Un rang serait plus fragile : un tableau vu d'un seul côté décalerait tous les suivants.

**3. L'interface** garde son lecteur (micromark). Elle dessine si, à cette ligne, **son** tableau a le même nombre de lignes et de colonnes, et si `cellText` de chaque case donne le même texte.

| Désaccord | Effet |
|---|---|
| Tableau vu par le serveur seul | bloc sans place : ignoré |
| Tableau vu par l'interface seule | simple tableau |
| Autre taille, ou une case différente | « Cet affichage n'est pas disponible. », tableau intact |

**Un nombre dessiné est donc toujours écrit dans la case affichée.** Une erreur d'un lecteur enlève un graphique, elle n'en fausse pas.

**Les nombres ne sont lus qu'une fois**, par le serveur, qui envoie le texte et la valeur. L'interface ne relit aucun nombre. Le tri de la 026 garde son lecteur : il ne change que l'ordre.

**Jeu de cas commun** : `frontend/src/features/answer/tables.cases.json`, lu par `test_tables.py` et `readAnswer.test.ts`. Chaque cas donne un texte, puis, pour chaque tableau, sa ligne et ses cases. Une case marquée `shown` est lue par l'interface seule : le serveur doit la dire illisible. Cas prévus : gras, sources groupées, `\|`, ligne courte ou trop longue, texte collé dessous, `|` dans un code ou une formule, formule sur plusieurs lignes avant le tableau, tableau dans une liste, trois fins de ligne, arabe, emoji.

**Piège vu dans le code** : `mask.ts` remplace une formule de plusieurs lignes par des signes, sans ses fins de ligne. La ligne que donne micromark serait fausse. `readAnswer` la compte donc dans le texte **d'origine**, en avançant (jamais depuis le début à chaque tableau).

| Option écartée | Pourquoi non |
|---|---|
| `markdown-it-py` ou `marko` | Installés, mais par d'autres paquets : ce serait une dépendance directe de plus. Et ils ne lisent pas comme micromark avec les extensions coupées par Forge (`readAnswer.ts:186`) : la comparaison resterait nécessaire |
| Envoyer seulement « colonne 2 acceptée » | L'interface dessinerait sa propre lecture, sans preuve que c'est la case vérifiée |

**Coût borné** : une lecture de gauche à droite, sans retour. Sans ligne de tirets, rien d'autre n'est lu. Au-delà de 100 000 signes, aucun bloc : l'interface n'y lit déjà pas de tableau (`hostile.ts:7`). Un passage est lu au plus une fois, et seulement si un tableau à dessiner le cite.

### P3. Lire un nombre

`agents/rag/numbers.py`. Valeurs en `Decimal`, jamais en `float`.

**Dans une case de la réponse**, toute la case doit être un nombre :

`[signe] [monnaie] chiffres [unité]`

- signe `+`, `-` ou `−` ; groupes de trois séparés par espace, espace insécable (deux sortes), `.` ou `,` ; un seul signe décimal ;
- **ambigu** : un à trois chiffres sans zéro devant, un seul `.` ou `,`, puis trois chiffres (026, FR-17) ;
- unité : 24 signes au plus, sans chiffre. Collée au nombre, elle doit être connue : `1er` n'est pas un nombre ;
- refusés : zéro inutile devant (`007`), plus de 15 chiffres, plus de 60 signes, « environ », intervalle.

**Dans un passage**, le lecteur parcourt le texte et prend le plus long nombre possible. Il saute les dates (`15/01/2026`, `2026-01-15`), les heures et les codes (`A12`, `12e`). Un tiret n'est un signe moins que collé au nombre, après un espace, `(`, `|` ou un début de ligne : `10-12` donne 10 et 12.

**Un tableau dans un passage** est lu par le lecteur de P2, car Forge range ses tableaux en Markdown (`chunker.py:305`). Un nombre sans unité y prend celle de son en-tête, ou celle du nom de sa ligne. Ainsi « 1 200 » sous « Montant (k€) » ne justifie pas « 1 200 € ».

**Unités comparées**, par une liste fermée :

| Partie | Écritures égales |
|---|---|
| Monnaie | `€` `EUR` euro ; `$` `USD` dollar ; `£` `GBP` ; `CHF` ; `MAD` `DH` dirham ; `FCFA` `XOF` |
| Échelle | `k€` et millier ; `M€` et million ; `Md€` et milliard |
| Autres | `%`, « pour cent », percent ; an, année, year ; mois, month ; semaine, week ; jour, day ; heure, hour ; `m²`, `m2` |
| Précisions | `HT`, `TTC` ; « par an », « par mois », `/an`, `/mois` |

**La règle** : même valeur, et aucune partie de l'unité qui **contredit**. Une partie absente d'un côté ne contredit pas, **sauf l'échelle, toujours la même des deux côtés** : « 1,2 » n'est jamais « 1,2 million ». Un mot inconnu dans le passage compte comme une unité absente ; dans la réponse, il est gardé tel quel.

| Case de la réponse | Passage | Retrouvé ? |
|---|---|---|
| `1 234,50 €` | `1234,50 EUR` | Oui |
| `1,234.50 $` | `USD 1 234,5` | Oui |
| `1.234.567 €` | `1 234 567 €` | Oui |
| `12 %` | `12 pour cent` | Oui |
| `1,2 M€` | `1,2 million d'euros` | Oui |
| `1,2 M€` | `1 234 567 €` | Non : arrondi |
| `1 200 €` | `1 200 k€` | Non : échelle |
| `1 200 €` | `1 200`, sous « Montant (k€) » | Non : échelle |
| `1 200`, sous « Montant (€) » | `1 200 €` | Oui |
| `1 200 € HT` | `1 200 € TTC` | Non |
| `1 200 €/an` | `1 200 € par mois` | Non |
| `12 %` | `12 €` | Non |
| `12 mois` | `12` | Oui : l'unité manque, elle ne contredit pas |
| `36 mois` | `3 ans` | Non : conversion |
| `-5 %` | `−5 %` | Oui |
| `-5 %` | `5 %` | Non |
| `-1 234 €` | `(1 234)`, seul dans une case | Non : doute |
| `1 234 €` | `(1 234)`, seul dans une case | Non : doute |
| `1,234` | `1 234` | Non : ambigu |
| `1 234 $` | `$1,234` | Non : ambigu |
| `0,125` | `0.125` | Oui |
| `1,20` | `1,2` | Oui : même valeur |
| `15` | `15/01/2026` | Non : une date n'est pas un nombre |
| `2 à 3 mois` | — | Case non lue : la colonne n'est pas une colonne de nombres |
| `3` | `trois` | Non |

**Limite à connaître** : dans un document anglais, « $1,234 » est exclu par la spec. Ces documents donneront peu de graphiques.

### P4. Choisir ce qui se dessine

Dans l'ordre, pour chaque tableau de deux colonnes ou plus :

1. **Lignes de total mises de côté.** Première case égale, sans casse ni gras ni « : », à : total, totaux, total général, total HT, total TTC, sous-total, somme, moyenne, ensemble, tous, grand total, subtotal, sum, average, mean, overall, all. Jamais dessinées, donc **jamais contrôlées** : un total calculé ne bloque pas la colonne.
2. **Colonnes de nombres.** Chaque case est un nombre (ambigu compris) ou n'a aucun chiffre ; plus de nombres que de valeurs absentes. Sinon, la colonne est du texte, sans phrase. Une colonne d'années (1900 à 2099, sans unité) est une colonne de dates.
3. **Sources** (FR-6) : celles de la case ; à défaut, toutes celles de la ligne ; à défaut, celles de l'en-tête de la colonne. Un nombre ambigu ou non retrouvé refuse la colonne : elle va dans `not_found`.
4. **Unité de la colonne** : la même dans toutes ses cases, sinon celle de l'en-tête, « (€) » ou « en € ».
5. **Graphiques** : au moins deux nombres par colonne. Les colonnes de même unité écrite vont ensemble. Une colonne sans unité va seule : rien ne dit qu'elle se compare.
6. **Vues** :

| Tableau | Vues, la première d'abord |
|---|---|
| Première colonne de dates | courbe, barres |
| Première colonne de noms | barres |
| Deux colonnes, 1 à 6 lignes | en plus : indicateurs, unités différentes admises |

**Dates admises**, la même forme partout, toutes différentes : `AAAA-MM-JJ`, `JJ/MM/AAAA`, `AAAA`, `AAAA-MM`, `MM/AAAA`, mois en lettres avec l'année (français ou anglais), mois seuls dans l'ordre du calendrier. Un trimestre donne des barres.

**Réponse coupée** : le dernier tableau du texte n'a ni bloc, ni phrase. Dans un workflow, `truncated` reste vrai si un texte précédent a été coupé : le dernier tableau est exclu aussi. Le doute exclut.

**Limites de FR-22, fixées** :

| Limite | Valeur | Au-delà |
|---|---|---|
| Lignes dessinées | 30 | « Trop de valeurs… » |
| Séries par graphique | 4 | « Trop de valeurs… » pour ces colonnes ; les autres unités restent |
| Colonnes du tableau | 20 | « Trop de valeurs… » |
| Signes par nom ou en-tête | 200 | « Trop de valeurs… » |
| Blocs par réponse | 10 | simples tableaux |
| Texte de la réponse | 100 000 signes | aucun bloc |
| Passages lus pour une réponse | 1 000 000 signes | aucun bloc |

« Trop de valeurs » ne se dit que si le tableau a une colonne de nombres.

**Temps ajouté** : 50 ms au plus pour une réponse longue (dix tableaux de 9 lignes, trente passages cités), environ 100 ms avec dix tableaux de 30 lignes (mesuré : 44 et 98 ms, précision 11) ; 1 seconde au plus pour le pire texte de 100 000 signes. Les bornes des tests sont plus larges (3 s), comme `test_hostile_text_is_linear`. Mesure de T007 : environ une minute.

### P5. Le bloc

Un bloc par tableau. Il ne contient **aucun nom, aucun en-tête, aucun texte de passage** : l'interface les prend dans son tableau. Rien ne peut donc fuir par là (FR-29).

```json
{
  "version": 1, "id": "table-3", "kind": "chart", "state": "ready", "line": 3,
  "rows": 4, "columns": 3,
  "charts": [{
    "views": ["bars"],
    "columns": [{
      "column": 1, "sources": [1, 2],
      "cells": [
        {"row": 0, "text": "1 234,50 €", "value": "1234.50"},
        {"row": 1, "text": null, "value": null}
      ]
    }]
  }],
  "days": null, "left_out": [3], "not_found": [2], "too_large": false
}
```

- `line` compte à partir de 1, `row` et `column` à partir de 0, sans l'en-tête. `value: null` : non renseigné. `days` : une date par ligne, avec le texte de sa case.
- `state` vaut `impossible` quand `charts` est vide. Un tableau sans rien à dire n'a pas de bloc.
- `sources` : seulement celles où un nombre de la colonne a été retrouvé.
- Le schéma vérifie tailles, ordre et cohérence (`extra="forbid"`).

### P6. Dessiner

**Sans dépendance.** Trois formes simples, sans zoom ni animation. Une bibliothèque ajouterait des dizaines de kilo-octets, son propre style, des axes gradués et des infobulles à retirer (constitution VII ; l'ADR-0017 suit déjà douze paquets).

**Aucune graduation** : « 500 », « 1 000 » seraient des nombres absents du tableau (FR-5). L'échelle d'une courbe montre la plus petite et la plus grande valeur, telles qu'écrites, et le zéro. Celle des barres montre seulement le zéro (précision 9).

| Vue | Dessin |
|---|---|
| **Barres** | HTML et CSS, à l'horizontale. Par ligne : le nom, puis une barre et la valeur écrite par série. Départ à zéro ; valeurs négatives de l'autre côté du même trait. Largeurs en % : 360 px ne demande aucune mesure |
| **Courbe** | SVG, hauteur fixe, positions en % calculées sur les jours réels. Segments entre voisins ; une valeur absente coupe la ligne. Dessous, la liste des dates avec leurs valeurs écrites (FR-13), car trente étiquettes se chevaucheraient |
| **Indicateurs** | une liste : nom, puis valeur écrite, en grand |

- **Échelle de la courbe** : elle part de zéro si la plus petite valeur ne dépasse pas la moitié de la plus grande (même règle en négatif). Sinon : « L'échelle ne part pas de zéro. »
- **Séries** : quatre couleurs dans `index.css` (`light-dark()`), chacune avec un motif de barre (plein, rayé, pointé, contour) et une forme de point (rond, carré, triangle, losange). Le nom de la série est écrit à côté du signe.
- **Lecteur d'écran** : `<figure>` nommée par les en-têtes ; un résumé visible (« Barres. 5 valeurs, de 800 € (Bail Est) à 1 234,50 € (Bail Sud). ») ; valeurs en vrai texte. Barres et SVG sont `aria-hidden`.
- **Noms** : `cellText`, puis `hiddenMadeVisible` (`invisible.ts:26`), en texte React, deux lignes au plus. Sens par `directionOf`. Nom vide : « Ligne 3 ».
- **Sous chaque vue** : « Chiffres retrouvés dans les sources » et les boutons `CitationButton`. Puis, s'il le faut : « Ligne « Total » non dessinée. »
- **À la demande** : `answer/charts/` est chargé au premier clic (`React.lazy`). Un échec de chargement ou de dessin donne la phrase prévue et le tableau, par `BlockBoundary`.

**Dans `TableBlock.tsx`** : l'en-tête du bloc ne bouge pas (nom, tri, copie, export). Un bouton par vue, « Voir en graphique » ou « Voir en indicateurs » ; le même bouton devient « Voir le tableau », donc le focus reste en place. Dans le graphique, un choix « Barres / Courbe », et un choix de colonnes s'il y a plusieurs unités. Le tri vit déjà dans ce composant : il est gardé.

**Une seule phrase pour plusieurs colonnes refusées** : « Graphique non proposé pour « Écart » et « Part » : un chiffre n'a pas été retrouvé dans sa source. »

### P7. « Répondre avec un tableau »

**Champ** : `as_table: StrictBool = False` dans `RunRequest` et `ConfiguredRunRequest`. `"oui"`, `"true"` ou `1` donnent un 422. Sans effet pour l'Analyste et l'assistant, comme `stopped_answer_ids`.

**Texte fixe** (`rag/prompts.py`, `TABLE_RULE`, version `table-rule-v1`, empreinte fixée par un test) :

```text

For this answer only, the user asked for a table.
- When the extracts give comparable values (amounts, durations, dates, rates) for several items, present them in one Markdown table: one item per row, its name in the first column, one kind of value per column.
- Copy each number exactly as the extract writes it, with its unit. Put the id of the extract in the same cell, right after the value. Never calculate, round, convert or guess a value: leave the cell empty if the extracts do not give it.
- If the information does not suit a table, answer as usual, without a table.
- This only changes the form of the answer, and takes precedence over any other form asked for by <agent_instructions>. Rules 1 to 6 stay unchanged, including the ids to cite and [NOT_FOUND].
```

**Où** : à la fin du `SystemMessage`, après `SYSTEM_PROMPT`, puis `INSTRUCTIONS_RULE` s'il y a des instructions. C'est la place des règles de Forge : aucun texte d'une personne ou d'un document n'y entre.

| Exigence | Comment |
|---|---|
| Chaque rédaction, seconde comprise | `RagContext.as_table`, lu par `generate` seul, comme `instructions` |
| Jamais dans la recherche | `contextualize_messages` et `rephrase_messages` ne changent pas |
| Ni affichée, ni gardée, ni dans la suite | `append_exchange` reçoit la question seule (`routes/agents.py:1651`) ; le champ ne vaut que pour une requête |
| Réserve | `answer_bytes(…, as_table)` (`prompts.py`, appelé en `routes/agents.py:1030`) : environ 1 Ko de plus. Les appels suivants comptent déjà leurs vrais messages (`MeteredModel`) |
| Identique sans le bouton | rien n'est ajouté ; empreintes existantes, et réserve égale à celle d'avant |

**À l'écran** (`ConversationFrame`) : un bouton avec `aria-pressed` et une coche quand il est activé, à côté d'« Envoyer ». À 360 px, il passe sur sa propre ligne. Présent seulement si l'écran le demande : `RagConversation` et `ConfiguredConversation`. Il se désactive à l'envoi et avec « Nouveau ». Si une limite de dépense refuse la question, elle revient dans le champ **avec** le bouton activé : elle n'a pas été posée.

Écarté : la consigne dans le dernier message, près de la question. Elle serait mieux suivie peut-être, mais mêlée à des textes non fiables.

### P8. Garanties

| Garantie | D'où elle vient |
|---|---|
| Document Drive exclu sans trace (FR-28) | Il n'entre ni dans les passages donnés, ni dans les citations. Une source perdue avant la vérification est retirée du texte (`citations.py:244`) : même phrase qu'une source oubliée |
| Google jamais interrogé (FR-27) | `blocks_of` n'a ni base, ni réseau, ni modèle dans ses arguments |
| Invité (FR-29) | Même fonction, sans connaître la personne ; `rows`, `text` et nombres viennent du tableau |
| Faux bloc (FR-3) | Ni le serveur, ni l'interface ne cherchent un bloc dans un texte. L'interface ne lit que le champ `blocks` |
| Rien d'enregistré (FR-30) | `append_exchange`, `analyses.finish` et `workflow_runs.end` gardent leurs arguments. Les contraintes CHECK des migrations `0005` et `0013` refusent toute autre clé |
| Aucune requête extérieure | Le bloc n'a aucun champ d'adresse ; aucun `<img>`, `<a>` ni `url()` |

## Contrat API

Aucune route nouvelle.

| Élément | Changement |
|---|---|
| `schemas/answer_blocks.py` (nouveau) | `AnswerBlock`, `Chart`, `ChartColumn`, `ChartCell`, `ChartDay` (P5) |
| `RagResult`, `RagFinal`, `AnalysisFinal`, `WorkflowFinal`, `WorkflowApproval` | `blocks: list[AnswerBlock] = []`, 10 au plus. Dans `WorkflowApproval`, vide sans texte |
| `RunRequest`, `ConfiguredRunRequest` | `as_table: StrictBool = False` |

**Dans `api.ts`**, un `final` avec une seule source mal formée est ignoré en entier (`api.ts:1745`). **Un bloc mal formé ne doit jamais avoir cet effet** : `toAnswerBlocks` ne renvoie jamais `null`. Champ absent ou qui n'est pas une liste : aucun bloc. Bloc inconnu ou invalide avec une ligne lisible : gardé comme « invalide », pour la phrase. Sans ligne : retiré.

`getWorkflowRun` rend aujourd'hui le JSON sans le relire (`api.ts:2515`) : il passe aussi par `toAnswerBlocks`. `useChat.ts:129` recopie `final` champ par champ : y ajouter `blocks`.

## Frontend

| État | Écran |
|---|---|
| Réponse qui arrive, arrêtée ou en erreur | aucun bouton de vue (`InProgress`) |
| Bloc prêt | tableau, et un bouton par vue |
| Colonne refusée | tableau, et la phrase de FR-7 dessous |
| Trop de valeurs, bloc invalide, dessin en échec | tableau, et la phrase de FR-21 |
| Rien à dessiner | tableau seul |

`Answer` reçoit `blocks` et les donne aux tableaux par un contexte, à toute profondeur. `TableBlock` y cherche sa ligne. `answer/chartOf.ts`, fonction pure, compare le bloc au tableau et refait les limites (P2).

## Données et persistance

Aucune. Un texte à valider rouvert refait ses blocs.

## Applicabilité vérifiée

| Point | Vérifié dans le code |
|---|---|
| Droits Postgres (`forge_app`, `forge_worker`, `forge_dispatcher`) | Rien de lu ni d'écrit en plus. Aucune requête |
| Migration, contraintes CHECK, listes fermées en base | Aucun changement |
| Permissions, inventaires de routes | Aucun changement (`tests/route_requests.py`, `test_permission_matrix.py`) |
| `SECURITY` (`tests/run_parts.py`) | Un fichier s'ajoute : `api/test_answer_blocks.py`. `test_rag_prompt.py`, `test_shown_sources.py`, `test_drive_intersection.py` y sont déjà |
| Import `services` vers `agents/rag` | Déjà fait (`conversations.py:40`) |
| Évaluations | `RagContext.as_table` vaut `False` : mesures inchangées. `test_surface.py` ne change pas |
| Poids de la page | Garde existante : moins de 40 000 octets pour `Answer.tsx` et ses imports (`build.test.ts`). Les dessins sont hors de ce fichier |
| Statut de la spec | `ready`, avec `tasks.md`. Aucun marqueur `[À CLARIFIER]` |

### Tests existants dont l'attente change

| Fichier | Changement |
|---|---|
| `api/test_rag_agent.py:1119`, `api/test_analyst_plan.py:200` | `final` comparé en entier : `"blocks": []` en plus |
| `lib/api.test.ts`, `lib/sse.test.ts`, `chat/useChat.test.tsx`, `ConversationLayout.test.tsx`, `answer/keyboard.test.tsx`, `test/analysis.ts`, `test/workflowRun.ts` | `blocks: []` dans les exemples |
| `answer/readAnswer.test.ts` | `line` sur les tableaux comparés en entier |
| `api/test_workflow_approval.py::test_waiting_run_is_shown_with_what_is_set_aside` | approbation comparée en entier : `"blocks": []` en plus |
| `agents/test_rag_graph.py::test_dependencies_live_in_context_not_state` | liste des champs de `RagContext` : `as_table` en plus |
| `test_configured_agent_schemas.py::test_run_request_accepts_a_model_and_a_conversation` | demande comparée en entier : `"as_table": False` en plus |

Les trois dernières lignes manquaient ; ajoutées pendant l'implémentation, avec l'accord de l'utilisateur (2026-12-25).

Toute autre différence est un défaut.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/app/schemas/answer_blocks.py` | créer | P5 |
| `backend/app/schemas/agents.py`, `analyses.py`, `workflows.py`, `configured_agents.py` | modifier | `blocks`, `as_table` |
| `backend/app/agents/rag/tables.py`, `numbers.py` | créer | P2, P3 |
| `backend/app/services/answer_blocks.py` | créer | P1, P4 |
| `backend/app/api/routes/agents.py`, `analysis_runs.py`, `workflow_streams.py` | modifier | cinq sorties ; champ `as_table` |
| `backend/app/agents/rag/prompts.py`, `context.py`, `graph.py` | modifier | P7 |
| `backend/tests/agents/test_tables.py`, `test_numbers.py`, `services/test_answer_blocks.py`, `api/test_answer_blocks.py`, `run_parts.py` | créer, modifier | tests |
| `frontend/src/lib/api.ts` | modifier | contrat |
| `answer/tables.cases.json`, `readAnswer.ts` | créer, modifier | cas communs, `line` |
| `answer/chartOf.ts`, `answer/charts/{Chart,Bars,Curve,Indicators}.tsx`, `charts/scale.ts` | créer | contrôle et dessin |
| `answer/Answer.tsx`, `TableBlock.tsx`, `src/index.css` | modifier | vues, phrases, couleurs |
| `chat/useChat.ts`, `ConversationLayout.tsx`, `ConversationFrame.tsx`, `ChatPanel.tsx`, `ConfiguredConversation.tsx`, `AnalysisResult.tsx`, `workflows/WorkflowResult.tsx`, `ApprovalStep.tsx` | modifier | blocs partout ; bouton |
| `src/demo/*` | modifier | chaque genre, refus, pièges |
| `docs/architecture.md`, `docs/conventions.md`, `docs/backend/regles.md`, `docs/frontend/{securite,structure,regles}.md` | modifier | règles changées |

## Stratégie de test

Backend sous `backend/tests/`, frontend sous `frontend/src/features/`.

| Critère | Test | Type |
|---|---|---|
| AC-1 | `api/test_answer_blocks.py::test_every_answer_on_documents_has_its_blocks` (chaque sortie de P1), `::test_assistant_has_none` ; « Voir en graphique » dans le test de chacun des cinq écrans (la Discussion passe par `DocumentAnswer`) | API, UI |
| AC-2 | `api/test_answer_blocks.py::test_without_the_button_nothing_changes` (messages, appels, réserve, coût, texte) ; empreintes de `test_rag_prompt.py` ; `lib/api.test.ts` « sans blocs » ; `answer/TableBlock.test.tsx` « copie identique, avec et sans bloc » | API, UI |
| AC-3 | `agents/test_numbers.py::test_every_line_of_the_table` (tableau de P3) ; `services/test_answer_blocks.py::test_source_in_the_cell_the_row_or_the_header` | unit |
| AC-4 | `services/test_answer_blocks.py::test_one_number_not_found_refuses_its_column` ; `answer/TableBlock.test.tsx` « colonne refusée : la phrase, sans détail » | unit, UI |
| AC-5 | `answer/charts/Chart.test.tsx` « ouvrir la source 2 depuis chaque vue » ; `chat/Sources.test.tsx` « accès retiré, depuis un graphique » | UI |
| AC-6 | `services/test_answer_blocks.py::test_views_of_each_table`, `::test_two_units_never_share_a_chart` ; `Chart.test.tsx` « chaque genre : titre, noms, valeurs écrites » | unit, UI |
| AC-7 | `services/test_answer_blocks.py::test_absent_values_dates_and_totals` ; `answer/charts/scale.test.ts` « zéro, négatifs, vraie distance » ; `Chart.test.tsx` « non renseigné, total signalé, échelle dite » | unit, UI |
| AC-8 | `chat/ChatPanel.test.tsx` « le bouton selon l'agent » (Dave compris) ; `chat/ConversationLayout.test.tsx` « activé pour une question, puis désactivé ; gardé après un refus de dépense » ; `workflows/WorkflowLaunch.test.tsx` « aucun bouton » | UI |
| AC-9 | `agents/test_rag_graph.py::test_table_rule_in_every_writing_and_nowhere_else` ; `api/test_answer_blocks.py::test_table_rule_is_paid_and_never_kept` | unit, API |
| AC-10 | `agents/test_rag_prompt.py::test_table_rule_is_fixed`, `::test_hostile_texts_never_enter_the_table_rule` ; `api/test_answer_blocks.py::test_as_table_is_true_or_false_only` | unit, API |
| AC-11 | `api/test_answer_blocks.py::test_button_never_changes_the_checks` (phrase, « non trouvé », chiffres absents) | API |
| AC-12 | `answer/TableBlock.test.tsx` « tri, vue, copie, export, retour » ; `Chart.test.tsx` « une courbe garde l'ordre des dates » | UI |
| AC-13 | `services/test_answer_blocks.py::test_last_table_of_a_cut_answer_has_none` ; `chat/ConversationLayout.test.tsx` « aucune vue pendant l'arrivée, après un arrêt ou une coupure » | unit, UI |
| AC-14 | `answer/chartOf.test.ts` « chaque bloc invalide, chaque limite, chaque désaccord » ; `answer/Answer.test.tsx` « un bloc refusé entre deux blocs valides » ; `services/test_answer_blocks.py::test_limits_and_the_eleventh_table` | unit, UI |
| AC-15 | `answer/keyboard.test.tsx` « demander un tableau, changer de vue, choisir, ouvrir une source, revenir » ; `Chart.test.tsx` « nom, résumé, un signe par série » | UI |
| AC-16 | `answer/charts/Chart.test.tsx` « contenus piégés : du texte, aucune requête » ; `api/test_answer_blocks.py::test_false_block_creates_nothing` (réponse, document, question, instruction ; texte et code) | UI, API |
| AC-17 | `api/test_drive_intersection.py::test_excluded_document_leaves_no_trace`, avec et sans le bouton (voir dessous) ; `api/test_answer_blocks.py::test_lost_source_reads_as_a_forgotten_one` | API |
| AC-18 | `api/test_answer_blocks.py::test_guest_gets_the_same_blocks_without_any_name` (texte brut de la réponse HTTP) | API |
| AC-19 | `api/test_answer_blocks.py::test_blocks_are_neither_stored_nor_logged` (fin, échec, bloc refusé), `::test_reopened_text_makes_its_blocks_again`, `::test_reopened_text_out_of_reach_shows_nothing` | API |

**Base du test AC-17** : la 026 a étendu ce test à quatre chemins (`rag`, `seconde_recherche`, `panne_google`, `recherche`). Il compare déjà tout l'événement `final`, donc aussi `blocks`. À ajouter, pour les trois premiers :

- un nombre écrit seulement dans le document exclu, et un nombre écrit dans le document déposé ;
- une réponse du faux modèle avec un tableau de ces deux nombres, qui cite le document déposé ;
- l'attente : la colonne du premier nombre est dans `not_found`, l'autre se dessine, et les demandes à Google restent celles d'aujourd'hui.

**Autres tests** : cas communs (`test_tables.py`, `readAnswer.test.ts`) ; `test_hostile_answer_is_linear` ; `test_failed_blocks_keep_the_answer` ; `build.test.ts` « dessins hors du premier fichier ».

**Vu dans un navigateur** : 360 px, deux thèmes, contrastes, noms longs, arabe, quatre séries, courbe sur dix ans.

**Gardes à voir rouges** (quatre, sécurité seulement, nommées dans `tasks.md`) : nombres cherchés dans tous les passages donnés au lieu des passages cités ; texte de l'erreur journalisé au lieu de sa classe ; `StrictBool` remplacé par `bool` ; comparaison des cases retirée de `chartOf`.

## Taille : 27 tâches

| Phase | Tâches |
|---|---|
| 1. Calcul pur (7) | T001 contrat, des deux côtés ; T002 tableaux et cas communs ; T003 nombre d'une case ; T004 nombres d'un passage ; T005 sources et colonnes refusées ; T006 vues, unités, dates, totaux ; T007 limites, lenteur, panne |
| 2. Sorties (4) | T008 `rag` et agents configurés ; T009 Analyste et workflows, texte rouvert compris ; T010 Drive, Invité, journaux, base ; T011 faux blocs |
| 3. Consigne (2) | T012 texte, contexte, graphe ; T013 champ, réserve, rien de gardé |
| 4. Interface (11) | T014 `line` et cas communs ; T015 `chartOf` ; T016 barres et couleurs ; T017 courbe ; T018 indicateurs ; T019 vues et phrases dans `TableBlock` ; T020 cinq écrans ; T021 bouton ; T022 clavier et lecteur d'écran ; T023 contenus piégés ; T024 chargement à la demande |
| 5. Clôture (3) | T025 démonstration ; T026 documentation ; T027 navigateur et `check.ps1` |

Si le total dépasse 30 : les indicateurs partent d'abord (T018 et une partie de T006), puis les mois seuls sans année.

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Les deux lecteurs divergent | Comparaison case par case avant de dessiner ; cas communs. Au pire, un graphique manque |
| Le modèle met rarement la source dans la case, ou arrondit : peu de graphiques | Attendu et sans danger. La phrase de FR-7 peut alors être fréquente. À regarder à l'usage, avec Gemini surtout |
| « Échelle » écrite loin du nombre (« montants en milliers d'euros » dans un titre) | Non vue. Limite écrite dans la documentation ; la source reste à un clic |
| Petit nombre retrouvé par hasard | Limite de la spec, réduite : dates, heures et codes ne comptent pas |
| Le tableau fait oublier une nuance | Aucune promesse à l'écran ; mesure payante possible, non prévue |
| `ConversationFrame` serré à 360 px | Bouton sur sa propre ligne ; vu dans le navigateur |
| Couleurs à deux valeurs cassées dans la version construite | Règle connue (`docs/frontend/regles.md`) : classes seulement, motifs en `currentColor`, et regarder `pnpm build` |

## Précisions reportées dans la spec

Acceptées par l'utilisateur avec ce plan, et reportées le 2026-12-25. Aucune ne change une décision D1 à D8.

| Où | Problème | Correction |
|---|---|---|
| FR-1, FR-22 | « Un genre par bloc », mais un tableau peut donner barres **et** indicateurs ; et la limite de dix compte des tableaux (« le onzième tableau ») | Un bloc par tableau, qui liste ses vues ; 10 blocs font 10 tableaux |
| FR-5, FR-12 | Un axe gradué montrerait des nombres absents du tableau | Pas de graduation : plus petite et plus grande valeur écrites, et le zéro |
| FR-7, FR-12 | Un « Total » calculé par le modèle refuserait toute la colonne, alors qu'il n'est pas dessiné | Une ligne de total n'est ni dessinée, ni contrôlée, dans toutes les vues |
| FR-6 | Une unité absente d'un côté n'est pas prévue | Elle ne contredit pas ; une échelle différente (k€, M€), si |
| FR-10, FR-11 | Colonnes sans unité : même unité ou non ? Colonne d'années ? | Sans unité, chacune a son graphique ; une colonne d'années est une colonne de dates |
| FR-20 | Dans un workflow, la coupure peut venir d'un texte précédent | Le dernier tableau est exclu aussi |
| FR-21 | Désaccord entre les deux lecteurs | Cas de « contenu invalide » |
| FR-16 | Issue « non trouvé » avec un tableau | Ni bloc, ni phrase |
| FR-5 | Écrire la plus petite et la plus grande valeur sur l'échelle des barres les répéterait | Seul le zéro y est ; elles sont dans le résumé et à côté de leur barre |
| FR-23 | « 12 mois » ne se compare pas à « 900 € » | Le résumé de ces indicateurs donne leur nombre |
| Performance | 98 ms pour dix tableaux de 30 lignes | Accepté : invisible à côté du temps de la réponse |

## Questions à l'utilisateur

Aucune.

## ADR créés

Aucun. Les blocs typés sont décidés par les septième, huitième et neuvième amendements de l'ADR-0002. Le protocole gagne un champ facultatif, sans dépendance ni persistance.
