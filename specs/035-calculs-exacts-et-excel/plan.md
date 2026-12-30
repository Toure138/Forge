---
spec: "035"
status: planned
created: 2026-12-30
---

# Plan 035 — Calculs exacts et fichier Excel

> **Cadre** : [spec](spec.md), [plan 034](../034-missions-paralleles-et-verifiees/plan.md), [ADR-0026](../../docs/adr/0026-missions-plan-propose-controle-puis-execute.md) (registre fermé de capacités), [ADR-0005](../../docs/adr/) (lecture d'un document dans un processus enfant). Aucun nouvel ADR : ces deux décisions suffisent.

## Approche

Deux capacités de plus dans le registre, entre « Chercher » et « Rédiger » :

```
search ──documents──> table ──tables──> calculate ──calcul──> write ──> résultat
                      (aucun modèle)     1. un modèle propose la recette (2 appels au plus)
                                         2. Forge la contrôle, puis calcule, sans modèle
```

- Un paquet `app/calculation/` sans base de données ni modèle : lire, contrôler, calculer, écrire un classeur. Il tourne dans un **processus enfant**, sans réseau.
- **Rien n'est gardé des tableaux** : ni en mémoire de l'API, ni sur le disque, ni en base. Forge garde la recette, les identifiants des documents et une empreinte du résultat. Ouvrir « Calcul », voir les lignes d'un total ou télécharger l'Excel **refait** le calcul, avec les droits du moment.

## Décisions

### P1. Refaire plutôt que garder (modifie FR-13 et FR-16)

La spec demandait un fichier conservé, compté dans le volume personnel. Comme un calcul est gratuit et donne toujours le même résultat, le refaire suffit :

- les droits sont relus par construction : sans le document, pas de calcul ;
- rien à effacer avec la conversation, l'organisation ou la personne : la recette part avec la Mission ;
- aucune place prise dans le volume personnel ;
- si un document a changé, l'empreinte ne correspond plus : Forge dit que le calcul ne peut plus être ouvert, sans dire si c'est un droit ou un changement.

« Créer un fichier Excel » n'est donc **pas une tâche du plan** mais un bouton sous tout résultat calculé. La consigne de préparation dit au modèle de ne jamais le mettre dans « non possible », ni dans les attendus. *Écarté* : une tâche `excel` et un stockage de fichiers produits (quatre inventaires d'effacement de plus, pour la même chose).

### P2. Lire un original

`DocumentAccess.original(document_id)` est la seule porte :

- la requête est celle des passages citables (`_citable_chunks`) : base lisible maintenant, document indexé, droits Drive copiés, puis vérification en direct ;
- document déposé : son original dans `OriginalStore` ;
- document Drive : téléchargé avec le jeton **de la personne**, dans la zone de passage, contrôlé comme un dépôt, puis effacé à la sortie ;
- elle donne aussi le premier passage du document, qui sert de source et de preuve de droit dans tout le reste (rédaction, relecture, citations) : aucun mécanisme de droit nouveau.

### P3. Lire un tableau

Lecteur écrit pour cela (`sheet_reader.py`), sur `zipfile` et `expat`, sans entité XML ni résolution externe. *Pourquoi pas openpyxl* : mesuré ici à 6,3 s pour 50 000 lignes, il ne dit pas en lecture rapide quelles lignes sont masquées, et rend les nombres en flottants.

- Avant tout : `archive_limits.precheck` (bombes, mots de passe).
- **Feuilles** : toutes celles qui ont un titre et une ligne, dans l'ordre. Si la consigne de la tâche nomme une feuille, elle seule.
- **Titres** : première ligne remplie sur au moins 60 % de la largeur du tableau, parmi les 50 premières. Ce qui est au-dessus est compté et signalé. Titre vide : « Colonne C ». Titre répété : « Montant (2) ».
- **Ligne de total** du tableau source (« Total », « Sous-total ») : écartée et montrée. La garder compterait tout deux fois.
- **Nombre** : 15 chiffres significatifs, comme Excel, en `Decimal`. Un texte est lu par `rag/numbers.number_of` : « 1,234 » n'a pas de valeur, donc est écarté, même si le reste de la colonne penche d'un côté.
- **Date** : format de cellule Excel ; en texte, ISO, ou jour/mois/année si une autre valeur de la **même colonne** le prouve (25/04/2026) et si aucune ne prouve l'inverse. Sinon la valeur est écartée.
- **Genre d'une colonne** : nombre ou date si au moins 4 valeurs non vides sur 5 le sont ; les autres sont alors « illisibles ». Sinon texte.
- **Unités** : celle du format, de la cellule ou du titre. Une colonne à deux monnaies devient deux colonnes, « Montant (€) » et « Montant ($) » : elles ne peuvent pas s'additionner par accident.
- **Limites** : 5 tableaux, 50 000 lignes, 100 colonnes, et **3 millions de cellules remplies pour un calcul** (ajout, pour tenir sous 1 Go). Refus entier au-delà.

### P4. La recette

- Neuf opérations : `filter`, `select`, `sort`, `join`, `group`, `add_column`, `compare`, `dedupe`, et `group` sans clé pour un total. Quinze au plus. Schéma plat pour le modèle, comme `PrepareMission`.
- Une colonne est désignée par son nom, sans tenir compte des majuscules ni des espaces. Le contrôle suit la recette opération par opération et connaît donc les colonnes, genres et unités à chaque étape.
- Refus entier, avec des mots d'une liste fermée, puis un seul nouvel essai. Un nom de colonne nouvelle : lettres, chiffres, espaces et ponctuation simple, 60 caractères.
- Rapprochement : `matched`, `all_left` ou `unmatched`. Un vide ne compte pour zéro que si la recette le dit, et la phrase affichée le dit aussi.
- Pas de « aujourd'hui » dans une recette : la date du lancement est donnée au modèle, qui l'écrit. Le calcul reste refaisable à l'identique.
- Le modèle reçoit : noms, genres, unités, 5 lignes d'exemple, la demande et la tâche. Rien d'autre.
- **Coût** : la recette coûte un ou deux appels, compris dans le maximum annoncé. L'exécution ne coûte rien (FR-9).

### P5. Le moteur

- `Decimal` à 50 chiffres. Additions, soustractions et produits exacts. Seul ce qui vient d'une division est arrondi, une fois, à la fin : 2 décimales pour une monnaie ou un pourcentage, 4 sinon, au plus proche, la moitié vers le haut (en valeur absolue). La règle est affichée.
- Une ligne dont une valeur **utilisée** par l'opération est douteuse est écartée, avec sa raison. Les vides ignorés par une somme sont comptés.
- Chaque ligne garde les numéros de ses lignes d'origine : c'est ce qui permet de montrer les lignes d'un total, quelle que soit la suite d'opérations.
- L'ordre est toujours défini (tri stable, puis ordre d'origine). L'empreinte du résultat est un SHA-256 des colonnes, des valeurs et des comptes.

### P6. Le processus enfant

- Un enfant par demande, un à la fois dans l'API, 60 secondes au plus, puis tué. Il reçoit des chemins et du JSON, rend du JSON contrôlé, sans réseau (`reader_process._install_network_guard`). Ni l'API ni sa boucle ne lisent un tableau.
- Derrière un protocole `Calculator` : les tests d'API utilisent la même fonction dans le processus courant ; un test passe par le vrai enfant.

### P7. « Calcul » comme source

- Le rédacteur reçoit le résultat dans une zone `<calculation id="C3">` : colonnes, 60 premières lignes au plus, nombre total de lignes, lignes écartées. Il cite `[C3]`.
- À la vérification : `[C3]` inconnu est retiré ; le premier `[C3]` connu entraîne la citation des documents d'origine, donc les contrôles de droits et la liste des sources existent déjà. Puis `[C3]` prend le numéro qui suit les citations. L'écran ne voit que des numéros ; `calculations[].n` dit lesquels ouvrent un calcul.
- **Nombres** (FR-11) : `checks` cherche chaque nombre dans les sources écrites à côté, calcul compris. Dans un texte issu d'un calcul, un nombre sans source et une ligne de total sont contrôlés aussi : un modèle qui additionne lui-même est signalé.
- **Graphiques** (FR-12) : `blocks_of` reçoit le tableau calculé comme un passage de plus. Aucune règle nouvelle.

### P8. Ce qui est enregistré

Migration **0030** : colonne `missions.calculations jsonb`, 8 au plus, 100 ko, droit `UPDATE` de `forge_app` sur cette colonne. RLS et effacement sont ceux de la table. Les capacités du plan sont dans son JSON : aucune liste fermée à changer en base.

Chaque calcul : tâche, titre, tableaux (document, base, feuille), recette, empreinte.

### P9. API

| Route | Donne |
|---|---|
| `GET /api/missions/{id}/calculations/{n}` | phrases de la recette, lignes par étape, écartées, documents, 200 premières lignes |
| `GET /api/missions/{id}/calculations/{n}/rows/{row}` | les lignes d'origine d'une ligne du résultat, 200 au plus, et leur nombre |
| `GET /api/missions/{id}/workbook` | le fichier Excel de la Mission |

`agents:use`, et l'auteur seul : pour tout autre, `conversation_not_found`. Document perdu ou changé : 409 `calculation_unavailable`.

Fin d'une Mission sans texte : `mission_table_too_large`, `mission_no_table`, `mission_not_calculable`. Avec un texte : mêmes raisons dans `findings`.

### P10. Le classeur

`openpyxl` en écriture (déjà installé par Docling, à déclarer). Une feuille par calcul, puis « Calculs et sources ». Nombres et dates vrais, textes forcés en texte. Un nombre de plus de 15 chiffres est écrit en texte, et c'est dit. Rouvert avec **notre** lecteur, valeur par valeur, avant l'envoi : une différence, une formule, un lien ou une partie inattendue, et rien n'est envoyé. 20 Mo au plus.

### P11. Journal

`agent.run` reçoit : `calculation_operations` (mots de la liste fermée), `calculation_rows` (tranche : `<100`, `<1000`, `<10000`, `<=50000`), `calculation_outcome`. Ni colonne, ni valeur, ni recette.

## Fichiers

| Fichier | Rôle |
|---|---|
| `backend/app/calculation/{values,sheet_reader,recipe,engine,words,workbook,process}.py` | paquet pur |
| `backend/app/services/document_access.py`, `search.py`, `drive_access.py` | `original()` |
| `backend/app/agents/capabilities/registry.py` | `table`, `calculate` |
| `backend/app/agents/mission/{calculations,tasks,context,prompts,plan,cost,checks,graph,running}.py` | tâches, recette, source |
| `backend/app/schemas/{missions,calculations}.py`, `backend/app/services/{missions,calculations}.py` | contrat, reprise |
| `backend/app/api/routes/missions.py`, `api/mission_runs.py`, `main.py` | routes, branchement |
| `backend/migrations/versions/0030_mission_calculations.py`, `app/db/tables.py` | colonne |
| `frontend/src/lib/{api,missions,errors}.ts`, `features/chat/{Calculations,CalculationView}.tsx` | écran |

## Tests par critère

| AC | Test |
|---|---|
| 1, 2 | `tests/calculation/test_sheet_reader.py` |
| 3, 5, 6 | `tests/calculation/test_engine.py` |
| 4 | `tests/calculation/test_recipe.py`, `tests/agents/test_mission_calculate.py` |
| 6 | `test_engine.py`, `tests/api/test_calculation_views.py` |
| 7 | `tests/agents/test_mission_calculate.py`, `test_mission_checks.py`, `tests/api/test_calculation_views.py` |
| 8 | `tests/calculation/test_workbook.py` |
| 9 | `tests/api/test_calculation_rights.py` (SECURITY) |
| 10 | `tests/agents/test_mission_calculate.py`, `test_calculation_rights.py` |
| 11 | `tests/api/test_calculation_logs.py` (SECURITY) |
| 12 | `frontend/src/features/chat/Calculations.test.tsx` et parcours à la main |

## Conformité à la constitution

- **Organisations et droits (X, XI)** : une seule porte (`DocumentAccess`), filtre SQL, relu à chaque ouverture ; rien de copié ailleurs.
- **Donnée, jamais instruction (XII)** : une cellule n'atteint le modèle que par l'échantillon ou le résultat, échappée ; la recette est contrôlée contre les vraies colonnes ; le code ne vient jamais d'un modèle.
- **Journaux** : mots fermés et tranches seulement.
- **Coût** : compris dans l'accord ; réouvrir ne coûte rien.

## Risques

| Risque | Réponse |
|---|---|
| Un titre mal reconnu | Le détail montre les lignes d'origine et ce qui est au-dessus ; la recette refuse une colonne absente |
| Un modèle choisit une mauvaise opération | La recette est affichée en mots simples ; l'attendu est contrôlé |
| Deux gros fichiers en même temps | Un enfant à la fois ; attente, puis refus après 60 s |
| Le moteur change de version | L'empreinte ne correspond plus : « ne peut plus être ouvert », jamais un autre nombre |
