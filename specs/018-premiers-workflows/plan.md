# Plan technique de la spec 018 — Premiers workflows

**État** : validé par l'utilisateur le 2026-12-24, avec les quatre points de la dernière section. [Spec 018](spec.md) · [ADR-0016](../../docs/adr/0016-pause-longue-et-budget-mis-de-cote.md) (accepté) · amendements acceptés des [ADR-0012](../../docs/adr/0012-acces-agents-configures-et-lecteur-invite.md) et [ADR-0013](../../docs/adr/0013-workflows-assembles-par-blocs.md)

## Résumé de l'approche

Un workflow est une donnée : une liste d'étapes. Un seul petit graphe fixe les exécute dans l'ordre, avec les blocs de l'Analyste.

Devant « Faire valider », l'exécution **s'arrête vraiment**. Une ligne en base garde le numéro de l'étape, des identifiants et, s'il y en a un, le texte à approuver. L'accord ouvre une nouvelle exécution du graphe, à l'étape suivante.

Pendant l'attente, ce qui est dépensé et ce qui est mis de côté sont deux réservations distinctes. Le worker termine les attentes trop vieilles, sans que personne ne revienne.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Q1 à Q11 tranchées. Écarts et points validés en fin de plan. |
| II. TDD | ✅ | Chaque tâche commence par son test. Gardes de sécurité vues rouges. |
| III. Pas de vrai LLM en test | ✅ | `FakeModels`, `FakeEmbedder`, faux Drive, horloge injectée. |
| IV. Agents déterministes | ✅ | Étapes imposées par le code. Prompts versionnés, avec leurs tests. |
| V. Un seul chemin vers le modèle | ✅ | Registre, `MeteredModel` et `Meter` existants. |
| VI. Contrat API | ✅ | Schémas Pydantic et `api.ts` dans la même tâche. |
| VII. Simplicité | ✅ | Aucune dépendance, aucun service. Une tâche périodique dans le worker, exigée par FR-19. |
| VIII. Observabilité | ✅ | Une entrée `workflow.run` par exécution, sans contenu. |
| IX. Sécurité | ✅ | `extra="forbid"`, tailles bornées, listes fermées. |
| X. Isolation des organisations | ✅ | RLS forcé « organisation **et** personne » sur les trois tables. |
| XI. Aucune élévation de privilèges | ✅ | Droits de la personne qui lance, relus avant chaque lecture et chaque appel. |
| XII. Documents = données | ✅ | Chaque texte est échappé dans sa zone, à chaque étape. |

## Choix

**P1. Un graphe LangGraph fixe, lancé une fois par segment.** Un segment va du lancement, ou d'un accord, jusqu'à la validation suivante ou la fin. Même esprit que l'[ADR-0014](../../docs/adr/0014-analyste-graphe-fixe-et-accord-en-base.md).

| Option écartée | Pourquoi non |
|---|---|
| `interrupt()` avec checkpointer | Conserve l'état, donc des notes et des passages (contraire à FR-34). L'usage unique, l'expiration et le budget resteraient à écrire en base. |
| `create_deep_agent` | Le modèle déciderait des étapes et du nombre d'appels. |
| Un graphe compilé par workflow | Autant de graphes que d'utilisateurs, pour une simple suite. |
| Fonctions Python sans graphe | Perd le registre, le modèle compté et la diffusion des étapes. |

**P2. Rien à sauver pour Lire.** FR-5 interdit une validation après Lire. Les notes ne survivent donc jamais à une pause et restent en mémoire.

**P3. La réserve est coupée en deux à chaque pause.** Voir « Budget ». Écartés :

| Option | Pourquoi non |
|---|---|
| Garder une seule réserve et calculer la part dépensée à l'affichage | Mélange deux sens dans une ligne ; la vue des administrateurs serait fausse |
| Rendre le reste à la pause, réserver de nouveau à l'accord | La reprise pourrait être refusée faute de budget (contraire à FR-11 et FR-19) |

**P4. Le worker termine les attentes expirées**, par une fonction de la base aux droits minimaux. Écartés : une tâche dans l'API (elle n'a aucun rôle qui voit plusieurs organisations) ; un service planifié (un programme de plus) ; attendre le retour de la personne (contraire à FR-19).

**P5. Le coût maximal annoncé est un plafond appliqué, pas une prévision.** Voir « Coût maximal ».

**P6. Un texte rédigé garde ses sources par identifiant**, et les numéros `[1]`, `[2]` sont recalculés à chaque affichage. Reprendre un texte, le remontrer ou le vérifier suit donc le même chemin.

**P7. Une permission nouvelle, `workflows:use`**, pour Propriétaire, Admin et Membre. Écarté : réutiliser `configured_agents:create`, dont le sens changerait avec la 020.

## Moteur

### Le graphe (`agents/workflow/graph.py`)

```mermaid
graph TD
  START --> step
  step -->|étape suivante| step
  step -->|validation, fin, arrêt| END
```

- **Type** : `StateGraph` avec `context_schema`. Un seul nœud `step`, qui appelle le bloc de l'étape courante, et une arête conditionnelle.
- **État**, en mémoire : numéro de l'étape, dernier résultat (liste, notes ou texte), dernier texte terminé, limites atteintes. Jamais de checkpointer.
- **Contexte** : étapes du lancement, réponses, accès aux documents, `Meter`. Ni modèle, ni document ne peut les changer.
- **Outils, sous-agents, `interrupt_on`, sortie structurée** : aucun.
- **Registre** : entrée `workflow`, avec `requires_known_price=True` et un nouveau champ `listed=False`, pour ne pas apparaître dans `/agents`. `invoke` et `stream` répondent comme pour un agent inconnu ; `GET /agents/workflow/models`, existant, sert à choisir le modèle.

### Statuts d'une exécution

| Statut | Quand | Suite possible |
|---|---|---|
| `running` | une étape travaille ; bail de 6 minutes, comme l'Analyste | tous les suivants |
| `waiting` | validation en attente, avec `deadline` à 24 h | `running`, `refused`, `stopped`, `expired`, `failed` |
| `completed`, `empty` | résultat rendu ; aucun document trouvé (FR-25) | fin |
| `refused`, `stopped`, `expired` | réponse de la personne, arrêt ou départ, délai passé | fin |
| `failed` | panne, accès perdu, modèle non permis | fin |
| `interrupted` | serveur arrêté pendant une étape | fin |

`ended_reason` précise la fin : `model_unavailable`, `agent_error`, `access_lost`, `model_not_allowed`, `member_left`. À toute fin, réponses et textes sont effacés dans la même transaction. Une exécution coupée par un arrêt du serveur n'a pas de fin tant que la personne ne relance, n'approuve ou ne supprime rien : exception de FR-35, à corriger au début de la 020.

### Ce qui est gardé pendant une validation

| Après | Gardé en base | Jamais gardé |
|---|---|---|
| Chercher | identifiants des documents, de leurs bases et des passages utiles, tailles | noms, passages |
| Rédiger | le texte vérifié, les identifiants des sources et ceux des passages d'appui, la façon dont chaque document a été lu | notes, passages |

Les noms affichés sont relus à chaque affichage, avec les droits du moment.

### Une exécution au travail à la fois (FR-14)

`services/person_runs.py` reprend le verrou par personne de l'Analyste et regarde les **deux** tables, analyses et exécutions. Une exécution dont le bail est fini est fermée à ce moment, comme aujourd'hui. Trois attentes au plus sont comptées sous le même verrou.

## Les blocs

### Ce qui change dans les blocs de la 012

| Fichier | Aujourd'hui | Changement |
|---|---|---|
| `blocks/limits.py` | `Meter` appelle `analyses.keep_running` | reçoit une `ApprovedRun` : heure de départ et fonction `keep_running()` fournie par l'appelant |
| `blocks/limits.py` | garde une rédaction en réserve | nombre de rédactions à garder et temps de rédaction en paramètres ; valeurs par défaut actuelles |
| `blocks/read.py` | importe `PlannedReading` de `services/analyses.py` | la classe passe dans `services/document_access.py` |
| `blocks/read.py`, `write.py` | prompts de l'Analyste appelés directement | la fonction qui écrit les messages devient un paramètre |
| `analyst/graph.py` | contient `shares` (partage des 600 pages) | déplacé dans `blocks/read.py` |
| `services/document_access.py` | bases fixées à la construction | peut relire la liste des bases avant chaque lecture ; l'Analyste donne une liste fixe |

Preuve que l'Analyste ne change pas : ses prompts et leurs versions restent identiques, et ses tests passent sans modification, sauf les imports. Seul effet visible : un accord est refusé si un workflow travaille (FR-14).

Écarté : copier les blocs pour les workflows. Deux copies des mêmes contrôles de droits finiraient par diverger.

### Demander

Aucun calcul. Les réponses arrivent avec le lancement. Ensemble, consignes et réponses échappées tiennent dans **40 Ko** pour chaque appel ; au-delà, le lancement est refusé (422 `answers_too_long`), sinon l'appel ne tiendrait plus dans la taille réservée. Cinq longues réponses de 4 000 caractères en français font environ 21 Ko.

### Chercher

- **Par sujet** : texte du créateur, puis réponses courtes choisies, séparés par un espace. Une seule recherche hybride, avec 60 passages au plus, regroupés par document dans l'ordre de pertinence. Sans modèle, donc gratuit.
- **Documents récents** : `documents.created_at >= maintenant - N jours`, du plus récent au plus ancien.
- `list_documents` et `files_to_list` gagnent ces deux réglages (date, ordre). Les fichiers Drive sont vérifiés en direct **avant** de compter : un document exclu ne prend la place d'aucun autre (FR-29).
- Drive : la date est celle de l'ajout à Forge, pas celle du fichier. Un dossier que l'on vient de connecter, ou de reconnecter, est donc entièrement « récent » (vérifié dans `drive_mirror.py`).
- Le service de recherche indisponible est une étape en échec : second essai, puis arrêt.

### Lire

`read_document` de la 012, document par document : 600 pages partagées, deux essais par document, droits relus avant chaque appel. Les documents plus longs que leur part sont lus depuis le début, ou au plus près du sujet dans le mode « par sujet ».

### Rédiger

| Ce qui précède | Matière donnée au modèle | Sources permises |
|---|---|---|
| Lire | les notes | passages notés |
| Chercher, ou sa validation | 40 Ko de passages au plus, partagés entre les documents ; en mode « récents », le début de chaque document | ces passages |
| Rédiger, ou sa validation | le texte précédent seulement, 50 Ko au plus | celles de ce texte |

**Reprendre un texte déjà rédigé (FR-20, FR-28)**, dans cet ordre :

1. Relire par identifiant les passages cités **et** les passages d'appui, avec les droits du moment. Les passages d'appui représentent chaque document dont le contenu a été donné au premier Rédiger, même non cité.
2. S'il en manque un seul, arrêt : `access_lost`, message général, texte effacé.
3. Appeler le modèle avec le texte, dans sa zone délimitée. Ses sources y figurent par identifiant court.
4. `verify_citations` : seules les sources du texte précédent encore lisibles passent. Aucune : message habituel.

- Une source sort donc plus facilement que chez l'Analyste, qui retire un document et continue. FR-28 l'exige : on ne sait pas séparer ce qu'un texte doit à chaque document.
- **Affichage d'une validation** : mêmes contrôles à chaque ouverture. En cas de doute (Google ne répond pas), le texte n'est pas montré, avec un message général et « Réessayer ». L'exécution ne s'arrête qu'à l'accord. Sinon, une coupure de Google détruirait un travail payé.

### Prompts

`workflow-read-v1` et `workflow-write-v1`, dans `agents/workflow/prompts.py`. Zones séparées et échappées : `<instructions>` (consigne), `<step_name>`, `<answers>`, puis `<documents>`, `<notes>`, `<passages>` ou `<previous_text>`. Nos règles sont dans le message système, avec un rappel en dernier. Aucun texte d'utilisateur n'entre dans le message système (ADR-0012).

### Pannes (FR-24)

- Second essai pour chaque étape, avec la pause existante de 15 secondes si le fournisseur est saturé.
- Une erreur qui ne peut pas réussir (clé refusée, modèle inconnu) n'est pas retentée, comme dans la 012.
- Arrêt après un Rédiger terminé : ce texte est vérifié, montré, marqué « incomplet », et l'étape en échec est nommée.

## Coût maximal

### Calcul

> min( 5 $ ; documents × lecture estimée + 2 lectures au prix maximal + 2 × Rédiger × prix maximal d'un appel )

- **Prix maximal d'un appel** : 95 Ko envoyés et 16 000 tokens de sortie, formule de la 013. Il couvre toute consigne et toute réponse permises.
- **2 × Rédiger** : le second essai est toujours payé d'avance.
- **Lecture estimée** : même calcul que l'Analyste, pour un document supposé de **20 pages** (point 1, validé).
- **Garantie** : ce montant est la réserve, et `Meter` refuse tout appel qui la dépasserait. Le coût réel reste donc toujours inférieur ou égal, essais compris. Si les documents sont plus longs que prévu, Lire s'arrête plus tôt, garde de quoi rédiger, et le résultat est « incomplet » (FR-23).

### Montants

Calculés avec le catalogue réel et les fonctions de `core/llm/costs.py`. Ce sont des calculs, pas des mesures.

| Modèle | A. Contrats (12 documents) | B. Nouveautés (20 documents) | C. Réponse client |
|---|---|---|---|
| Gemini 3.5 Flash-Lite | 0,53 $ | 0,69 $ | 0,28 $ |
| **Gemini 3.8 Flash** | **2,07 $** | **2,74 $** | **1,06 $** |
| Gemini 4 Neon | 4,14 $ | 5 $ (plafond) | 2,12 $ |
| Gemini 4 Carbon, Claude Opus 5.6 | 5 $ (plafond) | 5 $ (plafond) | 2,83 $ |

Coût réel estimé, le reste étant rendu :

| Modèle | A, 10 / 20 pages par document | B, 10 / 20 pages | C |
|---|---|---|---|
| Gemini 3.8 Flash | 0,76 / 1,08 $ | 1,22 / 1,75 $ | 0,11 $ |
| Gemini 4 Carbon | 2,02 / 2,89 $ | 3,24 / 3,34 $ (14 documents sur 20) | 0,30 $ |

**Ce que cela veut dire :**

- Une borne « tous les documents à leur maximum, tout échoue une fois » donnerait 13,28 $ avec Gemini 3.8 Flash : le plafond de 5 $ serait affiché presque toujours, et n'informerait plus. C'est pourquoi la formule suppose une taille.
- Avec **Gemini Flash**, le montant reste sous 3 $ pour les trois exemples. Avec **Carbon ou Opus**, un workflow qui contient Lire affiche presque toujours 5 $.
- Avec la limite de 10 $ par mois : trois lancements B peuvent être réservés en même temps avec Flash, deux avec Carbon.
- Le prix de Gemini 3.8 Flash au catalogue est celui de 2027. Jusqu'au 1er janvier, le coût facturé est de moitié (013, « Existant »).

### Prévenir au lieu de surprendre

Quand Chercher a trouvé les documents, leur taille réelle est connue. L'écran de validation affiche les pages et dit, si c'est le cas : « Le budget ne suffira peut-être pas pour tout lire. Retirez des documents pour lire les autres en entier. » Sans validation, le résultat « incomplet » le dit.

## Budget pendant l'attente (FR-19)

### Couper la réserve : `spending.split`

Une transaction, sans aucun appel au modèle :

1. régler la réservation en cours à son coût réel ;
2. en ouvrir une seconde pour le reste, **dans le même mois**, avec `expires_at` une heure après l'heure limite ;
3. noter son identifiant sur l'exécution.

Exemple d'AC-12 : 4 $ réservés deviennent 1 $ réglé et 3 $ mis de côté. Le total ne change pas, donc aucune limite n'est à contrôler et un autre lancement ne peut pas prendre ces 3 $. L'écran « Dépenses » est juste sans modification de son calcul. À l'accord, la réserve est coupée une seconde fois, avec la durée ordinaire de 36 minutes.

### Qui termine quoi

| Fin | Qui | Moyen |
|---|---|---|
| Résultat, arrêt, panne, page fermée | l'API, pour la personne | `PrepaidAccount.close`, existant |
| Refus, arrêt pendant l'attente, suppression du workflow | l'API, pour la personne | `spending.settle`, existant |
| Départ, retrait, passage à Invité | l'API, dans la transaction de l'administrateur ou de la personne | fonction `app_end_member_workflow_runs(personne, maintenant)` |
| Délai passé | **le worker**, toutes les 5 minutes | fonction `app_expire_workflow_run(maintenant, à sauter)` |

- La tâche du worker est **à côté** de sa boucle, pas dedans : un travail d'indexation peut durer une heure, et la promesse serait manquée. Le travail lourd du worker est déjà dans d'autres fils ou processus.
- Elle termine une exécution par transaction, puis écrit l'entrée d'audit, sans acteur, dans cette même transaction.
- **Ajout du 2026-12-24** (T018) : une exécution impossible à terminer est sautée pour le reste du passage, et les suivantes sont terminées. Un passage s'arrête après 20 échecs, ou dès qu'une panne concerne tout le monde (compte de la plateforme occupé, base injoignable). Le suivant repart de la première.
- **Pourquoi une fonction pour un départ** : l'administrateur ne voit pas les lignes d'Eve, et c'est voulu. La fonction ne touche qu'à l'organisation active et ne rend que des identifiants et un coût.
- Une exécution au travail lors d'un départ passe à `stopped` ; son flux s'arrête avant l'appel suivant et rend lui-même le reste.

**Si le worker est arrêté** : l'accord reste refusé après 24 heures, car l'heure limite est contrôlée à l'accord. Si la personne revient, l'API termine ses attentes expirées. Sinon, le texte et la réserve restent jusqu'au redémarrage du worker, qui commence par là. La promesse d'une heure dépend donc du worker. Il refuse aujourd'hui de démarrer sans les modèles locaux.

### Verrous

Un seul ordre, pour toutes les transactions :

> verrou de la personne → adhésion → workflow → exécutions, par identifiant → mois de la plateforme, du plus ancien au plus récent → réservation → compte de la personne

C'est l'ordre de `reserve` et `settle`. Plusieurs mois ne sont pris ensemble que lors d'un départ ou d'une suppression, d'où l'ordre fixé. `app_expire_workflow_run` ne prend qu'une exécution, avec `SKIP LOCKED` : un accord et une expiration simultanés ne peuvent pas réussir tous les deux.

**Ajout du 2026-12-24** (T026) : le worker ne prend pas le verrou de la personne. Il peut donc terminer une exécution entre la lecture et l'écriture d'un accord, d'un refus ou d'un arrêt. Chaque écriture vérifie que l'exécution attend encore. Sinon rien n'est changé et la réponse est 409 : `approval_expired` pour un accord, `approval_closed` pour un refus ou un arrêt.

### Vérifié par une expérience

Scripts temporaires, sur `forge_test`, objets supprimés ensuite :

| Point | Résultat |
|---|---|
| Couper 4 $ en 1 $ réglé et 3 $ en réserve, puis expirer | Totaux de la personne et de la plateforme justes à chaque moment ; 3 $ rendus une seule fois |
| Fonction appelée par `forge_worker`, sous RLS forcé, qui appelle `app_count_platform_spending`, avec un propriétaire différent (`forge_dispatcher`, à la place du futur `forge_expiry`) | Marche. `forge_app` ne peut pas l'exécuter ; `forge_worker` ne lit pas la table |
| 12 tours : 3 accords, 1 expiration et 3 réservations lancés ensemble | Aucun interblocage, totaux égaux |
| Graphe à un nœud, arrêté à deux validations et repris depuis du JSON | Marche avec langgraph 1.2.24 |

## Droits et confidentialité

- **Bases d'un appel** = bases du lancement ∩ bases encore branchées ∩ bases lisibles maintenant. Relu avant chaque document et chaque appel.
- **Confidentialité** : niveau le plus haut des bases lisibles, relu par `Meter.check` avant chaque appel, y compris pour un Rédiger qui ne reçoit qu'un texte. Refus : `model_not_allowed`, aucun autre modèle.
- **Nombre « N des M bases »** : bases branchées seulement. Un document exclu n'est jamais compté ni signalé. Le coût annoncé ne dépend d'aucun document, donc il ne révèle rien.
- **`decide()`** reste appelé depuis `routes/agents.py` seulement (test existant) : la route de lancement passe par une fonction de ce fichier, comme l'accord d'une analyse.
- **Workflow ou exécution d'autrui** : même 404 que pour un identifiant inconnu, administrateurs compris.
- **Suppression** : les exécutions en attente sont réglées, puis le workflow est supprimé avec ses exécutions (`CASCADE`). Une exécution au travail ne se retrouve plus et s'arrête avant l'appel suivant.

## Contrat API

Toutes les routes exigent `workflows:use`.

| Méthode | Chemin | Requête | Réponse | Erreurs propres |
|---|---|---|---|---|
| GET | `/workflows` | | `WorkflowSummary[]`, avec l'attente en cours | |
| POST | `/workflows` | `WorkflowInput` | 201 `WorkflowDetail` | 422 `invalid_workflow`, 404 base, 409 `too_many_workflows` |
| GET | `/workflows/{id}` | | `WorkflowDetail` | 404 |
| PUT | `/workflows/{id}` | `WorkflowInput` | `WorkflowDetail` | comme POST, 404 |
| DELETE | `/workflows/{id}` | | 204 | 404 |
| GET | `/workflows/{id}/launch?model_id=` | | `LaunchPreview` | 404, 409 `no_readable_knowledge_base`, erreurs de modèle existantes |
| POST | `/workflows/{id}/runs` | `LaunchRequest` | flux SSE | 409 `launch_changed`, `run_in_progress`, `too_many_waiting_runs`, `spending_limit_reached` ; 422 `invalid_answers`, `answers_too_long` |
| GET | `/workflow-runs/{id}` | | `WorkflowRun` | 404 |
| POST | `/workflow-runs/{id}/approve` | `{step_index, document_ids?}` | flux SSE | 404, 409 `approval_closed`, `approval_expired`, `run_in_progress`, `access_lost`, `model_not_allowed` ; 422 `documents_not_in_list` |
| POST | `/workflow-runs/{id}/refuse`, `/stop` | | 204 | 404, 409 `approval_closed` |
| GET | `/workflow-runs/{id}/sources/{n}` | | `CitationView`, existant | 404 |

- **`WorkflowInput`** : nom, description, modèle, bases, et `steps`, union discriminée par `block` (`ask`, `search`, `read`, `write`, `approve`), `extra="forbid"`.
- **`invalid_workflow`** : `ErrorBody` gagne `workflow` (`rule`, `step_index`), présent pour ce code seulement. L'interface contrôle les mêmes règles avant l'envoi ; le serveur fait foi.
- **`LaunchPreview`** : étapes, bases lisibles, N et M, documents au plus, modèle et fournisseur, coût maximal, `reads_without_approval`, notice Drive, `fingerprint`.
- **`fingerprint`** : empreinte des étapes, des bases lisibles et de leur niveau, du modèle et du coût. Elle est recalculée à l'accord ; différente : 409 `launch_changed` (FR-12).
- **`WorkflowRun`** en attente : étape, heure limite, liste ou texte avec ses sources, montant dépensé et mis de côté, `may_stop_early`.

**Ordre au lancement** : permission → workflow → bases → modèle → empreinte → réponses → verrou et exécutions en cours → création → **réserve en dernier**. Un refus annule tout.

**Événements SSE** : `metadata` (exécution, étapes, modèle), `step` (numéro, bloc, documents lus et total), `notice` (Drive, existant), `approval` (`WorkflowRun`), `final` (texte, sources, lecture de chaque document, limites, `incomplete`, `truncated`, coût, `failed_step`), `error` (code fermé, `step_index`), `done`.

### Messages principaux

| Code | Message |
|---|---|
| `launch_changed` | « Le workflow, ses bases ou son coût ont changé. Vérifiez avant de lancer. » |
| `run_in_progress` | « Une exécution ou une analyse est déjà en cours. Attendez sa fin, ou arrêtez-la. » |
| `too_many_waiting_runs` | « Trois exécutions attendent déjà votre accord. Répondez à l'une d'elles d'abord. » |
| `approval_expired` | « Le délai de 24 heures est passé. Relancez le workflow. » |
| `access_lost` | « L'exécution s'est arrêtée : une partie des informations n'est plus disponible. » |
| `answers_too_long` | « Vos réponses sont trop longues. Raccourcissez la plus longue. » |

## Données et persistance

Migration `0013_workflows.py` (`down_revision = "0012"`), en SQL explicite.

**Ajout du 2026-12-24** (T018) : migration `0014_expiry_skips_failures.py` (`down_revision = "0013"`). Elle remplace `app_expire_workflow_run(timestamptz)` par `app_expire_workflow_run(timestamptz, integer)`, avec le même corps plus `OFFSET`. Sans elle, une seule exécution abîmée, toujours la plus ancienne, bloquerait toutes les autres. Aucune donnée ne change, à l'aller comme au retour ; le retour remet la fonction de `0013`. Une migration à part, car `0013` était déjà appliquée sur le poste de l'utilisateur.

| Table | Contenu |
|---|---|
| `workflows` | `id`, `organization_id`, `owner_user_id`, `name`, `description`, `default_model_id`, `steps` (`jsonb`, tableau de 2 à 6), dates. Clé vers `users`, **pas** vers `memberships` : le workflow survit à un départ (FR-8) |
| `workflow_knowledge_bases` | `organization_id`, `owner_user_id`, `workflow_id`, `knowledge_base_id`, `created_at`. `CASCADE` depuis le workflow et depuis la base |
| `workflow_runs` | `id`, `organization_id`, `user_id`, `workflow_id` (`CASCADE`), `model_id`, `steps`, `answers`, `knowledge_base_ids`, `status`, `ended_reason`, `step_index`, `pending` (`jsonb`), `citations` (références), `max_cost_micros`, `spent_micros`, `reservation_id`, `worked_seconds`, `lease_expires_at`, `deadline`, dates ; et six colonnes sans contenu pour le journal et les limites : `blocks`, `approvals`, `model_calls`, `input_tokens`, `output_tokens`, `limits` |

- Contraintes : statuts et raisons fermés ; `waiting` si et seulement si `deadline` et `pending` sont remplis ; `running` si et seulement si un bail existe ; réponses et `pending` vides à la fin.
- Index partiel unique : une seule exécution `running` par personne et organisation. Seconde barrière, derrière le verrou.
- `worked_seconds` : temps de travail déjà utilisé. Les attentes n'y entrent pas (AC-15).
- **Après la fin**, il ne reste ni réponse, ni texte. Les références restent, pour ouvrir une source tant que la page est ouverte.
- **Retour arrière** : tables et fonctions supprimées, entrées d'audit gardées. Les workflows sont perdus.

### Rôle et fonctions

Nouveau rôle `forge_expiry` : `NOLOGIN`, `NOBYPASSRLS`, créé dans `20-knowledge-bases.sql`, comme `forge_spending`. Écarté : donner ces droits à `forge_spending`, que l'ADR-0015 limite à une seule table.

| Objet | `forge_app` | `forge_expiry` | `forge_worker` | `forge_spending`, `forge_dispatcher`, `forge_self_reader` |
|---|---|---|---|---|
| `workflows` | `SELECT`, `INSERT`, `DELETE`, `UPDATE` (nom, description, modèle, étapes, date) | aucun | aucun | aucun |
| `workflow_knowledge_bases` | `SELECT`, `INSERT`, `DELETE` | aucun | aucun | aucun |
| `workflow_runs` | `SELECT`, `INSERT`, `UPDATE` (statut, raison, étape, `pending`, réponses, références, coûts, réserve, temps, compteurs, limites, bail, délai, fin) | `SELECT` (identifiants, statut, modèle, délai, réserve, coût, blocs, compteurs, limites), `UPDATE` (statut, raison, `pending`, réponses, délai, bail, fin) | aucun | aucun |
| `spending_reservations` | inchangé | `SELECT`, `UPDATE (spent_micros, settled_at)` | aucun | aucun |
| `person_spending` | inchangé | `SELECT`, `UPDATE (used_micros)` | aucun | aucun |
| `app_count_platform_spending` | inchangé | `EXECUTE` | aucun | propriétaire : `forge_spending` |
| `app_expire_workflow_run(timestamptz, integer)`, depuis `0014` | **aucun** | propriétaire | `EXECUTE` | aucun |
| `app_end_member_workflow_runs(uuid, timestamptz)` | `EXECUTE` | propriétaire | aucun | aucun |
| `audit_events` | inchangé | aucun | `INSERT`, existant | aucun |

- `forge_expiry` ne peut **pas lire** `pending`, `answers` ni `steps` : il efface les réponses et le texte en attente sans les voir.
- **Ajout du 2026-12-24, au découpage** (R1 de [tasks.md](tasks.md)) : les six colonnes sans contenu. Sans elles, une exécution expirée ou finie par un départ ne pourrait pas être journalisée comme FR-35 le demande, et une limite atteinte serait oubliée après une validation (FR-23).
- Étapes, modèle, bases et maximum d'une exécution ne sont pas modifiables, même par `forge_app`.
- `EXECUTE` sur `app_count_platform_spending` se donne sous `SET ROLE forge_spending`, son propriétaire (vérifié). Le retour arrière le retire de même.
- Les deux fonctions partagent le même texte SQL pour rendre le budget, écrit une fois dans la migration. `search_path` figé, `EXECUTE` retiré à `PUBLIC`.

### RLS (`ENABLE` et `FORCE`)

| Table | `forge_app`, lecture et écriture | `forge_expiry` |
|---|---|---|
| les trois tables | organisation active **et** personne courante | `workflow_runs` seulement : toutes les lignes, colonnes ci-dessus |
| `spending_reservations`, `person_spending` | inchangé | toutes les lignes, colonnes ci-dessus |

La 020 devra élargir la lecture de `workflows` ; rien n'est préparé ici.

### Listes fermées et inventaires

| Liste | Changement |
|---|---|
| `OrganizationPermission`, matrice, `test_authz`, `test_permission_matrix`, libellés | + `workflows:use` |
| `AuditAction` (code et `api.ts`) | + `workflow.created`, `workflow.updated`, `workflow.deleted`, `workflow.run` |
| `AuditTargetType`, `ck_audit_events_target_type` | + `workflow`, dans la migration |
| `FORGE_ROLES`, `APP_PRIVILEGES`, `COLUMN_PRIVILEGES`, `SECURITY_DEFINER_WHITELIST` | rôle, tables et 2 fonctions ; + `EXPIRY_PRIVILEGES` |
| `ORG_TABLES` et échantillons, `WRITES`, `NEW_TABLE_ACCESS`, `EXPECTED_TABLES` | + 3 tables ; + `TABLES_ADDED_BY_0013` |
| `UNSAFE_ROUTES_REVIEWED`, `route_requests.py`, `test_no_route_writes_the_catalog` | + 7 routes en écriture ; 12 à exercer |
| `TABLES_ADDED_BY_018`, `ROUTES_ADDED_BY_018` (`evaluations/test_surface.py`) | à créer |
| `test_registry.py`, `test_blocks_alone.py`, `test_single_model_path.py` | entrée `workflow`, `listed` ; blocs sans dépendance au service des analyses |
| `SECURITY` (`run_parts.py`) | + `test_workflow_rights.py`, `test_workflow_injection.py`, `test_workflow_logs.py`, `test_workflow_expiry.py`, `test_workflow_prompts.py` |

Aucun réglage nouveau : les limites `ANALYST_*` s'appliquent aussi aux workflows (H5). Leur commentaire dans `.env.example` le dit.

## Frontend

Dans l'onglet « Agents », au style de la 009 (`PageHeader`, `SidePane`, `styles.ts`). Nouveau dossier `features/workflows/`.

| Écran | Contenu |
|---|---|
| **Mes agents** | « Créer » ouvre un choix : « Agent simple » ou « Workflow ». Étiquette « Workflow » ; « Attend votre accord, jusqu'à demain 9 h 12 » |
| **Éditeur** | nom, description, bases, modèle, puis une carte par étape, l'une sous l'autre : numéro, bloc, nom, réglages, phrase « Reçoit… Rend… ». Boutons « Monter », « Descendre », « Supprimer », puis « Ajouter une étape ». Avertissement « n'écrivez rien de secret ici » |
| **Lancement** | questions, puis récapitulatif de FR-9 et bouton « Lancer (2,74 $ au plus) ». « Essayer » enregistre, puis ouvre ce même écran |
| **Suivi** | liste des étapes, étape en cours, « 4 documents lus sur 12 », « Arrêter », avertissement avant de fermer la page |
| **Validation** | liste avec cases à cocher et pages, ou texte avec sources ; montant mis de côté, heure limite, « Approuver », « Refuser » |
| **Résultat** | texte et sources (`RichText`, `Citations`), documents lus, coût réel, « Copier avec les numéros », « Copier sans les numéros », avertissement de H9 |

- **Clavier et téléphone** : boutons ordinaires, aucun glisser-déposer. Après un déplacement, le focus reste sur l'étape déplacée. Une seule colonne sous 640 px.
- **Lecteur d'écran** : déplacement et étape en cours en `role="status"` ; erreurs en `role="alert"`, liées à leur étape ; la validation reçoit le focus et est annoncée.
- **Erreurs** : la saisie n'est jamais effacée par un refus, à l'enregistrement comme au lancement.
- **Copie sans numéros** : retire les marqueurs des sources connues, rien d'autre.
- **États** : chargement, erreur, aucun workflow, base non accessible, attente expirée.

## Journal

| Action | Détails |
|---|---|
| `workflow.created`, `.updated`, `.deleted` | noms des champs changés, nombre d'étapes et de bases ; à la suppression, `run_id` de l'exécution encore au travail, s'il y en a une : sa fin est écrite après |
| `workflow.run`, une par fin d'exécution | personne, `run_id`, modèle, blocs dans l'ordre, issue, raison, étape en échec, limites, validations, appels, tokens, coût |
| `workflow.run` refusé | raison ; montants comme dans la 013 |
| `permission.denied` | existant |

Nom de workflow ou d'étape, consigne, question, réponse, texte, document : jamais. Les étapes sont désignées par leur numéro.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `infra/postgres/initdb/20-knowledge-bases.sql` | modifier | rôle `forge_expiry` |
| `backend/migrations/versions/0013_workflows.py`, `app/db/tables.py` | créer, modifier | données, RLS, droits, fonctions |
| `backend/migrations/versions/0014_expiry_skips_failures.py` | créer | une exécution abîmée ne bloque pas les autres |
| `backend/app/schemas/workflows.py` | créer | contrat, règles de FR-5 |
| `backend/app/services/{workflows,workflow_runs,person_runs}.py` | créer | gestion ; exécutions ; verrou et exécution unique |
| `backend/app/services/{spending,analyses,memberships,document_access,search}.py` | modifier | couper une réserve ; verrou commun ; départs ; bases relues, dates, passages par identifiant |
| `backend/app/agents/workflow/{graph,context,prompts,search,cost}.py` | créer | moteur, prompts, Chercher, coût maximal |
| `backend/app/agents/blocks/{limits,read,write}.py`, `agents/analyst/{context,graph}.py`, `agents/registry.py` | modifier | séparation des analyses, `listed` |
| `backend/app/api/routes/{workflows,workflow_runs}.py`, `api/workflow_streams.py` | créer | routes et flux |
| `backend/app/api/routes/agents.py`, `api/analysis_runs.py`, `core/{authz,errors}.py`, `schemas/{errors,audit}.py`, `app/main.py` | modifier | décision, permission, contrat |
| `backend/app/ingestion/{worker,workflow_expiry}.py` | modifier, créer | tâche périodique |
| `frontend/src/features/workflows/*` | créer | écrans |
| `frontend/src/features/agents/AgentsPanel.tsx`, `features/chat/PlanCard.tsx`, `features/audit/auditFormat.ts`, `lib/{api,errors}.ts` | modifier | création, liste, libellés, messages |
| `.env.example`, `docs/architecture.md`, `docs/backend/*`, `docs/frontend/*`, `docs/commandes.md` | modifier | commentaire ; documentation |

**Hors périmètre** : LangGraph Studio n'expose pas ce graphe, qui n'a de sens qu'avec un accès et un budget. Évaluations : seuls les inventaires changent, aucune campagne. **Exploitant** : rejouer le script des rôles avant la migration (déjà fait par `dev.ps1` et `check.ps1`), et garder le worker allumé.

## Stratégie de test

Fichiers dans `backend/tests/api/` sauf mention contraire.

| Critère | Test (fichier::nom) | Type |
|---|---|---|
| AC-1 | `test_workflows.py::test_the_three_examples_are_created_and_private` ; `::test_guest_is_refused_and_logged` ; `::test_unknown_block_setting_or_size_creates_nothing` | API |
| AC-2 | `tests/test_workflow_schemas.py::test_each_rule_names_its_step` ; `WorkflowEditor.test.tsx` | unit, UI |
| AC-3 | `test_workflow_rights.py::test_unreadable_bases_and_others_workflows_answer_the_same` | API |
| AC-4 | `test_workflow_departures.py::test_leaving_ends_runs_and_keeps_workflows` (3 cas) | API |
| AC-5 | `test_workflow_launch.py::test_preview_tells_everything_and_costs_nothing` | API |
| AC-6 | `test_workflow_cost.py::test_greediest_model_stays_under_the_maximum` (3 exemples) | API |
| AC-7 | `test_workflow_launch.py::test_missing_budget_starts_nothing` ; `test_workflow_cost.py::test_lowered_limit_does_not_stop_a_run` | API |
| AC-8 | `test_workflow_launch.py::test_changed_launch_is_refused` ; `::test_model_choice_recomputes_the_maximum` ; `::test_one_run_at_work_three_waiting` | API |
| AC-9 | `test_workflow_runs.py::test_stop_and_closed_page_end_the_run` | API |
| AC-10 | `test_workflow_approval.py::test_approval_serves_once_for_what_was_shown` ; `::test_removed_document_reaches_no_call` | API |
| AC-11 | `test_workflow_approval.py::test_waiting_survives_a_restart_then_expires` ; `::test_nothing_of_a_document_is_kept` | API |
| AC-12 | `test_workflow_expiry.py::test_reserve_is_split_then_given_back` (même mois, mois suivant) ; `MySpending.test.tsx` | DB, API, UI |
| AC-13 | `test_workflow_rewriting.py::test_second_writing_keeps_only_known_sources` | API |
| AC-14 | `copyResult.test.ts` | UI |
| AC-15 | `test_workflow_cost.py::test_each_limit_is_named_and_waits_do_not_count` | API |
| AC-16 | `test_workflow_runs.py::test_failed_step_is_tried_twice_then_named` | API |
| AC-17 | `test_workflow_runs.py::test_recent_documents_only_and_nothing_found` | API |
| AC-18 | `test_workflow_rights.py::test_lost_base_is_counted_never_named` | API |
| AC-19 | `test_workflow_rights.py::test_excluded_drive_document_changes_nothing` (sujet, date ; refus, Google muet) | API |
| AC-20 | `test_workflow_rights.py::test_lost_right_acts_at_each_moment` (moment × cause) | API |
| AC-21 | `test_workflow_rights.py::test_confidential_base_blocks_every_step` | API |
| AC-22 | `test_workflow_injection.py::test_obedient_model_changes_nothing` (5 origines) | API |
| AC-23 | `tests/db/test_isolation.py::test_new_tables_leak` (3 tables) ; `test_workflow_rights.py::test_a_run_exists_only_for_its_person` | DB, API |
| AC-24 | `test_workflow_logs.py::test_every_end_is_logged_without_content` | API |
| AC-25 | `WorkflowEditor.test.tsx`, `WorkflowRun.test.tsx`, `ApprovalStep.test.tsx` (clavier, annonces) ; parcours à 360 px, à la main, avec le navigateur | UI |

**Compléments de sécurité**

- **Droits des rôles** : `test_db_roles.py`, tables, colonnes, fonctions ; `forge_expiry` ne lit ni texte ni réponse ; `app_end_member_workflow_runs` ne touche pas une autre organisation.
- **Concurrence** : vraies connexions ; accord contre expiration, deux accords, départ contre lancement, suppression contre accord. Un seul gagne, aucun interblocage, totaux des trois comptes égaux.
- **Worker** : la tâche s'exécute pendant une longue lecture ; une erreur ne l'arrête pas ; un redémarrage rattrape le retard.
- **Prompts** : zones et versions figées ; ceux de l'Analyste identiques à la 012.

## Dépendances nouvelles

Aucune.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Worker arrêté : réserve et texte gardés plus d'une heure | Accord refusé quand même ; rattrapage au retour de la personne ou du worker. À surveiller en production |
| Un modèle cher affiche presque toujours 5 $ | Gemini Flash proposé dans les exemples de la documentation ; le montant change avec le modèle, à l'écran |
| Réserves longues : une personne à 10 $ peut se bloquer elle-même | L'écran dit ce qui est mis de côté ; refuser une attente rend le budget aussitôt |
| Documents plus longs que 20 pages : lecture incomplète | Avertissement à la validation ; résultat « incomplet » qui nomme la limite |
| Un seul document perdu arrête un Rédiger qui reprend un texte | Exigé par FR-28 ; message général |
| Séparer les blocs casse l'Analyste | Fait en premier, avec ses tests inchangés |
| « Documents récents » après une reconnexion de Drive : tout paraît nouveau | Expliqué dans l'éditeur ; borné par le nombre de documents |
| Qualité des textes inconnue | Les faux modèles ne la prouvent pas. Essai réel facultatif, avec accord |

## Découpage prévu

| Phase | Contenu | Tâches |
|---|---|---|
| 1. Socle | rôle, migration et tests de base ; schémas, règles, permission, audit et miroir ; couper une réserve ; exécution unique, commune avec l'Analyste ; gérer ses workflows | 5 |
| 2. Blocs | séparer les blocs des analyses ; accès aux documents (bases relues, dates, identifiants) ; Chercher ; prompts, Lire et Rédiger ; coût maximal | 5 |
| 3. Exécution | graphe et registre ; écran de lancement ; lancement et flux ; pause et lecture d'une attente ; accord, refus, arrêt ; pannes et reprise d'un texte ; départs ; expiration par le worker | 8 |
| 4. Interface | création et liste ; éditeur ; lancement ; suivi et validation ; résultat et copie | 5 |
| 5. Clôture | droits et non-révélation ; injection et journaux ; concurrence, coûts et limites ; inventaires et documentation ; `check.ps1` complet et parcours à la main | 5 |
| **Total** | | **28** |

**Si `tasks.md` dépasse 30** : sortir d'abord « documents récents » (une tâche environ, mais l'exemple B disparaît), puis l'avertissement de budget à la validation.

## Écarts avec la spec et interprétations

1. **Estimation** : 28 tâches, contre 24 à 26 dans la spec, à cause de la séparation des blocs et de l'expiration par le worker.
2. **FR-34** : à la fin, réponses et textes sont effacés. Le résultat n'existe que dans la page (H9). La 014 ne pourra donc montrer que les exécutions faites après elle (point 2, validé).
3. **FR-24** : une erreur qui ne peut pas réussir n'est pas retentée. Pour Lire, le second essai se fait par document.
4. **FR-28** : ouvrir une validation au moment où un droit manque n'arrête pas l'exécution ; l'approuver l'arrête. Le texte n'est montré dans aucun des deux cas.
5. **FR-14** : l'accord d'une analyse est refusé si un workflow travaille. C'est le seul changement visible de l'Analyste.
6. **FR-11** : le montant est calculé avec une taille supposée de document. Il reste un maximum, car le code s'arrête avant de le dépasser.
7. **FR-15** : au plus un appel déjà envoyé au fournisseur peut être facturé après un arrêt, comme dans la 012.

## Précisions reportées à la clôture (T027)

Trouvées au découpage (R1 à R10 de [tasks.md](tasks.md)) ou pendant le code. Aucune ne change ce que la spec promet.

| Origine | Ce qui a été fait |
|---|---|
| R1 | Six colonnes sans contenu dans `workflow_runs`, pour journaliser une expiration ou un départ et garder les limites après une validation |
| R2 | 12 routes, dont 7 en écriture |
| R3 | `workflows:use` relue sous le verrou de la personne, au lancement et à l'accord |
| R4 | Le flux garde en mémoire de quoi rendre le budget et journaliser, même si la ligne a disparu avec le workflow |
| R5 | Un accord hors délai ou sans droit termine l'exécution **et** répond 409 (`db.commit_and_raise`) |
| R6 | `run_in_progress` si un workflow travaille ; `analysis_already_running` reste pour une analyse |
| R7 | Tests des blocs : seuls le banc, les imports et un nom de paramètre changent, aucune valeur attendue |
| R8 | `workflow` ajouté à `AuditTargetType` avec la migration |
| R9 | Tests du graphe, des consignes, de Chercher et du coût dans `tests/agents/` ; `SECURITY` complétée |
| R10 | Une réserve du mois précédent qui attend encore ne figure pas dans « Dépenses » ; l'écran de validation dit toujours le montant |
| T011 | `writing_reserve` garde aussi de quoi rédiger **après** une validation. Un second essai n'est limité que par le maximum et les 30 minutes |
| T013 | Arrêter une exécution finie répond 409 `approval_closed` ; un lancement refusé est journalisé `workflow.run`, résultat `not_launched` |
| T015 | Droit perdu à l'accord : 409 `access_lost` ou `model_not_allowed`, et l'exécution finit en `failed` |
| T017 | Verrou de la personne **visée** ; attente bornée à 5 secondes, sinon le départ est annulé en entier |
| T018 | Migration `0014` : une exécution impossible à terminer est sautée |
| T025 | `run_id` de l'exécution au travail dans `workflow.deleted` |

**Limite connue** : si le serveur s'arrête pendant une étape, la réserve reste comptée. Si le workflow est ensuite supprimé dans les 6 minutes, l'exécution est nommée au journal, mais sans sa consommation. Si la personne part ou ne revient jamais, sa fin n'est pas journalisée. Piste : une migration `0015`, pour que la tâche du worker termine aussi les exécutions mortes.

## Points validés par l'utilisateur (2026-12-24)

| N° | Question | Recommandation | Raison | Conséquence |
|---|---|---|---|---|
| 1 | Quelle taille de document supposer pour annoncer le coût ? | **20 pages** | Couvre la plupart des contrats et des procédures. Avec 10 pages, on n'économise que 0,30 à 0,55 $ de réserve ; avec 30, il faut 0,70 à 1,15 $ de plus (Gemini 3.8 Flash) | Au-delà de 20 pages en moyenne, une partie des documents peut rester non lue ; l'écran le dit |
| 2 | Garder le résultat en base, pour le futur historique (014) ? | **Non** | Rien de sensible ne reste, et personne ne pourrait le relire avant la 014 | Page fermée : le résultat est perdu, même payé. L'écran prévient |
| 3 | Confier la fin des attentes au worker ? | **Oui** | Le programme tourne déjà ; aucune installation de plus | Worker arrêté : le budget mis de côté peut être rendu plus tard que prévu |
| 4 | Accepter l'ADR-0016 et les amendements des ADR-0012 et 0013 ? | **Oui** | Ils écrivent ce que la spec validée demande déjà : consignes aussi pour Lire, partage dans la 020 | Aucune décision passée n'est annulée |
