---
spec: "034"
status: planned
created: 2026-12-29
---

# Plan 034 — Tâches en parallèle, vérification, révision

> **Cadre** : [spec](spec.md), [plan 033](../033-missions-plan-en-graphe/plan.md), [ADR-0026](../../docs/adr/0026-missions-plan-propose-controle-puis-execute.md). Aucun nouvel ADR : cette spec applique les points 5, 6, 8 et 9 du 0026, qui reçoit la suite de la mesure.

## Approche

Le graphe de la 033 reste écrit en code, avec quatre nœuds au lieu de deux :

```
START ── préparer ──> plan ──> END
      ── exécuter ──> execute ──> verify ──> END
                         ^           │ un attendu manque, deux fois au plus
                         └── revise ─┘ refusée, impossible ou inutile : END
```

- `execute` lance les tâches prêtes, trois au plus, et attend la première finie.
- `verify` applique des règles, sans modèle, puis demande au plus un avis.
- `revise` demande de nouvelles tâches, les contrôle, et les ajoute à la suite. Il ne touche à aucune tâche finie.

Sans attendus (plan d'avant cette version) ou avec la vérification coupée (banc), `verify` garde les règles de fin de la 033.

## Décisions

### P1. Trois places pour toute la Mission

- Un seul compteur de trois places. Une recherche et une rédaction en prennent une chacune. Une tâche « Lire » n'en prend pas : c'est chacun de ses documents qui en prend une. Trois tâches au plus sont au travail.
- `read_documents` (registre, partagé avec les workflows) reçoit ces places. Sans elles, il lit un document à la fois, comme avant : les workflows et l'Analyste ne changent pas.
- **Même résultat quel que soit l'ordre d'arrivée** : les résultats sont rangés par position de tâche et de document, jamais par ordre d'arrivée. Ce qui dépendait de « ce qui reste » est réparti d'avance, à partir du plan : nombre de documents par recherche, volume de texte par tâche « Lire », taille des notes par document.
- *Limite connue* : si un document très long est voulu par deux lectures parallèles et que le volume manque, sa part dépend de la première des deux. Le résultat le dit alors incomplet, comme aujourd'hui.

### P2. Un compteur de dépenses sûr à plusieurs

`Meter` suppose aujourd'hui un appel à la fois. Trois changements :

- les appels en cours gardent chacun leur réservation, et le compte n'est recalé sur celui de la personne que si aucun autre appel n'est en cours ;
- un appel qui ne tient pas dans le reste **attend** la fin des autres, qui rendent ce qu'ils n'ont pas dépensé. Il n'est refusé que si plus rien n'est en cours. Sans cela, le parallèle atteindrait une limite que le mode une par une n'atteint pas ;
- un arrêt (`halt`) refuse tout nouvel appel et laisse finir ceux qui sont partis, pour payer leur vrai prix.

### P3. Une erreur qui met fin à la Mission

Arrêt par la personne, droit perdu sur tout, modèle retiré : la première tâche qui l'apprend arrête le compteur. Les autres finissent leur appel en cours et n'en lancent plus. Chaque appel relit déjà les droits et l'état de la Mission (033). Si le flux est coupé, toutes les tâches sont annulées.

### P4. Rien n'est payé deux fois

- **Lecture** : un document est lu une fois par Mission. La première lecture reçoit donc les consignes de **toutes** les tâches « Lire » qui peuvent le recevoir (bases communes) et la liste des attendus. Les suivantes reprennent ses notes après relecture des droits. Un droit perdu entre-temps rend le document « non lu ».
- Une lecture qui reçoit un texte n'a pas les mêmes données que les autres. Elle attend les lectures placées avant elle, et celles d'après l'attendent : l'ordre reste celui du plan.
- **Recherche** : mêmes mots, mêmes bases, même période : le premier résultat sert, filtré par les droits du moment.
- Une lecture ou une recherche qui a échoué n'est pas gardée.

### P5. Un résultat trop long est donné par sa partie utile

Quand les notes ou les textes ne tiennent pas dans un appel, la tâche suivante reçoit, pour chacun :
1. un résumé : ses premières lignes (les notes sont écrites de la plus utile à la moins utile) ;
2. la partie utile : les lignes qui parlent de ce que demandent sa consigne et les attendus, celles qui portent un nombre d'abord.

La demande est faite par le code, avec les mots de la tâche. *Écarté* : laisser le modèle la demander. Il faudrait un appel de plus, donc un coût maximal plus haut pour toutes les Missions. Le document dont des lignes sont écartées est affiché « lu en partie ».

### P6. Les attendus

- Le plan porte de 1 à 8 attendus : un texte (300 caractères au plus) et une forme : `text`, `table` ou `list`. Il porte aussi la langue du résultat, d'une liste fermée, ou rien.
- Ils sont dans l'empreinte de l'offre : l'accord porte sur eux.
- Chaque rédaction termine par une ligne par attendu, `@2 a1b2c3d4`, avec les sources qui y répondent, ou `@2 none`. Ces lignes sont retirées avant tout affichage. Ce n'est qu'une déclaration : seule compte une source gardée par la vérification des citations (012).

### P7. Vérifier par des règles

`mission/checks.py`, sans base ni modèle. Pour chaque attendu, la première cause qui s'applique :

| Cause | Quand |
|---|---|
| `limit` | sans réponse, et une limite (coût, durée, volume, documents) a été atteinte |
| `task_failed` | sans réponse, et une tâche a échoué pour une autre raison qu'un droit |
| `not_read` | sans réponse, et un document encore lisible n'a pas été lu |
| `not_found` | sans réponse, dans tous les autres cas, **droit perdu compris** |
| `no_source` | le texte déclare y répondre, sans source valide |
| `wrong_number` | un nombre écrit à côté d'une de ses sources n'est dans aucune des sources citées là |
| `form` | le tableau ou la liste demandé n'est pas là avec une de ses sources |

- Un document non lu ou lu en partie, une langue différente ou une tâche non finie rendent aussi le résultat incomplet, sans attendu à nommer.
- **Nombres** : lecture de la 027 (`rag/numbers.py`), étendue aux phrases. Sont contrôlés les montants, les pourcentages, les nombres à virgule et ceux de 100 et plus. Les années, les dates, les lignes de total et les petits nombres sans unité ne le sont pas : « 3 mois » s'écrit souvent « trois mois » dans la source.
- **Langue** : mots courants de six langues (fr, en, es, de, it, pt). Dans le doute, rien n'est dit.
- **État** : `complete` (aucune cause), `failed` (aucun attendu n'a de réponse), `incomplete` sinon.
- **Arrêt avancé** (FR-6) : après chaque rédaction qui n'est pas la dernière, les mêmes règles. Tout est vérifié : les tâches restantes deviennent `avoided`, un état qui ne rend pas le résultat incomplet.

### P8. Un avis, qui ne fait que douter

Un appel à la fin, avec la demande, les attendus et le résultat, seulement si aucune révision ne suit. Il donne les numéros des attendus dont il doute, rien d'autre : son texte n'est ni lu ni montré. Un doute ajoute la cause `doubt` et rend le résultat incomplet s'il était complet. Son silence, son échec ou son absence ne changent rien. Son maximum est compté dans le coût annoncé.

### P9. Réviser

- **Quand** : après vérification, pour les causes `not_found`, `no_source`, `wrong_number`, `form` et `task_failed`. Jamais si une limite est atteinte, ni après une clé refusée.
- **Combien** : deux fois au plus. Un attendu `not_found` alors que des documents ont été lus ne donne droit qu'à une révision : une recherche de plus, puis on le dit.
- **Ce que le modèle reçoit** : la demande, les bases du plan, les attendus avec leur cause, les tâches et leur état, et le résultat actuel comme donnée.
- **Ce qu'il peut répondre** : 1 à 4 tâches nouvelles. Elles peuvent recevoir les résultats des tâches finies. L'outil n'a aucun champ pour un attendu, un modèle ou un coût, et refuse tout champ inconnu.
- **Contrôle** : les règles d'un plan neuf (033), et en plus : seulement les bases et les capacités du plan approuvé, le nombre de documents qui reste, et un coût maximal qui tient dans le reste. Une réponse qui échoue n'est pas redemandée : la Mission se termine incomplète.
- **Étiquette** : celle de ce que le modèle a lu, ajoutée à tout ce que font les tâches révisées.
- **Résultat gardé** : le meilleur des textes vérifiés, celui qui a le moins de causes ; à égalité, le dernier.
- **Trace** : la personne voit les attendus en cause (textes du plan approuvé), la cause et les capacités ajoutées. Le nom et la consigne des tâches ajoutées ne sont ni montrés ni gardés : ils peuvent venir d'un document (FR-25 de la 033).

### P10. Coût maximal

`maximum_micros` = tâches du plan + deux révisions + un avis, toujours dans le plafond de l'opérateur. Le parallèle n'y change rien. L'appel d'une révision et l'avis sont bornés en taille.

### P11. Garder

Migration **0029** sur `missions` :
- `task_states` : 16 au plus, avec `avoided` ;
- `ending` (`complete`, `incomplete`, `failed`), nul avant la fin ;
- `findings` : liste de `{item, cause}`, valeurs fermées ;
- `revisions` : liste de `{items, causes, added}`, positions et valeurs fermées.

`forge_app` reçoit `UPDATE` sur ces trois colonnes. Les droits et la RLS ne changent pas. Aucun texte de modèle ni de document n'y entre.

### P12. Contrat

- `MissionPlan.expected_items`, `MissionPlan.language`.
- `MissionView` : `expected_items`, `ending`, `findings`, `revisions`.
- `MissionFinal` : `ending`, `findings` ; `incomplete` reste, et vaut `ending != complete`.
- Nouvel événement SSE `revision` : `{items, causes, added}`. Les `step` qui suivent désignent les tâches ajoutées par leur position.

### P13. Le banc et la décision

- `MISSIONS_PARALLEL` (1 à 3, 3 par défaut) et `MISSIONS_VERIFY` (oui par défaut), réglages de l'opérateur.
- Quatre modes : `graph`, `graph-one-by-one`, `graph-unverified`, `graph-plain`.
- Le rapport écrit la suite de chaque issue, mot pour mot celle de FR-18.
- La campagne réelle attend l'accord et le code de l'utilisateur. Tant qu'elle n'a pas eu lieu, l'issue est « non mesurée » et les Missions restent coupées par défaut. Les specs suivantes sont faites sans attendre (instruction du 2026-12-29).

### P14. Journal

`agent.run` ajoute `ending`, `revisions` et `tasks_avoided` : une valeur fermée et deux nombres.

## Écran

- Plan : la liste « Vous recevrez » montre les attendus.
- Suivi : plusieurs tâches « en cours » à la fois ; une tâche évitée dit « Pas nécessaire ».
- Révision : une ligne, par exemple « Plan revu : 2 étapes ajoutées (chercher, rédiger), « Pénalités » non trouvé ».
- Fin : « Complet », « Incomplet » ou « Sans réponse », puis chaque attendu manquant et sa cause.

## Tests

| AC | Preuve |
|---|---|
| AC-1 | `test_mission_parallel.py` : six tâches, ordres d'arrivée mélangés, au plus trois ensemble ; huit documents en moitié moins de temps |
| AC-2 | même fichier et `test_mission_rights.py` : arrêt, base perdue, limite pendant trois tâches |
| AC-3 | `test_mission_reuse.py` : document et recherche payés une fois, droit changé, nombres gardés |
| AC-4 | `test_mission_verify.py` : arrêt avancé ; `test_mission_runs.py` : coût rendu |
| AC-5, AC-6 | `test_mission_checks.py` (règles pures), `test_mission_verify.py` (avis) |
| AC-7, AC-8 | `test_mission_revision.py` |
| AC-9 | `test_mission_logs.py`, `MissionConversation.test.tsx` |
| AC-10, AC-11 | `test_free_campaign.py`, `test_results.py`, `test_real_campaign.py` |

Fichiers ajoutés à `SECURITY` : `test_mission_reuse.py`, `test_mission_revision.py`.

## Conformité à la constitution

- **Droits (XI)** : relus avant chaque appel, chaque reprise et chaque écriture. Une cause de droit n'est jamais dite.
- **Injection (XII)** : un document peut influencer une révision, jamais l'élargir : elle est contrôlée par du code contre le plan approuvé.
- **Coût** : maximum connu avant l'accord, jamais dépassé.
- **Simplicité** : aucune dépendance nouvelle ; deux modules nouveaux (`checks.py`, `revision.py`).

## Risques

- **Un modèle oublie les lignes `@n`** : tout paraît manquant, deux révisions partent. Le coût reste borné, et la campagne le mesurera.
- **Total calculé par le modèle** : absent des sources, il est signalé. C'est voulu jusqu'à la 035 (calculs exacts).
