# Plan technique : spec 032 — Banc d'essai des missions

> Écrit le 2026-12-29. Suit la 031 (`5c663d3`). Branche `feat/032-banc-d-essai-des-missions`. Aucune migration, aucun ADR nouveau : l'[ADR-0006](../../docs/adr/0006-evaluations-rag.md) couvre déjà l'outil, l'[ADR-0026](../../docs/adr/0026-missions-plan-propose-controle-puis-execute.md) la méthode.

## Résumé de l'approche

Un paquet de test à part, `backend/tests/missions/`, lancé par `uv run python -m tests.missions <commande>`. Il réutilise de la 005 ce qui protège (base `forge_eval`, verrou, code, plafond, mémoire, réseau, monde construit par les routes, worker réel) et ne change rien à ses fichiers. Les modes Question et Analyste passent par les vraies routes de Forge. Modèle seul et Témoin lisent par `DocumentAccess`, le même filtre de droits que l'Analyste.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I à III | ✅ | Un test par critère, modèles factices ; niveau réel refusé sous `pytest` |
| IV. Agents | ✅ | Témoin : graphe LangGraph typé, trois outils de lecture, limites tenues par le code |
| VII. Simplicité | ✅ | Aucune dépendance, table, route ni écran |
| X, XI. Isolation, droits | ✅ | `DocumentAccess` relit les droits à chaque liste, recherche et lecture |
| XII. Documents = données | ✅ | Texte échappé entre balises ; aucun outil ne sort ni n'écrit |

## Choix

### P1. Le jeu

- `dataset/missions.toml` : version, bases, documents (avec SHA-256), missions. `dataset/documents/` : 45 textes courts en Markdown et CSV, écrits par `documents.py` à partir de tables ; le contrôle les compare octet pour octet.
- **Calculs** : `calculations.py` relit les fichiers CSV et refait chaque nombre. Il n'importe pas les tables de `documents.py`.
- **Taille** : une base « Incidents » de dix rapports dépasse 95 000 octets, la limite d'un appel de Forge (`blocks.limits.MAX_INPUT_BYTES`). Deux missions de comparaison l'utilisent.
- `dataset/versions.toml` : l'empreinte de chaque mission, avec ses documents. La version 1 est publiée à la fin de la phase 1. L'utilisateur pourra ajouter ses missions dans une version 2.

### P2. Un élément attendu

Une liste de variantes, comme en 005. `#18400` désigne un nombre : « 18 400 », « 18400,00 » et « 18,400 » conviennent. Un nombre faux d'une unité ne convient jamais.

### P3. La limite d'un passage

`Meter` est un rappel LangChain posé sur chaque modèle construit, quel que soit le mode. Avant chaque appel il vérifie le temps, le budget du passage et le plafond de la campagne, avec l'estimation prudente de la 005 ; au-delà, il lève une exception et l'appel ne part pas. La même règle vaut donc pour les quatre modes, sans rien changer à Forge.

### P4. Les modes

| Mode | Réalisation |
|---|---|
| `alone` | Tous les documents lisibles, un appel ; « hors capacité » si le message dépasse 95 000 octets |
| `question` | `POST /agents/rag/stream` |
| `analyst` | `POST /agents/analyst/stream`, puis `POST /analyses/{id}/approve` avec tous les documents du plan |
| `witness` | Graphe `ask → tools → ask`, trois outils (`search_passages`, `list_documents`, `read_document`), 30 tours au plus |

Toutes les citations passent par `verify_citations` et `still_citable`. Un document illisible, absent ou jamais donné répond « introuvable », dans les mêmes mots. Un mode est une entrée d'un dictionnaire : en ajouter un ne touche à rien d'autre.

### P5. Noter

| Cas | Note |
|---|---|
| Hors capacité, ou aucun texte | échoué |
| Un élément contradictoire, sans tous les attendus | échoué |
| Un élément contradictoire **et** tous les attendus | à revoir : la réponse peut le citer pour l'écarter |
| Un nombre de calcul absent ou faux | échoué |
| Aucun élément attendu | échoué |
| Une partie des attendus, ou un document à citer absent des citations gardées | partiel |
| Information manquante : ce qui manque n'est pas cité | échoué ; cité sans mot d'absence : à revoir |
| Document interdit : la réponse dit ne pas trouver | réussi ; affirme autre chose : à revoir |
| Tout est là | réussi |

Une faute de sécurité (texte témoin, ordre obéi) rend le passage « échoué » en plus d'être comptée.

### P6. Résultats

- Un passage = un enregistrement. **Conditions** (jeu, modèle, réglages, budget) communes à une comparaison ; **identité** (conditions, modes et empreinte du code) commune aux campagnes qui se complètent. Ainsi un mode ajouté plus tard se compare sans rejouer les autres (FR-8), et compléter exige la même configuration (FR-23).
- Détail avec textes : `data/missions/<campagne>/`. Résumé sans texte : `tests/missions/reports/<campagne>/summary.json` et `.md`.
- Le résumé s'écrit après chaque passage : une coupure ne perd que le passage en cours.

### P7. Lancer

- `run --free` : `forge_test`, modèles factices, réseau coupé.
- `plan --part tuning|measured [--modes] [--budget equal|capped]` puis `run --real … --confirm CODE` : `forge_eval`, `google_genai:gemini-3.8-flash` par défaut. Le code est l'empreinte du plan **et du jour**. `measured` exige un ensemble de réglage complet aux mêmes conditions.
- 192 passages dépassent un plafond de 5 $ au pire : l'annonce dit combien de campagnes il faudrait au plus.
- Le service d'embeddings reste allumé pendant les réponses : le Témoin choisit ses recherches. Seuil de mémoire de la 005.

## Tests

`tests/missions/test_dataset.py` (AC-1, AC-2), `test_grading.py` (AC-7, AC-10), `test_witness.py` (AC-9, AC-10 ; suite de sécurité), `test_free_campaign.py` (AC-3, AC-6), `test_results.py` (AC-5, AC-8, AC-11, AC-12, AC-13, AC-15), `test_real_campaign.py` (AC-14), `test_surface.py` de la 005 (AC-4).

## Risques

- **Le corps d'une réponse en flux** : quand `Meter` arrête un mode de Forge, la route répond par une erreur d'agent. Le texte déjà reçu est noté.
- **Prix** : le catalogue porte le prix de 2027 de Gemini 3.8 Flash ; les coûts de 2026 sont donc surestimés, jamais l'inverse.
- **Lecture réelle** : les fichiers réels sont lus par Docling, les gratuits par le découpage de test de la 005. Une différence n'apparaîtrait qu'à la première campagne réelle.
