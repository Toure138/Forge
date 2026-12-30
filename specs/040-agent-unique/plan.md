---
spec: "040"
status: planned
created: 2026-12-30
---

# Plan 040 — Un seul agent pour piloter Forge

Décision d'architecture : [ADR-0031](../../docs/adr/0031-une-discussion-un-mode-par-message.md).

## Approche

### P1. Une discussion « Forge »

`conversations.agent_name = 'forge'`. Le chemin d'un message reste celui de la 038 :

```
POST /choices  {message, thread_id?, knowledge_base_ids, mode?, model_id?}  → mode, modèle, ou action
POST /agents/{agent du mode}/stream  {forge: true, thread_id?, ...}         → le flux habituel
POST /configured-agents/{id}/stream  {forge: true, thread_id?, ...}
```

- `forge: true` change trois choses : la conversation cherchée ou créée est celle de `forge` ; le modèle est décidé pour ce message ; les bases envoyées deviennent celles de la discussion.
- `forge` n'est pas dans le registre des graphes : `/agents/forge/...` répond comme un agent inconnu.
- Les conversations d'avant ne changent pas (FR-3).

### P2. Données (migration 0035)

| Table | Ajout |
|---|---|
| `conversations` | `confidential boolean` : seulement vers vrai, par un déclencheur |
| `conversation_knowledge_bases` | `active boolean`, vrai par défaut |
| `conversation_messages` | sur la réponse : `mode`, `model_id`, `configured_agent_id`, `action` (JSONB `{kind, target_id?, screen?}`) |
| `analyses`, `missions` | `model_id`, `automatic` : ceux de ce plan ; vides, ceux de la conversation |

Droits de `forge_app` : `UPDATE (confidential)`, `UPDATE (active)` ; rien d'autre de nouveau. Les politiques RLS existantes couvrent ces colonnes.

### P3. Mémoire et historique

- `append_exchange` écrit aussi une réponse directe (`outcome = 'unsourced'` : déjà cachée quand une base de la discussion n'est plus lisible, puisqu'elle a pu en tenir compte).
- `_forge_page` réunit en une requête les échanges, les analyses et les missions, par date ; chaque sorte est ensuite lue par le code existant.
- `checked_history` donne à chaque mode les derniers échanges relus. `rag` et l'Analyste les prennent déjà. L'assistant les reçoit en messages, sans checkpointer. La préparation d'une Mission reçoit les demandes précédentes de la personne, tous modes confondus, dans la zone qu'elle avait déjà : jamais une réponse, donc jamais un contenu de document, et la consigne ne change pas.

### P4. Bases et confidentialité

- `GET /forge` : les dernières bases standard, actives et lisibles, de la dernière discussion « Forge ». Rien de confidentiel n'y est jamais.
- Une base confidentielle, un fichier confidentiel ou un agent dont une base l'est mettent `conversations.confidential` à vrai, dans la transaction du message.
- Cette étiquette s'ajoute à la portée de **tous** les modes, réponse directe et relevé des faits compris, et à `still_permitted`.
- Discussion confidentielle : pas de capacité web dans une Mission. Discussion seulement privée : les mots écrits d'après l'historique sont dans le plan, donc approuvés mot pour mot (037).
- FR-7 : après « aucune source », la même recherche, avec le même vecteur, dans les autres bases **standard** lisibles, 10 au plus. La recherche n'a pas de seuil : une base est nommée si son meilleur passage a un mot de la question et en est plus proche que le meilleur déjà trouvé. Rien n'est ajouté.

### P5. Les actions

`agents/capabilities/actions.py`, fermé et contrôlé au démarrage comme les capacités :

| `kind` | Écran | Permission |
|---|---|---|
| `launch` | lancement d'un workflow ou d'une méthode | `workflows:use`, puis `workflow:launch` |
| `ask_agent` | question à un agent partagé | `configured_agents:use`, puis `agent:run` |
| `make_workflow` | « Décrire votre besoin » (021) | `workflows:use` |
| `make_agent` | éditeur d'un agent | `configured_agents:create` |
| `find` | discussion, document, agent ou workflow | celle de chaque liste |
| `open_screen` | un écran d'une liste fermée | celle de l'écran |

Préparer une Mission est un mode (038) ; créer un fichier, un bouton sous un résultat (035, 036).

- `RecordFacts` gagne `action` et `screen`, deux listes fermées. La règle devient `choice-v2`. Le relevé reçoit aussi les deux demandes précédentes de la personne, jamais une réponse.
- `services/forge_actions.py` compare les mots, sans accents ni mots vides, aux noms et descriptions, dans des requêtes limitées aux droits. Trois candidats au plus, le nombre du reste n'est pas dit. Sans aucun fait (modèle rapide interdit, trop cher ou en panne), un workflow dont le nom entier, d'au moins deux mots, est dans la demande est proposé ; avec des faits, eux seuls décident, sinon « Quel est le préavis des contrats ? » proposerait de lancer un workflow « Préavis contrats ». Un document de Drive n'est jamais proposé : son nom serait montré avant la vérification de ses droits.
- `ChoiceView.action` porte `kind`, `candidates`, `screen`, `allowed`. Rien n'est lancé. Sans candidat, la carte le dit et propose de répondre autrement.
- **Réponses préremplies** : `POST /forge/answers` `{workflow_id, message}` : un appel court, borné comme le relevé, rend des valeurs ; Forge ne garde que celles qui sont mot pour mot dans la demande. La personne les relit dans l'écran de lancement.
- **Montant réservé pour le relevé** : 0,003 $ au lieu de 0,002 $. La réservation compte un jeton par octet, environ quatre fois trop ; avec l'ancienne valeur, Gemini Flash-Lite n'avait plus la place de répondre, et la règle de repli jouait toujours. Le coût réel reste sous les 0,002 $ de la 038 (FR-5).
- `POST /forge/actions` : la personne a ouvert l'écran. L'échange garde l'action, jamais une issue ; le journal reçoit `agent.action_opened`. L'issue réelle est écrite par l'écran lui-même.
- Un agent partagé déjà interrogé dans la discussion ne demande plus la carte.

### P6. Suite d'une Mission

Tant qu'une Mission attend une réponse ou un accord, un message la continue, sans relevé. La personne peut toujours choisir un autre mode.

### P7. Copilote

Ses questions restent celles de `rag`, avec la page. Avant de partir, `POST /copilot/choice` applique la même règle à la question seule : une action ou une Mission rend une carte « Ouvrir dans Forge », et rien ne part. Avec une page, une demande en plusieurs étapes reste traitée ici. Seule la sorte de l'action est dite, jamais ce que Forge trouverait. Son lien ne permet aucune route de `/forge`.

### P8. Écran

- « Forge » prend la place d'« Automatique ». `FORGE_HOME` (faux par défaut) en fait l'agent d'ouverture : la spec demande une mesure d'abord.
- `ForgeConversation` : les échanges de l'historique, puis un tour vivant par message, chacun avec son mode. La ligne du choix est au-dessus de chaque réponse.
- `ActionCard` : ce qui est proposé, un bouton par candidat, « Répondre ici ».
- Les bases sont modifiables à tout moment ; une confidentielle demande un second geste qui dit la conséquence.

## Conformité à la constitution

| Principe | Réponse |
|---|---|
| IV, VIII, humain dans la boucle | Une action est une carte ; l'accord est celui de l'écran |
| V, un seul chemin vers le modèle | Aucun nouveau graphe ; `decide()` à chaque message |
| X, XI, organisations et droits | Recherche des noms par requêtes limitées aux droits, sous RLS |
| XII, textes non fiables | Le relevé ne lit que la personne ; historique échappé dans sa zone |
| Journaux | Identifiants, listes fermées, nombres |

## Écarts proposés à la spec

1. **Une action s'ouvre dans son écran**, pas dans la discussion ; la discussion garde qu'elle a été ouverte. Un workflow a déjà ses validations, son résultat et son historique.
2. **« Préparer un agent »** ouvre l'éditeur avec la demande comme consignes de départ, sans appel au modèle.
3. **Copilote** : ses questions restent dans leurs propres conversations, lisibles dans l'historique.
4. **« Forge » n'est pas l'agent d'ouverture** avant la mesure ; un réglage l'active.

## Tests par critère

| AC | Test |
|---|---|
| AC-1 | `tests/api/test_forge_discussion.py`, `ForgeConversation.test.tsx` |
| AC-2 | suites existantes des conversations, `test_forge_discussion.py` |
| AC-3 | `tests/api/test_forge_bases.py` (`SECURITY`) |
| AC-4 | `tests/api/test_forge_actions.py`, `ActionCard.test.tsx` |
| AC-5 | `tests/agents/test_actions.py` (`SECURITY`) |
| AC-6 | `test_forge_actions.py`, par rôle |
| AC-7 | `test_forge_actions.py` |
| AC-8 | `tests/api/test_forge_injection.py` (`SECURITY`) |
| AC-9 | `test_forge_actions.py` : nombre d'appels |
| AC-10 | `tests/api/test_copilot_forge.py` (`SECURITY`) |
| AC-11 | `tests/api/test_forge_logs.py` (`SECURITY`), `test_isolation.py` |
| AC-12 | tests d'écran, parcours au navigateur |

## Risques

| Risque | Réponse |
|---|---|
| Un relevé faux propose une mauvaise action | Une carte, jamais un acte ; « Répondre ici » |
| Un nom de workflow trompeur, partagé par un collègue | Affiché en texte, avec son propriétaire ; l'écran de lancement montre tout |
| Historique lent sur une longue discussion | Une requête paginée, index existant sur la conversation |

Aucune dépendance nouvelle.
