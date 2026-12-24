# Plan technique de la spec 013 — Quotas par personne et par organisation

**État** : validé par l'utilisateur le 2026-12-23. [Spec 013](spec.md) · [ADR-0015](../../docs/adr/0015-compteur-de-depense-de-la-plateforme.md) (accepté)

## Résumé de l'approche

Avant chaque appel payant, Forge ajoute son coût maximal à trois comptes (personne, organisation, plateforme) dans une seule transaction courte. Après l'appel, elle rend la différence avec le coût réel.

Un arrêt brutal ne rend rien : la réserve reste donc comptée, sans aucun balayage.

Tout modèle donné à un agent est enveloppé dans un objet qui fait ce compte. Un agent ne reçoit jamais le modèle nu, donc aucun appel ne peut l'éviter.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Q1 à Q10 tranchées. Écarts et interprétations en fin de plan. |
| II. TDD | ✅ | Chaque tâche commence par son test. Les gardes de sécurité sont vues rouges d'abord. |
| III. Pas de vrai LLM en test | ✅ | `FakeModels`, prix de test, horloge injectée. |
| IV. Agents déterministes | ✅ | Prompts inchangés. Le budget est du code, aucun modèle ne le voit. |
| V. Un seul chemin vers le modèle | ✅ | `get_chat_model()` inchangé ; le registre enveloppe ce qu'il rend. |
| VI. Contrat API | ✅ | Schémas Pydantic et `api.ts` dans la même tâche. |
| VII. Simplicité | ✅ | Aucune dépendance, aucun service, aucune tâche de fond. |
| VIII. Observabilité | ✅ | Coût et limite atteinte au journal d'usage. |
| IX. Sécurité | ✅ | Montants bornés, `extra="forbid"`. Un compte illisible bloque l'appel payant. |
| X. Isolation des organisations | ✅ | RLS forcé ; le total de la plateforme n'est lisible par personne (ADR-0015). |
| XI. Aucune élévation de privilèges | ✅ | Droits vérifiés avant le budget. Voir une dépense ne donne aucun droit. |
| XII. Documents = données | ✅ | Aucun texte n'entre dans un calcul de limite, seulement sa taille. |

## Choix

**P1. La réserve est comptée tout de suite, le reste est rendu ensuite.** Écarté : garder les réserves à part et les ajouter à chaque contrôle. Il faudrait alors transformer en dépense les réserves abandonnées après un arrêt du serveur (FR-15), donc un balayage.

**P2. Le total d'une organisation est la somme de ses personnes.** Aucun second compteur, donc aucun écart possible (AC-16).

**P3. Le total de la plateforme est une table globale, derrière une fonction `SECURITY DEFINER`.** L'API ne peut pas lire cette table. Détail et options écartées dans l'[ADR-0015](../../docs/adr/0015-compteur-de-depense-de-la-plateforme.md).

**P4. Un modèle enveloppé, avec le compte de la personne donné à chaque exécution.** Écartés, après vérification dans les paquets installés :

| Option | Pourquoi non |
|---|---|
| Intergiciel LangChain (`wrap_model_call`) | `SummarizationMiddleware` de deepagents 0.7.41 appelle le modèle directement, sans passer par lui |
| Callbacks | Un oubli dans la configuration passe inaperçu |
| `rate_limiter` de LangChain | Ne reçoit ni les messages, ni les outils |
| Variable de contexte (`ContextVar`) | Un compte absent ou d'une autre personne resterait possible |
| Compter seulement dans les routes | Une route ne voit pas les appels d'`assistant` avant qu'ils partent |

**P5. L'Analyste réserve son analyse en une fois.** Ses appels n'écrivent alors plus rien dans les comptes : pas de double compte.

**P6. Pas de nouvelle tentative cachée.** Le modèle est construit par `bounded()`, comme pour l'Analyste : un appel = une requête. L'enveloppe refait elle-même jusqu'à deux essais, seulement si le refus n'est pas facturé et si rien n'a été reçu. Le comportement actuel avec Gemini (3 essais) est donc gardé, sans coût supplémentaire. L'Analyste garde ses propres essais.

## Compter et réserver

### Les trois comptes

| Compte | Où | Qui le lit |
|---|---|---|
| Personne | `person_spending` : une ligne par organisation, personne et mois | la personne, Propriétaires et Admins |
| Organisation | somme de `person_spending` pour le mois | Propriétaires et Admins |
| Plateforme | `platform_spending` : une ligne par mois | personne, par aucune route |

La limite appliquée est la plus basse entre celle de l'organisation et le plafond de l'exploitant.

### Réserver (`services/spending.py`, `reserve`)

Une transaction `READ COMMITTED`, dans cet ordre fixe :

1. **Plateforme** : la fonction ajoute le montant si le plafond le permet. Sa ligne sert aussi de verrou unique : les réservations passent une par une.
2. **Personne** : lecture du rôle et des limites, puis ajout si `dépensé + montant ≤ limite`.
3. **Organisation** : somme du mois, comparée à sa limite.
4. **Réservation** : une ligne avec son identifiant.

Un seul refus annule tout. Les trois contrôles sont faits, et la limite nommée est la première atteinte dans l'ordre personne, organisation, plateforme.

- **Pourquoi un seul verrou** : sans lui, deux personnes d'Acme liraient la même somme et passeraient toutes les deux. Un verrou par organisation en plus n'apporterait rien, puisque la ligne de la plateforme est de toute façon partagée.
- **Contention** : environ 18 ms par réservation, 190 ms quand dix arrivent ensemble (médianes, T028), sans rapport avec la durée d'une réponse. Une attente de plus de 5 secondes (`lock_timeout`) compte comme un compte indisponible : l'appel n'a pas lieu.
- **Interblocage** : la réservation est toujours la **dernière** étape d'une transaction. Celles qui tiennent déjà un verrou (analyse, conversation) prennent la plateforme après ; aucune transaction ne fait l'inverse. La clé étrangère d'une réservation vise `person_spending`, pas `organizations`, pour ne pas attendre un dépôt ou un changement de règles.
- Aucune connexion n'est tenue pendant l'appel au modèle.

### Rendre (`settle`)

Même ordre. La réservation passe à « réglée » avec `WHERE settled_at IS NULL` : la rendre deux fois ne compte qu'une fois. Réserver deux fois avec le même identifiant non plus. Un identifiant déjà réglé ne peut plus rien couvrir.

- Si le coût réel dépasse la réserve, il est compté en entier et une erreur est journalisée sans contenu. Cela suppose un fournisseur qui ne respecte pas la sortie maximale.
- Si le remboursement échoue, la réserve reste comptée.

### Mois (FR-16)

Le mois est le premier jour du mois civil à `Europe/Paris`, calculé avec l'horloge injectée et `zoneinfo` (`tzdata` est déjà installé). La réservation porte son mois ; le remboursement s'y applique, même après minuit. Le changement d'heure ne joue pas : seule la date locale compte.

### Coût maximal d'un appel

> (octets envoyés + 2 000) × prix d'entrée + 16 000 × prix de sortie

- **Octets envoyés** : les messages entiers (texte, appels d'outils, champs ajoutés) et la définition des outils, telle que le fournisseur la reçoit. `input_bytes` ne compte aujourd'hui que le texte, ce qui ne suffit pas pour `assistant`.
- **Suppléments** : `ModelCost` gagne un palier facultatif (seuil, prix d'entrée, prix de sortie). Claude Haiku 5.5 : au-delà de 100 000 tokens. GPT-5.5 et les autres GPT concernés : au-delà de 272 000. La réserve l'applique dès que les octets dépassent le seuil ; le coût réel, selon les tokens déclarés.
- **Sortie** : 16 000 tokens, réflexion comprise, pour tous les agents (Q6). `LLM_MAX_TOKENS` reste un maximum que l'exploitant peut baisser.
- **Coût réel** : somme de l'usage déclaré par tous les morceaux du flux (R1). Les tokens lus dans un cache du fournisseur sont comptés au prix plein : au pire, Forge compte un peu trop.
- **Appel non facturé** : règle de la 012 (429, et 5xx de Google). Étendue à toute erreur 4xx, chez tous les fournisseurs (« Validé », point 2).

Réserves **calculées, non mesurées**, au prix du catalogue :

| Modèle | `rag`, question simple (≈ 38 Ko avec la marge) | `assistant`, premier appel (≈ 16 Ko) |
|---|---|---|
| Gemini 3.8 Flash | 0,18 $ | 0,14 $ |
| Gemini 4 Carbon, Claude Opus 5.5 | 0,47 $ | 0,38 $ |
| Claude Haiku 5.5 | 0,01 $ | 0,01 $ |

Un Invité avec Claude Opus 5.5 est donc refusé quand il lui reste moins de 0,47 $. C'est l'effet accepté en Q5.

## Le passage unique

### `MeteredModel` (`core/llm/metered.py`)

C'est un `BaseChatModel` qui **contient** le modèle du fournisseur et n'en hérite pas.

- `ainvoke` et `astream` aboutissent toujours à `_agenerate` ou `_astream` (vérifié, langchain-core 1.8.4). L'enveloppe les définit tous les deux et refuse les appels synchrones.
- `bind_tools` met les outils en forme avec le modèle du fournisseur, puis les garde sur l'enveloppe. La taille exacte est donc connue avant l'appel.
- Ordre : réserver → appeler → lire l'usage → rendre, dans un `finally` protégé contre l'annulation. Coupure ou usage absent : la réserve entière reste.
- Le refus est une exception marquée « à ne pas retenter » : `SummarizationMiddleware` l'aurait sinon rejouée deux fois.
- Sans compte, un modèle payant lève une erreur. Un modèle de la plateforme n'ouvre aucun compte : 0 $, même si les comptes sont indisponibles.
- `profile` et `model_name` sont ceux du modèle contenu : deepagents en a besoin pour résumer au bon moment.

### Registre

`get(name, entry, account)` rend un graphe compilé pour cette exécution, avec l'enveloppe et le compte de la personne. Seul le client du fournisseur reste en cache. La compilation prend environ 30 ms pour `assistant` et 5 ms pour les autres (mesuré).

La propriété `models`, qui expose la fabrique nue, est supprimée. LangGraph Studio et les évaluations gardent le modèle nu : ils sont hors périmètre.

### Vérifié par une expérience (modèle factice, sans réseau)

| Refus pendant `assistant` | Résultat |
|---|---|
| Au premier appel d'un sous-agent | Le message suivant marche : deepagents ajoute une réponse à l'appel d'outil resté ouvert |
| Après le sous-agent | Le message suivant marche, le résultat du sous-agent est gardé |

L'état conservé reste donc valable. La réparation n'est vérifiée que contre un modèle factice ; un test la fixe.

### Enveloppe d'ouverture

Pour refuser **avant** de créer quoi que ce soit, le premier appel nécessaire est réservé dans la transaction qui crée la conversation, en dernière étape. Un refus annule les deux. L'appel désigné utilise ensuite cette réserve au lieu d'en ouvrir une autre.

| Agent | Appel couvert | Taille réservée |
|---|---|---|
| `rag`, configurés | la réponse (nœud `generate`), pas la reformulation qui la précède | question, historique, instructions, consignes, et 32 Ko de passages |
| `assistant` | le premier appel | messages conservés, message envoyé, et 16 Ko de consignes et d'outils |
| Analyste, préparation | le premier appel (`understand`) | sa taille exacte |
| Analyste, analyse | toute l'analyse | maximum annoncé moins la préparation |

- Les consignes et outils d'`assistant` font environ 11 Ko (mesuré). Un test vérifie qu'ils tiennent dans 16 Ko, au format de chaque fournisseur.
- L'enveloppe jamais utilisée (aucun passage, page fermée avant l'ouverture du flux) est rendue par la fin de la réponse HTTP, écrite même si le flux n'a jamais commencé. Le mécanisme existe pour l'Analyste (`_Response`) ; il passe dans `api/events.py`.

## Conception par agent

Type d'agent, graphes et prompts : inchangés. Aucun nouvel outil, sous-agent ni `interrupt_on`.

### `rag` et agents configurés

- Reformulation, seconde recherche et seconde réponse réservent chacune leur appel. Un refus suit le chemin d'échec existant : l'étape est sautée, la première réponse reste.
- **Passages** : 32 Ko au plus au total, soit 4 Ko en moyenne pour chacun des 8. Un passage fait 400 tokens au plus, donc 2 Ko environ : la borne ne devrait jamais jouer. Au-delà, les moins bons sont retirés avant le modèle. La réserve ne dépend ainsi jamais du résultat de la recherche (FR-21).
- Réponse coupée par la longueur : `truncated`, affiché.

### `assistant`

- Chaque appel suivant réserve sa taille exacte. Refus : le graphe s'arrête entre deux appels, le texte affiché reste, puis `notice` et `done`.
- `invoke` rend le texte déjà écrit, avec `incomplete`.

### Analyste

- La préparation réserve appel par appel. Si `select` est refusé, le flux finit par une erreur `spending_limit_reached`, sans plan.
- **Accord** : la réserve est la dernière étape de la transaction d'accord. Son identifiant est celui de l'analyse. Un refus annule tout : le plan reste en attente, rien n'est lu.
- Pendant l'analyse, un compte **prépayé** additionne les coûts réels sans toucher à la base. Le `Meter` garde ses propres limites.
- À la fin ou à l'arrêt, le reste est rendu avant l'événement `done`. Après un arrêt brutal, tout reste compté ; le bail de 6 minutes permet de relancer, sans rien rembourser.
- `Meter.call` laisse passer un refus de budget au lieu d'en faire un échec du modèle, et ne le compte pas.

`reserve` et `settle` ne connaissent aucun agent : c'est la partie que la 018 reprendra (AC-12).

## Refus et non-révélation

1. Session, organisation, permission, agent, bases, conversation, modèle : code et réponses inchangés.
2. Budget, en dernier. Donc un agent ou une base inaccessible répond pareil, limite atteinte ou non.

Le refus est un `409 spending_limit_reached`, journalisé dans une transaction séparée comme les refus actuels. `ErrorBody` gagne `spending`, présent pour ce code seulement :

| Champ | Contenu |
|---|---|
| `limit` | `person`, `organization` ou `platform` |
| `renews_on` | premier jour du mois suivant |
| `free_model_available` | un modèle de la plateforme est permis pour cet agent et ces bases |
| `needed_usd` | accord d'une analyse seulement |
| `available_usd` | accord d'une analyse, et seulement si la limite atteinte est celle de la personne |

- Aucun montant de l'organisation ni de la plateforme n'est donné.
- Compte indisponible : 500 `agent_error` avant le flux, événement `agent_error` pendant.
- **Document exclu** : il est retiré avant le modèle (006), donc il n'entre ni dans un envoi, ni dans un coût. La taille réservée ne dépend pas de la recherche.
- **Ce qui reste visible** : un refus « plateforme » apprend que le total est épuisé. C'est accepté en Q8.

## Modèle sans prix

`_usable` refuse tout modèle payant sans prix, pour tous les agents, à l'exécution comme dans la liste des modèles utilisables. Un modèle de la plateforme reste permis, sauf pour l'Analyste (012). Aujourd'hui, aucun modèle utilisable ne change d'état.

## Départs et changements de rôle

| Événement | Dépense du mois | Limite particulière |
|---|---|---|
| Changement de rôle | gardée | retirée, avec une entrée au journal |
| Départ | gardée, sur la ligne « personnes parties » | supprimée avec l'adhésion |
| Retour | la personne reprend son compte du mois | aucune |
| Retrait pendant une réponse | l'appel en cours est réglé | l'appel suivant est refusé : plus d'adhésion |

## Contrat API

| Méthode | Chemin | Permission | Requête | Réponse | Erreurs propres |
|---|---|---|---|---|---|
| GET | `/organization/spending/me` | `spending:read_own` | | `MySpending` | |
| GET | `/organization/spending` | `spending:manage` | | `SpendingOverview` | |
| PUT | `/organization/spending/limits` | `spending:manage` | trois montants | `SpendingOverview` | 422 `limit_above_platform_cap` |
| PUT | `/organization/members/{user_id}/spending-limit` | `spending:manage` | `{limit_usd}`, `null` pour la retirer | 204 | 404 `not_found`, 422 `limit_above_platform_cap` |

- `spending:read_own` : les quatre rôles. `spending:manage` : Propriétaire et Admin.
- Gina ou une personne inconnue : même 404.
- Montants reçus : nombre de 0 au plafond, deux décimales au plus, `extra="forbid"`.
- `MySpending` : dépensé, réservé, limite, reste, `renews_on`. Rien sur l'organisation.
- `SpendingOverview` : limites, plafond par organisation, mois en cours et précédent. Pour chaque mois : total, personnes (nom, rôle, dépense), personnes parties. Une dépense y comprend les réserves en cours. La limite de chaque personne n'est donnée que pour le mois en cours.
- `RagFinal` et `RagResult` gagnent `truncated`. `RunResponse` gagne `incomplete` : `spending_limit`, `max_output` ou `null`.

**Événements SSE** : `notice` gagne deux codes pour `assistant`, `spending_limit_reached` (avec `spending`) et `answer_truncated`. `error` gagne `spending_limit_reached` pour l'Analyste.

## Données et persistance

Migration `0012_spending.py` (`down_revision = "0011"`), en SQL explicite.

| Objet | Contenu |
|---|---|
| `organizations` | + `organization_limit_micros`, `member_limit_micros`, `guest_limit_micros`, `bigint`, ≥ 0. Valeurs de Q3 pour les lignes existantes, puis `DROP DEFAULT` : la création les écrit |
| `memberships` | + `spending_limit_micros`, `bigint`, nul possible, ≥ 0 |
| `person_spending` | clé `(organization_id, user_id, month)` ; `used_micros` ≥ 0 ; clés vers `organizations` et `users`, pas vers `memberships` |
| `spending_reservations` | clé `(organization_id, user_id, id)` ; `month`, `amount_micros`, `spent_micros`, `created_at`, `expires_at`, `settled_at` ; clé vers `person_spending` |
| `platform_spending` | clé `month` ; `used_micros` ≥ 0 ; aucune organisation |

- `month` : `CHECK` premier jour du mois.
- `spent_micros` et `settled_at` : nuls ensemble ou remplis ensemble.
- `expires_at` ne sert qu'à l'affichage : passée cette heure, une réserve non réglée est montrée comme dépensée. 10 minutes pour un appel, 36 pour une analyse.
- Aucun `DELETE` : une ligne par appel payant est gardée, sans aucun texte.
- **Retour arrière** : suppression des tables, des colonnes et de la fonction. Les dépenses comptées sont perdues.

### Droits de chaque rôle

| Objet | `forge_app` | `forge_spending` (nouveau, `NOLOGIN`) | `forge_worker`, `forge_dispatcher`, `forge_self_reader` |
|---|---|---|---|
| `organizations`, `memberships` | inchangé, suffisant | aucun | inchangé ; les fonctions `app_my_*` ne rendent pas les nouvelles colonnes |
| `person_spending` | `SELECT`, `INSERT`, `UPDATE (used_micros)` | aucun | aucun |
| `spending_reservations` | `SELECT`, `INSERT`, `UPDATE (spent_micros, settled_at)` | aucun | aucun |
| `platform_spending` | **aucun** | `SELECT`, `INSERT`, `UPDATE` | aucun |
| `app_count_platform_spending(date, bigint, bigint)` | `EXECUTE` | propriétaire | aucun, `PUBLIC` compris |

La fonction rend seulement vrai ou faux. Elle est `VOLATILE`, avec le `search_path` figé des autres. Le troisième argument est le plafond ; `NULL` pour rendre un montant.

### RLS (`ENABLE` et `FORCE`)

| Table | Lecture | Écriture |
|---|---|---|
| `person_spending` | organisation active : il faut la somme | organisation active **et** personne courante |
| `spending_reservations` | organisation active **et** personne courante (`app_owner_isolation`) | idem |
| `platform_spending` | table globale, sans RLS | par la fonction seulement |

La base ne distingue pas les rôles d'organisation. Ne montrer à Eve que son compte est donc un filtre du code, comme pour le journal d'audit. Il est testé par AC-16.

### Réglages

`ORGANIZATION_MONTHLY_CAP_USD` (100) et `PLATFORM_MONTHLY_CAP_USD` (200), supérieurs à 0, dans `config.py` et `.env.example`. Un changement demande un redémarrage.

### Listes fermées et inventaires

| Liste | Changement |
|---|---|
| `AuditAction` (code et `api.ts`) | + `spending.limits_updated` (cible `organization`), `spending.member_limit_updated` (cible `member`) |
| `ck_audit_events_target_type`, issues, `RunResult` | aucun |
| `OrganizationPermission`, matrice, `test_authz`, `test_permission_matrix`, libellés du journal | + 2 permissions |
| `UNSAFE_ROUTES_REVIEWED`, `route_requests.py` | + 2 routes en écriture ; 4 routes à exercer |
| `GLOBAL_TABLES`, `FORGE_ROLES` | + `platform_spending`, `forge_spending` |
| `APP_PRIVILEGES`, `COLUMN_PRIVILEGES`, `SECURITY_DEFINER_WHITELIST` | tables et fonction ci-dessus |
| `ORG_TABLES` et échantillons, `WRITES`, `NEW_TABLE_ACCESS` | + 2 tables |
| `EXPECTED_TABLES`, `TABLES_ADDED_BY_0012` | + 3 tables |
| `TABLES_ADDED_BY_013`, `ROUTES_ADDED_BY_013` (`tests/evaluations/test_surface.py`) | à créer |
| `test_config.py`, `test_registry.py`, `test_single_model_path.py` | réglages, signature du registre, passage unique |

## Frontend

Un onglet **« Dépenses »**, dans « Travailler », visible de tous les rôles. Il suit le style de la 009 (`RESTYLED`, `PageHeader`). Un seul écran évite de disperser limites et montants entre « Membres » et « Organisation ».

| Partie | Qui | Contenu |
|---|---|---|
| Ma dépense | tous | dépensé, réservé, limite, reste, date de renouvellement, mention de FR-19 |
| Limites de l'organisation | Propriétaire, Admin | trois champs, plafond de l'exploitant rappelé, « Enregistrer » |
| Dépense par personne | Propriétaire, Admin | choix du mois, tableau, total, « Personnes parties », limite particulière par personne |

- **Montants** : `formatSpending` arrondit au centime supérieur ; une dépense non nulle vaut au moins 0,01 $. Le total affiché peut donc différer de quelques centimes de la somme des lignes ; le tableau le dit.
- **Refus dans le chat** : message par limite, date, et conduite à tenir. Exemple : « Vous avez atteint votre limite du mois. Elle se renouvelle le 1er février. Contactez un administrateur. » Si un modèle gratuit est permis : « ou commencez une conversation avec un modèle gratuit ». Précisé à la revue : une personne qui a `spending:manage` lit « Vous pouvez changer cette limite dans l'onglet « Dépenses » », ou « Contactez l'exploitant de la plateforme » pour la limite de la plateforme.
- **Mentions** : « Incomplet : limite de dépense atteinte. » et « Réponse coupée : longueur maximale atteinte. », sous la réponse.
- **Plan de l'Analyste** : le refus s'affiche dans `PlanCard`, avec les montants. Le plan et ses boutons restent.
- **Accessibilité** : refus en `role="alert"`, mentions et enregistrement en `role="status"`, tableau avec en-têtes, champ et erreur liés, tout au clavier.
- États : chargement, erreur, aucune dépense, enregistrement refusé.

## Journal

| Action | Détails |
|---|---|
| `spending.limits_updated` | ancienne et nouvelle valeur de chaque limite changée, en millionièmes |
| `spending.member_limit_updated` | `user_id`, ancienne et nouvelle valeur, `null` si aucune |
| `agent.run`, tous les agents | + `cost_micros` ; + `model_calls` pour `assistant` |
| `agent.run` refusé | `reason: spending_limit_reached`, `spending_limit` |
| `agent.run` arrêté en route | résultat existant `stopped`, même raison |

Le coût vient du compte de l'exécution, pas d'un second calcul. Aucun texte n'y entre.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `infra/postgres/initdb/20-knowledge-bases.sql` | modifier | rôle `forge_spending` ; ce script est déjà rejoué par `dev.ps1` et `check.ps1` |
| `backend/migrations/versions/0012_spending.py`, `app/db/tables.py` | créer, modifier | données, RLS, droits, fonction |
| `backend/app/services/spending.py` | créer | réserver, rendre, comptes, limites, vues |
| `backend/app/core/llm/metered.py` | créer | modèle enveloppé, contrat du compte |
| `backend/app/core/llm/{costs,catalog}.py` | modifier | taille complète, paliers |
| `backend/app/agents/registry.py`, `agents/checkpoints.py`, `agents/rag/{graph,context}.py`, `agents/blocks/limits.py` | modifier | compte par exécution, taille conservée, étapes sautées, refus |
| `backend/app/api/routes/spending.py`, `schemas/spending.py` | créer | contrat |
| `backend/app/api/routes/agents.py`, `api/{events,analysis_runs}.py`, `services/{analyses,model_gateway,organizations,memberships}.py` | modifier | ouverture, fin, accord, prix, valeurs de départ, changement de rôle |
| `backend/app/core/{authz,config,errors}.py`, `schemas/{agents,errors,audit}.py`, `.env.example`, `app/main.py` | modifier | permissions, réglages, contrat |
| `backend/tests/evaluations/{campaign,test_surface}.py`, `tests/fakes/{catalog,models}.py` | modifier | voir « Existant » |
| `frontend/src/features/spending/*` | créer | écran |
| `frontend/src/App.tsx`, `features/chat/*`, `features/audit/auditFormat.ts`, `lib/{api,errors,models}.ts` | modifier | onglet, refus, mentions, libellés |
| `docs/architecture.md`, `docs/conventions.md`, `docs/backend/*`, `docs/frontend/*`, `backend/CLAUDE.md` | modifier | routes, données, rôle Postgres, règle « jamais de modèle nu » |

## Existant

- **Prix de Gemini 3.8 Flash** : le catalogue porte déjà le prix de 2027, double de l'actuel. Jusqu'au 1er janvier 2027, Forge compte donc deux fois trop pour ce modèle. Sans effet durable : on ne change rien.
- **Tests** : `openai:gpt-test` n'a pas de prix et sert dans une dizaine de fichiers. Il en reçoit un ; une nouvelle entrée sans prix sert aux tests de refus. `FakeModels` déclare un usage aussi en flux, et garde les outils reçus.
- **Évaluations** : une campagne passe par l'API, donc par les quotas. Son monde relève les plafonds et les limites de ses organisations, pour que seul son propre plafond (5 $) joue. Le rapport note la longueur réellement appliquée, 16 000, au lieu de `LLM_MAX_TOKENS`. Aucune campagne n'est lancée par cette spec.
- **Cache de Claude** : deepagents l'active seulement si le modèle est un `ChatAnthropic`. L'enveloppe n'en est pas un (« Validé », point 3).

## Stratégie de test

Fichiers dans `backend/tests/api/` sauf mention contraire.

| Critère | Test (fichier::nom) | Type |
|---|---|---|
| AC-1 | `test_spending_limits.py::test_only_owner_and_admin_read_and_change_limits` (rôle × route) | API |
| AC-2 | `test_spending_limits.py::test_invalid_limit_changes_nothing` ; `tests/db/test_migrations.py::test_existing_organizations_get_default_limits` | API, DB |
| AC-3 | `test_spending_limits.py::test_member_limit_applies_to_the_next_message` | API |
| AC-4 | `test_spending_runs.py::test_every_call_is_counted_for_the_asker` (par agent) | API |
| AC-5 | `test_spending_runs.py::test_unknown_cut_refused_and_crashed_calls` | API |
| AC-6 | `test_spending_runs.py::test_free_model_and_search_ignore_the_limit` ; `tests/services/test_model_gateway.py::test_unpriced_model_is_refused` | API, unit |
| AC-7 | `test_spending_refusals.py::test_reached_limit_refuses_before_anything` (agent × limite) | API |
| AC-8 | `tests/services/test_spending.py::test_concurrent_reservations_never_exceed` (3 cas) | DB |
| AC-9 | `test_spending_runs.py::test_rag_skips_optional_steps` ; `::test_assistant_stops_between_calls_and_goes_on` | API |
| AC-10 | `test_spending_analyses.py::test_approval_reserves_once_and_gives_back` | API |
| AC-11 | `test_spending_analyses.py::test_lowered_limit_does_not_stop_a_running_analysis` | API |
| AC-12 | `tests/services/test_spending.py::test_launch_reservation_alone_counts_once` | DB |
| AC-13 | `tests/services/test_spending.py::test_call_counts_in_its_paris_month` (hiver, été) | DB |
| AC-14 | `test_spending_limits.py::test_new_organizations_share_the_platform_cap` ; `::test_lowered_cap_applies` | API |
| AC-15 | `test_spending_refusals.py::test_unavailable_account_calls_no_model` | API |
| AC-16 | `test_spending_view.py::test_each_person_sees_only_what_they_may` ; `SpendingPanel.test.tsx` | API, UI |
| AC-17 | `tests/db/test_isolation.py::test_new_tables_leak[person_spending…]`, `[spending_reservations…]` ; `test_spending_view.py::test_two_organizations_two_accounts` | DB, API |
| AC-18 | `test_spending_rights.py::test_inaccessible_targets_answer_the_same` ; `::test_excluded_drive_document_changes_no_amount` | API |
| AC-19 | `test_spending_logs.py::test_every_fact_is_logged_without_content` | API |
| AC-20 | `test_spending_rights.py::test_obedient_model_changes_nothing` | API |

**Compléments de sécurité**

- **Passage unique** : `tests/test_single_model_path.py::test_no_agent_gets_a_bare_model` lit le code : `get_chat_model` et la fabrique ne servent que dans `main.py`, `studio.py` et le registre. `tests/llm/test_metered.py::test_every_call_reserves_first` joue `assistant` avec sous-agent **et** résumé automatique.
- **Enveloppe** : simple appel, flux, annulation, usage absent, compte absent, appel synchrone, réessai non facturé.
- **Majorant** : textes multi-octets, appels d'outils, paliers. Coût réel ≤ réserve, au format de chaque fournisseur.
- **Plateforme** : `forge_app` ne peut ni lire ni écrire la table ; la fonction ne rend qu'un booléen ; le refus est identique quelle que soit l'organisation qui a dépensé.
- **Concurrence** : vraies connexions, réservations croisées avec un accord d'analyse et un changement de limites, sans interblocage. Aucune connexion empruntée pendant un appel.
- **Interface** : refus, mentions et `PlanCard` dans leurs fichiers de test existants.

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| La ligne de la plateforme freine tout le monde | Transactions courtes ; attente bornée à 5 s ; durée mesurée en T028, à mesurer de nouveau en production |
| Refus alors qu'il reste de l'argent, surtout pour un Invité avec un modèle cher | Accepté (Q5). Le message explique, l'administrateur peut relever la limite |
| Longue conversation avec `assistant` : la réserve suit les octets, donc 3 à 4 fois les tokens réels (≈ 0,42 $ pour 200 Ko avec Gemini Flash, 1,13 $ avec Opus) | Commencer une nouvelle conversation. Une borne plus fine demanderait le compteur de chaque fournisseur |
| `assistant` n'a aucun modèle gratuit : le modèle local n'a pas d'outils | Le refus ne propose un modèle gratuit que s'il en existe un permis |
| Panne d'Anthropic ou d'OpenAI (5xx) : chaque essai compte sa réserve | Règle de la 012. Un seul essai par message dans ce cas |
| Une mise à jour de LangChain ou deepagents ajoute un chemin vers le modèle | L'enveloppe est le seul objet donné à l'agent ; le test du passage unique joue le vrai paquet |
| Comparaison avec les évaluations passées, faites avec 64 000 tokens | Longueur notée dans le rapport. Les rapports existants ne gardent pas la longueur des réponses : l'effet n'est pas mesuré |
| `routes/agents.py` grossit | Ouverture et fin dans `services/spending.py` et `api/events.py` |

## Découpage prévu

| Phase | Contenu | Tâches |
|---|---|---|
| 1. Socle | rôle, migration et tests de base ; taille et paliers de prix ; réserver et rendre ; plafonds, valeurs de départ et limite appliquée ; permissions, audit, schémas et miroir | 5 |
| 2. Passage unique | modèle enveloppé ; comptes d'exécution et prépayé ; registre et longueur maximale ; prix exigé et catalogue de test | 4 |
| 3. Agents | refus et ouverture ; `rag` et configurés ; `assistant`, ouverture ; `assistant`, arrêt et mentions ; préparation de l'Analyste ; accord et rendu ; journal d'usage | 7 |
| 4. Limites et vues | ma dépense et vue d'ensemble ; limites de l'organisation ; limite particulière, rôle et départ | 3 |
| 5. Interface | client et messages ; ma dépense ; limites et tableau ; refus et mentions dans le chat | 4 |
| 6. Clôture | droits et non-révélation ; journaux et injection ; évaluations ; documentation ; `check.ps1` complet, avant la revue | 5 |
| **Total** | | **28** |

**Si `tasks.md` dépasse 30** : retirer d'abord les limites particulières (Q4), soit la dernière tâche de la phase 4 et une partie de l'écran. Le gain est d'une à deux tâches.

## Écarts avec la spec et interprétations

1. **AC-10, deux montants** : « refusée avec les deux montants » contredit FR-17 et FR-20 si la limite atteinte est celle de l'organisation ou de la plateforme. Le montant disponible n'est donné que pour la limite de la personne.
2. **AC-5, usage déclaré** : une page fermée pendant la réponse compte le maximum, même si le fournisseur avait déjà donné un usage partiel.
3. **FR-18, réserves** : la vue des administrateurs les compte dans la dépense. Sinon, la somme ne serait pas égale au total.
4. **Administrateurs** : un Admin peut changer la limite d'un Propriétaire et la sienne. FR-4 ne fait pas d'exception.
5. **Personne et organisation à 0 $** : seuls les modèles de la plateforme restent, sauf pour `assistant` et l'Analyste, qui n'en ont pas.
6. **Préparation de l'Analyste** : elle peut s'arrêter entre ses appels faute de budget. FR-12 ne parle que de `rag` et d'`assistant`.

## Corrections trouvées en codant

Le code suit ces corrections, qui l'emportent sur le texte plus haut. Le détail est dans [tasks.md](tasks.md), « Précisions au plan » et Journal. Aucune ne change ce que la spec promet.

| N° | Correction |
|---|---|
| R1 | L'usage d'un flux est la somme de ses morceaux, et compte seulement si le flux est allé à son terme. |
| R2 | Le refus et le compte indisponible sont des `ModelError` non réessayables, reconnues avant le classement des pannes du fournisseur. |
| R3 | Nouvel essai seulement pour un 429, ou un 5xx de Google, même si toute erreur 4xx est gratuite. |
| R4 | L'enveloppe d'ouverture de `rag` paie l'appel marqué « réponse », pas le premier. |
| R5 | Drive est préparé avant la transaction qui réserve. |
| R6 | La conversation d'`assistant` se mesure par l'état du graphe, pas par un checkpoint seul. |
| R7 | « Coupée par le maximum » se dit même si la réponse est vide. |
| R8 | Une seule fonction de taille, pour `Meter` et pour l'enveloppe. |
| R9 à R11 | Prix et limites de test posés avant le registre ; valeurs de départ écrites dès la migration. |
| R12 | L'enveloppe reprend `callbacks`, `profile`, `model_name` et `_get_ls_params` du modèle contenu. |

Trois autres points viennent du Journal :

- **Ordre de `reserve`** : la ligne de la plateforme est verrouillée d'abord, mais le montant n'y est ajouté qu'après les contrôles de la personne et de l'organisation. Un refus n'écrit donc rien.
- **Page fermée** : `RunStream` mène chaque exécution dans sa propre tâche, annulée une seule fois. Avant, un appel payé pouvait continuer seul.
- **`needed_usd`** : ce que l'analyse peut encore coûter, donc le maximum du plan moins sa préparation.

## Validé par l'utilisateur (2026-12-23)

Les quatre recommandations ci-dessous sont acceptées.

1. **[ADR-0015](../../docs/adr/0015-compteur-de-depense-de-la-plateforme.md)** : total de la plateforme dans une table que l'API ne peut pas lire, tenue par une fonction et un nouveau rôle Postgres sans connexion. **Recommandation : accepter.**
2. **Appels refusés pour une clé ou une demande invalide (erreurs 4xx)** : la règle de la 012 ne compte rien pour un 429 seulement. Avec une clé expirée, chaque message coûterait donc toute sa réserve à la personne, pour rien. Google documente que ses erreurs 4xx ne sont pas facturées ; pour Anthropic et OpenAI, c'est la même hypothèse que pour le 429. **Recommandation : ne rien compter pour une erreur 4xx, chez tous les fournisseurs.**
3. **Cache de Claude dans `assistant`** : l'enveloppe le désactive. Une longue conversation avec Claude coûtera plus cher, car l'historique est relu au prix plein. Gemini n'est pas concerné. Le garder demande une tâche de plus et deux prix de plus par modèle Claude. **Recommandation : s'en passer, et y revenir si Claude est beaucoup utilisé.**
4. **Limite particulière et changement de rôle** : la garder ou la retirer ? AC-3 et FR-4 peuvent se lire dans les deux sens. **Recommandation : la retirer.** Une personne qui devient Invitée ne garde pas une limite haute par oubli.

## ADR créés

[ADR-0015](../../docs/adr/0015-compteur-de-depense-de-la-plateforme.md), accepté.
