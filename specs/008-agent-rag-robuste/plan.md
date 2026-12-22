# Plan technique de la spec 008 — Agent RAG robuste

**État** — plan écrit le 22 décembre 2026. [Spec 008](spec.md) · [Tâches](tasks.md) · [ADR-0002, D10 amendée](../../docs/adr/0002-architecture-rag-multi-organisations.md)

## Résumé de l'approche

Le graphe fixe de l'agent `rag` gagne deux nœuds : `contextualize` rend une question de suite autonome, `rephrase` donne une seconde chance après un « non trouvé ». `RagContext.search` reçoit désormais le texte à chercher ; l'organisation, les bases et la personne restent liées par la route, hors de portée du modèle. Aucune migration, aucune nouvelle table, aucune nouvelle dépendance. La fidélité se mesure dans l'outil d'évaluation, avec un juge.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Q1 à Q5 tranchées le 2026-12-22. |
| II. TDD | ✅ | Chaque tâche commence par son test. |
| III. Pas de vrai LLM en test | ✅ | `FakeModels` et `FakeEmbedder` ; le juge est factice sous pytest. |
| IV. Agents déterministes | ✅ | Graphe fixe, au plus une relance ; prompts versionnés, données délimitées. |
| V. Un seul chemin vers le modèle | ✅ | Le graphe reçoit le modèle déjà construit ; le juge passe par `get_chat_model`. |
| VI. Contrat API | ✅ | Champs ajoutés dans les schémas Pydantic et dans `api.ts` dans la même tâche. |
| VII. Simplicité | ✅ | Pas de jugement des passages, pas de vérification en direct (Q3, Q4). |
| VIII. Observabilité | ✅ | Étapes en SSE, nombre d'appels et tokens au journal d'usage. |
| IX. Sécurité | ✅ | Texte produit par le modèle borné et cherché en SQL paramétré. |
| X. Isolation des organisations | ✅ | Aucune nouvelle requête : la recherche existante, avec RLS et filtre explicite. |
| XI. Aucune élévation de privilèges | ✅ | Bases, appartenance et droits Drive relus à chaque recherche. |
| XII. Documents = données | ✅ | Aucun passage fourni aux deux nouveaux nœuds ; aucun outil. |

## Conception de l'agent

```mermaid
graph TD
  START -->|premier message| retrieve
  START -->|question de suite| contextualize --> retrieve
  retrieve -->|aucun passage| no_documents --> END
  retrieve -->|passages| generate --> verify
  verify -->|non trouvé, première tentative| rephrase
  verify -->|sinon| END
  rephrase -->|autre formulation| retrieve_again
  rephrase -->|échec ou même question| END
  retrieve_again -->|aucun nouveau passage| END
  retrieve_again -->|au moins un nouveau passage| generate
```

### Nœuds

| Nœud | Rôle | En cas d'échec |
|---|---|---|
| `contextualize` | Un appel au modèle : réécrire la question à partir des 3 derniers échanges. | Question d'origine (FR-3). |
| `retrieve` | Cherche avec la question autonome, ou celle d'origine. | Question d'origine si seul le vecteur de la question réécrite manque ; sinon erreur d'agent, comme aujourd'hui. |
| `generate` | Inchangé : question d'origine et passages de la dernière recherche. | Première tentative : erreur, comme aujourd'hui. Seconde : la première réponse est gardée. |
| `verify` | Inchangé. | Inchangé. |
| `rephrase` | Un appel au modèle : la même demande avec d'autres mots. Il ne reçoit **que** la question cherchée. | Première réponse gardée. |
| `retrieve_again` | Seconde recherche ; compare les identifiants de passages avec la première. | Première réponse gardée. |

- « Non trouvé » veut dire l'issue `not_found` seulement. `no_source` (réponse sans citation valide) ne déclenche rien : ce n'est pas un problème de recherche.
- La seconde réponse s'appuie sur les passages de la seconde recherche seuls. La vérification des citations et des fichiers Drive porte donc sur un seul ensemble, celui de la réponse affichée (FR-13).
- La seconde réponse n'est affichée que si elle aboutit (`answered`). Un second « non trouvé », ou une réponse sans source, laisse la première.
- L'état garde la première réponse vérifiée avec ses passages. Si la seconde tentative n'aboutit pas, on revient à cet ensemble complet.
- Le graphe n'a toujours ni outil ni checkpointer.

### Prompts (`prompts.py`, nouvelle version `rag-v3`)

- Le prompt de réponse ne change pas.
- `CONTEXTUALIZE_PROMPT` : rendre la dernière question compréhensible seule, dans sa langue ; la recopier si elle l'est déjà ou si le sujet change ; ne pas répondre. Les questions et réponses passées sont échappées dans une zone de données. Chaque réponse passée perd ses marqueurs de citation et est coupée à 600 caractères.
- `REPHRASE_PROMPT` : une seule autre formulation, avec des synonymes ou les termes probables du document, sans répondre.
- La sortie passe par une fonction pure `search_query(text) -> str | None` : espaces réduits, guillemets autour retirés, `None` si le texte est vide, dépasse 500 caractères ou contient un caractère interdit. Rien d'autre n'est interprété.

**Limite assumée** : une réponse passée peut répéter un texte piégé d'un document, et `contextualize` la lit. L'effet est borné : elle ne peut changer que les mots cherchés, jamais les bases, les droits ni les outils, et la question cherchée est affichée. Un test le prouve (AC-9). `rephrase`, lui, ne reçoit ni réponse ni passage.

### Contexte d'exécution

- `RagContext.search(query: str | None)` : `None` cherche la question d'origine, avec le vecteur déjà calculé avant le flux. La route garde ainsi son 503 `embedding_model_unavailable` avant le premier événement, et l'échec d'une réécriture a toujours un repli prêt.
- Un autre texte est vectorisé dans l'appel, sans connexion tenue, avec le délai de `embed_question`. Une erreur dédiée `QueryEmbeddingError` permet le repli.
- `RagContext.robust: bool` active les nouveaux nœuds.
- Chaque appel passe par `drive_access.passages_in`, donc relit l'appartenance à la base et applique le contrôle Drive de la 006 (réponse de Google gardée cinq minutes au plus). `rag.retrieval` garde la recherche de la réponse affichée ; les compteurs Drive du journal additionnent les deux.

## Contrat API

Aucune route nouvelle. Champs et événements ajoutés :

| Élément | Ajout |
|---|---|
| SSE `step` | `{"name": "contextualization"}`, `{"name": "rephrasing"}`. |
| SSE `step` `retrieval`, `status: start` | `query` : texte cherché, seulement s'il diffère de la question. |
| `RagResult` et SSE `final` (`RagFinal`) | `searched_question: str \| None` : question cherchée pour la réponse affichée, `null` si c'est celle de la personne. |

Les fragments `token` viennent toujours du seul nœud `generate`. À la réception de `rephrasing`, l'interface vide le brouillon ; `final` remplace le texte dans tous les cas.

La question cherchée n'est pas conservée en base : aucune colonne à ajouter. Elle s'affiche tant que la conversation est à l'écran, comme les étapes.

## Frontend

- `api.ts` : types et lecture stricte des nouveaux champs ; un `query` ou un `searched_question` mal formé invalide l'événement.
- `useChat.ts` : brouillon vidé à `rephrasing`.
- `ChatPanel.tsx` : « Compréhension de la question… », « Nouvelle formulation… », puis « Recherche : … » en texte React sous les étapes.

## Données et persistance

Aucune migration. Vérifié pour chaque rôle Postgres :

| Rôle | Besoin de la 008 |
|---|---|
| `forge_app` | Mêmes lectures et mêmes insertions qu'aujourd'hui. `audit_log.details` accepte déjà des clés plates de type entier ou booléen. |
| `forge_worker`, `forge_dispatcher`, `forge_owner` | Aucun changement. |

**Journal d'usage** (`agent.run`) : `model_calls`, `input_tokens`, `output_tokens`, `second_search`. Il n'enregistre aujourd'hui aucun token : c'est un ajout. Les tokens viennent de `usage_metadata` ; si un fournisseur n'en donne pas pour un des appels, le total vaut `null` plutôt qu'un chiffre faux. Une exécution en échec ou interrompue journalise les appels déjà terminés.

**Réglage** : `RAG_ROBUST_STEPS` (vrai par défaut), ajouté à `.env.example`. Il sert à revenir en arrière et à la mesure sans les étapes.

## Évaluations

- **Jeu** : quatorze questions de suite dans un fichier à part, `dataset/follow_ups.toml`, avec leur propre empreinte (amendement du 2026-12-22 : une catégorie `follow_up` dans `questions.toml` aurait changé la version publiée du jeu et rompu la comparaison avec la référence). Chacune porte `previous` (les questions posées avant, dans la même conversation) et `standalone` (la formulation autonome de référence). Le contrôle de cohérence exige ces champs, deux changements de sujet et deux réponses en base interdite. Les questions existantes gardent leur texte et leur identifiant.
- **Niveau 1 (gratuit)** : le modèle factice rend `standalone`. On prouve la mécanique, pas la qualité.
- **Avec et sans les étapes** : pour une question isolée, « sans » est exactement la première tentative, déjà tracée ; pas de second appel payant. Seules les questions de suite sont posées une seconde fois, étapes désactivées.
- **Fidélité** : une fonction pure découpe la réponse en affirmations citées. Le juge reçoit l'affirmation et les passages cités, et répond par un verdict fermé (`SUPPORTED`, `NOT_SUPPORTED`). Une réponse illisible compte comme « non jugée » et s'affiche à part. Le juge est Claude Opus 5.5, y compris pour noter ses propres réponses : la relecture humaine sert à mesurer ce biais.
- **Relecture** : 20 affirmations tirées de façon déterministe, dont tous les « non soutenu » dans cette limite. L'utilisateur tranche par une commande sur le modèle de `review` ; le rapport donne l'accord avec le juge.
- **Vecteur d'une question réécrite** (amendement du 2026-12-22) : il ne peut pas être calculé en phase A. Le service d'embeddings reste allumé en phase B pour un modèle distant, puis s'arrête. L'ADR-0006 interdit bge-m3 et le modèle local en mémoire ensemble : le modèle local répond aux questions isolées, étapes désactivées, et sa mesure avec les étapes (Q5) est reportée. **Confirmé par l'utilisateur le 2026-12-22** (ADR-0011).
- **Coût** : l'annonce du niveau 3 compte les appels au plus haut (trois pour une question isolée, quatre pour une question de suite, plus le juge, limité à 120 affirmations). Si l'estimation dépasse 5 $, la campagne ne démarre pas. Code de confirmation donné par l'utilisateur seul.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/app/agents/rag/{graph,context,prompts}.py` | modifier | Nœuds, contexte, prompts |
| `backend/app/agents/rag/queries.py` | créer | `search_query`, pur |
| `backend/app/api/routes/agents.py` | modifier | Recherche par texte, événements, journal |
| `backend/app/services/model_gateway.py` | modifier | Détails du journal d'usage |
| `backend/app/schemas/agents.py`, `frontend/src/lib/api.ts` | modifier | Contrat |
| `backend/app/core/config.py`, `.env.example` | modifier | `RAG_ROBUST_STEPS` |
| `frontend/src/features/chat/{useChat.ts,ChatPanel.tsx}` | modifier | Affichage |
| `backend/tests/evaluations/` | modifier | Jeu, campagne, rapport |
| `backend/tests/evaluations/faithfulness.py` | créer | Affirmations, verdicts, accord |
| `docs/` | modifier | Architecture, bases de connaissances, évaluations |

## Stratégie de test

| Critère | Test | Type |
|---|---|---|
| AC-1, AC-2 | `tests/agents/test_rag_graph.py` : texte reçu par la recherche et par le modèle, nombre d'appels | unitaire |
| AC-3 | `tests/agents/test_rag_queries.py` et `test_rag_graph.py` : vide, trop long, erreur du modèle, vecteur indisponible | unitaire |
| AC-4 | `ChatPanel.test.tsx`, `sse.test.ts`, test API du flux | UI et API |
| AC-5, AC-6 | `test_rag_graph.py` : seconde réponse, aucun nouveau passage, quatre appels au plus | unitaire |
| AC-7 | Tests API sur `kb_world` et `drive_world` : autre organisation, base interdite, fichier Drive interdit, droit retiré entre les deux recherches | API et base |
| AC-8 | Test API en base confidentielle : un seul modèle construit | API |
| AC-9 | `test_rag_prompt.py` et `test_rag_graph.py` : passage piégé, réponse passée piégée, aucun outil | unitaire |
| AC-10 | Test API avec textes sentinelles dans tous les journaux ; total des tokens | API |
| AC-11 | `test_rag_graph.py` : citation d'un passage de la première recherche retirée | unitaire |
| AC-12 | `tests/evaluations/test_campaign_scenarios.py` | évaluation, niveau 1 |
| AC-13 | `tests/evaluations/test_faithfulness.py` | unitaire |
| AC-14 | Campagne de niveau 3, avec l'accord de l'utilisateur | live |

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| La réécriture déforme une bonne question. | Question cherchée affichée ; changements de sujet dans le jeu ; retour arrière par réglage. |
| Une question de suite attend un appel de plus. | Durée mesurée par question ; un seul appel, aucun pour le premier message. |
| Le modèle local réécrit mal. | Sortie bornée, repli sur la question d'origine, mesure à part (Q5). |
| Le juge se trompe. | Échantillon relu, accord publié avec le taux. |
| Les questions de suite changent d'une campagne à l'autre. | Empreinte à part ; `compare` ne garde que les questions communes, et l'annonce. |

## ADR

ADR-0002 : D10 et la feuille de route amendées (Q1, Q3, Q4). ADR-0011, ajouté le 2026-12-22 après la revue : juge de fidélité et mémoire du niveau 3.
