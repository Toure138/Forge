---
spec: "039"
status: planned
created: 2026-12-30
---

# Plan 039 — Enregistrer une mission réussie comme méthode

## Approche

### P1. Une méthode est une ligne de `workflows`

`workflows.method` (JSONB) contient le plan figé et les variables ; `steps` est alors `[]`. Un `CHECK` impose l'un ou l'autre. Partage, limite de 50, départ, propriétaire remplacé, administration et suppression de la 020 s'appliquent sans une ligne de plus : ce sont les mêmes routes `/workflows`.

Les routes d'un workflow seul (lire, changer, modèles, aperçu, lancer) répondent 404 `not_found` pour une méthode, et l'inverse sur `/methods`.

```
Method = { plan: MissionPlan, variables: [{name, question, kind}], confidential: bool }
```

- Le plan garde objectif, résultat, contraintes, tâches, attendus, langue, présentation. Il perd ce qui parlait de la demande d'origine : suppositions, manques, questions, « pas encore possible ».
- Une variable est écrite `{{mois}}` dans les textes. `kind` : `text`, ou `addresses` pour une tâche « Lire une page » qui partait d'adresses écrites par la personne.
- `workflow_knowledge_bases` : les bases des tâches « Chercher ». Un plan sur le web seul garde celles de la conversation d'origine, puisqu'une Mission en a toujours une.

### P2. Le plan réellement exécuté

`missions.executed` (JSONB) est écrit à la fin d'une mission **complète**, si ce qui a servi diffère du plan approuvé : la tâche qui a donné le résultat et toutes celles dont elle dépend, sans les tâches en échec, révisions comprises.

- Il passe par le même contrôle qu'un plan neuf (`tasks_of`). S'il ne passe pas (plus de 8 tâches, moins de 2), la méthode part du plan approuvé.
- Les consignes ajoutées par une révision peuvent devoir quelque chose à un document. Elles restent sur la ligne privée de la personne et partent avec sa conversation, comme le résultat. Elles ne servent au brouillon que si tous les documents lus sont encore lisibles ; sinon, plan approuvé.

### P3. Nettoyer, montrer, confirmer

`services/method_texts.py`, pur. Chaque texte est montré ; ce qui est reconnu devient `[…]` :

| Reconnu | Comment |
|---|---|
| Adresse web, adresse e-mail | forme |
| Nom de document | noms des documents lus par la mission, et tout nom de fichier |
| Nombre | montant, pourcentage ou nombre de 3 chiffres et plus, **absent de la demande de la personne** ; une année reste |
| Extrait | 8 mots de suite d'un passage cité |

Un montant que la personne a elle-même écrit (« plus de 500 € ») est une règle de sa demande : il reste, montré à la relecture. Le nettoyage a lieu au brouillon seulement ; ce qui est enregistré est exactement ce qui a été montré et confirmé (`confirmed: true`, sinon 422).

À l'enregistrement, une adresse web dans un texte est refusée : une adresse n'a sa place que dans une réponse.

### P4. Routes

| Route | Rôle |
|---|---|
| `GET /methods/draft?mission_id=` | textes nettoyés, nombre de retraits, bases, coût maximal de l'aide |
| `POST /methods/variables` | l'aide : 0 à 5 variables ; rien n'est gardé |
| `POST /methods` | créer depuis une mission |
| `GET`, `PUT /methods/{workflow_id}` | lire, changer (propriétaire) |
| `GET /methods/{workflow_id}/launch` | questions, tâches, bases lisibles, modèles, ce qui manque |
| `POST /methods/{workflow_id}/launch` | réponses → conversation et plan en attente |

- **Créer** : mission de la personne, terminée, complète, qui ne vient pas d'une méthode reçue ; `workflows:use`. Le corps ne contient que des textes et des bases. Capacités, dépendances, nombre de documents et période viennent de la mission : un champ de plus est refusé (AC-4).
- **Contrôle** à l'enregistrement et à chaque lancement : `tasks_of` sur le plan entier, plus les variables (déclarées, utilisées, sans doublon).
- **Partager** une méthode d'origine confidentielle demande `read_again: true`, sinon 409 `method_confirmation_required`. L'origine se fixe à la création : une base de la mission est confidentielle.

### P5. L'aide aux variables

Agent caché `variables`, un appel, un outil `ProposeVariables` : valeur, nom, question. Le modèle ne réécrit rien : Forge ne garde que les valeurs présentes mot pour mot, et c'est l'écran qui les remplace après acceptation. Modèle de la conversation, décidé par `decide()` avec le niveau des bases. Journal `agent.run` de la Mission, étape `method`.

### P6. Lancer

1. `workflow:launch`, puis `agents:use` et les missions actives.
2. Capacités : permission de chacune, web permis. Sinon 409 `method_capability_unavailable`.
3. Bases : **toutes** celles du plan sont lisibles, sinon 409 `method_bases_missing`. L'écran dit « 1 des 2 bases », sans nom. Un plan figé avec une base de moins donnerait un autre résultat sans le dire.
4. Modèle de la personne : choisi, sinon celui de l'organisation.
5. Réponses : une ligne, 200 caractères ; dans une consigne, entre guillemets français ; dans une recherche, telles quelles. Une adresse doit être une adresse HTTPS.
6. Une conversation « Mission » est créée avec le plan en attente. L'accord, le coût, l'exécution et l'historique sont ceux de la 033.

Aucun appel à un modèle. Une réponse n'est jamais lue comme un ordre : les tâches sont déjà fixées.

`missions.method_id` (mis à null si la méthode disparaît) et `missions.from_method` (`own`, `received`) :

- **reçue** : `MissionTaskView.instructions` et `expected` sont vides, partout où la mission est montrée ; elle ne peut pas devenir une méthode ;
- un message écrit pendant l'attente ouvre une Mission neuve, sans montrer le plan au modèle : la correction révélerait les consignes ;
- méthode supprimée ou partage retiré : l'accord est refusé, et une mission en cours s'arrête avant l'appel suivant (`still_permitted`).

### P7. Mesurer

`agent.run` porte `method_id`. Nombre de lancements, d'issues complètes et coût moyen viennent de ce journal, filtré sur la personne. Les entrées `workflow.created`, `updated`, `deleted` portent `method: true`.

Banc : mode `replayed`. La mission `multi` complète est rejouée comme méthode, sans préparation ; coût, durée et réussite sont comparés à ceux de `multi`. Réservé à une campagne avec code.

### P8. Écran

- Sous un résultat complet : « Enregistrer comme méthode », qui ouvre l'éditeur dans « Agents ».
- Éditeur : nom, description, « Ce qui change » (variables), puis chaque texte, tâche par tâche, ses bases, les attendus. « Proposer » avec son coût. Une case « J'ai relu tous les textes » avant d'enregistrer.
- Liste : étiquette « Méthode ». Fiche : tâches, questions, et pour le propriétaire ses lancements.
- Lancement : questions, modèle, « Préparer la mission », puis la conversation avec son plan à approuver.

## Conformité à la constitution

| Principe | Réponse |
|---|---|
| IV, XII, textes non fiables | Consignes et réponses échappées dans leurs zones ; un plan figé n'a pas de champ qu'une réponse puisse changer |
| V, modèles par le serveur | `decide()` au brouillon, au lancement et à l'accord |
| VIII, porte humaine | Relecture avant d'enregistrer, accord de la 033 à chaque lancement |
| X, organisations | Mêmes tables, mêmes politiques ; `missions.method_id` par clé composée |
| XI, droits | Bases, modèles et budget de la personne qui lance |
| Journaux | Identifiants, nombres, mots fermés |

## Écarts proposés à la spec

1. **Une base manquante refuse le lancement**, là où un workflow continue avec celles qui restent (018). FR-10 le demande.
2. **L'accord d'une méthode reçue cache les consignes** : FR-12 l'emporte sur la 033, qui montre tout.
3. **Un montant de la demande d'origine reste** : ce n'est pas un nombre lu dans un document.
4. **Les mots d'une recherche web restent visibles à qui reçoit la méthode** : ils partent de son compte, et la 037 (FR-5) exige de les montrer mot pour mot avant l'accord. Le reste des consignes est caché. L'écran de partage le dit au propriétaire.
5. **Repli sur le plan approuvé** quand le plan exécuté n'est pas un plan valable.

## Tests par critère

| AC | Test |
|---|---|
| AC-1 | `tests/agents/test_mission_executed.py`, `tests/api/test_methods.py` |
| AC-2 | `tests/agents/test_method_variables.py`, `test_methods.py`, `MethodEditor.test.tsx` |
| AC-3 | `tests/services/test_method_texts.py`, `test_methods.py` |
| AC-4 | `test_methods.py` |
| AC-5 | `tests/api/test_method_launch.py` |
| AC-6 | `tests/api/test_method_rights.py` (dans `SECURITY`) |
| AC-7 | `test_method_launch.py` |
| AC-8 | `test_method_rights.py`, `tests/db/test_isolation.py`, `test_cross_org_ids.py` |
| AC-9 | `tests/api/test_method_logs.py` (dans `SECURITY`) |
| AC-10 | `MethodEditor.test.tsx`, `MethodLaunch.test.tsx`, parcours au navigateur |

## Risques

| Risque | Réponse |
|---|---|
| Un détail privé reste dans une consigne | Relecture de tout le texte, confirmation ; dite deux fois si l'origine est confidentielle |
| Une consigne trop trouée par `[…]` | Le trou est visible, la personne le remplace |
| Une réponse trop longue pour une consigne | Refus qui le dit, jamais une coupe |

Aucune dépendance nouvelle.
