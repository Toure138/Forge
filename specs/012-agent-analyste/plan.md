# Plan technique de la spec 012 — Agent Analyste

**État** : validé par l'utilisateur le 23 décembre 2026. [Spec 012](spec.md) · [ADR-0014](../../docs/adr/0014-analyste-graphe-fixe-et-accord-en-base.md) · [ADR-0013](../../docs/adr/0013-workflows-assembles-par-blocs.md)

## Résumé de l'approche

L'Analyste est un graphe LangGraph fixe, en deux exécutions séparées. La **préparation** comprend la demande, cherche et propose un plan. L'**analyse**, lancée par l'accord de la personne, lit chaque document du plan dans un appel isolé, puis rédige.

Le modèle propose et relève ; le code cherche, lit, compte et arrête. Tout appel au modèle passe par un compteur, qui réserve son coût maximal avant de le lancer.

Entre les deux exécutions, la base garde la demande, sa reformulation et des identifiants. Elle ne garde ni nom, ni texte de document, ni note.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Q1 à Q11 tranchées. Les interprétations sont listées à la fin. |
| II. TDD | ✅ | Chaque tâche commence par son test. Une garde de sécurité est vue rouge avant d'être gardée. |
| III. Pas de vrai LLM en test | ✅ | `FakeModels`, `FakeEmbedder`, faux Google. |
| IV. Agents déterministes | ✅ | Graphe fixe, prompts versionnés dans `prompts.py`. Aucun effet de bord externe ; l'accord est une ligne en base (ADR-0014). |
| V. Un seul chemin vers le modèle | ✅ | `get_chat_model()` inchangé ; `decide()` reste appelée par `routes/agents.py` seulement. |
| VI. Contrat API | ✅ | Schémas Pydantic et `api.ts` modifiés dans la même tâche. |
| VII. Simplicité | ✅ | Aucune dépendance. Pas de moteur de workflows, pas de lecture en parallèle, pas de route de relecture d'un plan. |
| VIII. Observabilité | ✅ | Étapes et erreurs en SSE, journal d'usage pour la préparation, l'accord et l'analyse. |
| IX. Sécurité | ✅ | `extra="forbid"`, textes bornés, aucun accès aux fichiers du serveur. |
| X. Isolation des organisations | ✅ | RLS forcé par organisation **et** personne, filtre explicite, test de fuite par table. |
| XI. Aucune élévation de privilèges | ✅ | Droits de la personne relus avant chaque étape, en SQL et en direct pour Drive. |
| XII. Documents = données | ✅ | Noms, titres, passages et notes échappés dans leur zone. Aucun outil exécuté par le modèle. |

## Choix

**P1. Graphe fixe, pas deepagents** (écart avec D10, [ADR-0014](../../docs/adr/0014-analyste-graphe-fixe-et-accord-en-base.md)). Avec deepagents, le modèle choisit le nombre d'appels et garde les textes dans son état. Le coût maximal, l'oubli des notes et l'arrêt seraient alors difficiles à garantir. Le modèle répond par un appel d'outil dans la préparation, pour obtenir des données structurées : Forge en lit les arguments et n'exécute jamais l'outil. Q6 (modèles à outils) reste donc utile.

**P2. L'accord est une ligne en base, valable une heure.** Écartés : `interrupt()` avec checkpointer, qui conserverait des passages ; un jeton signé dans le navigateur, qui n'empêche pas une double approbation ; la mémoire du serveur, perdue au redémarrage.

**P3. Le coût est réservé appel par appel.** Détail dans « Coût maximal ». Écartés : une estimation sans garantie ; une borne stricte sur tout le volume, qui dépasserait 5 $ dès quelques documents avec un modèle cher.

**P4. Drive a ses propres bornes, jamais annoncées.** Détail dans « Droits et Drive ».

**P5. Un document entier est la suite de ses passages indexés.** Écarté : enregistrer aussi le texte complet, donc une seconde copie à protéger et une réindexation. Le recouvrement entre passages (50 tokens au plus) reste dans le texte envoyé et compte dans le volume : le retirer ferait citer un passage dont le modèle n'a pas vu le début.

**P6. Une lecture à la fois.** La spec dit « un par un ». Trois lectures en parallèle iraient plus vite, mais réserveraient trois fois le coût maximal d'un appel et arrêteraient donc les grandes analyses plus tôt. La mémoire n'est pas en cause : le modèle est distant et un appel porte 90 Ko de texte au plus.

**P7. L'analyse vit dans la requête SSE.** La fermeture annule l'appel en cours, comme pour `rag`. Une route d'arrêt s'y ajoute : elle marche même si un proxy ne transmet pas la fermeture. Écarté : une tâche de fond, contraire à Q9.

**P8. Petit analyseur maison pour l'affichage.** Il connaît quatre formes : titre, liste, tableau et gras. Tout le reste est du texte. Écarté : `react-markdown` avec `remark-gfm`. Ils sont sous licence MIT et entretenus, mais apportent des dizaines de paquets et activent par défaut les liens et les images, qu'il faudrait désactiver.

**P9. Le brouillon n'est pas diffusé.** L'écran montre l'étape « Rédaction », puis le résultat vérifié. Un texte long affiché sans ses sources, puis corrigé, serait trompeur.

## Conception de l'agent

- **Type** : `StateGraph`, compilé sans checkpointer, comme `rag`. Il refuse d'en recevoir un.

```mermaid
graph TD
  START -->|sans plan| understand --> search --> select --> E1[END : plan ou aucun document]
  START -->|plan approuvé| read
  read -->|document suivant| read
  read -->|fini ou limite| write --> verify --> E2[END : résultat]
```

- **État** (en mémoire seulement) : reformulation, recherches, candidats, puis notes et passages cités par document, et limites atteintes.
- **Contexte d'exécution** : l'accès aux documents, le compteur, la demande et le plan. Jamais dans l'état.
- **Outils exécutés par le modèle** : aucun. Sous-agents, `interrupt_on`, `response_format` : N/A.

| Nœud | Le modèle reçoit | Le modèle rend | Le code |
|---|---|---|---|
| `understand` | la demande et les 10 derniers échanges, 24 Ko au plus | une reformulation (1 000 caractères) et des recherches | tronque au nombre permis |
| `search` | rien | rien | liste jusqu'à 200 noms, lance les recherches (8 passages chacune) |
| `select` | noms numérotés `d1`, `d2`… et passages, 80 Ko au plus | des numéros, du plus au moins utile | écarte les numéros inconnus, garde 20 documents, répartit le volume |
| `read` | la reformulation et une partie d'un document | des notes avec `[id du passage]` | ne garde que les lignes qui citent un passage de cette partie |
| `write` | la demande, la reformulation et les notes encore permises | le résultat avec `[id]` | aucun document, aucun nom hors des notes |
| `verify` | rien | rien | `verify_citations` et `still_citable` |

- La **reformulation** est écrite avant toute lecture : elle peut être conservée. Pour un message de suite, elle s'appuie sur les résultats précédents, qui viennent de documents. Ces résultats sont donc échappés dans une zone `<history>`, comme une donnée, et la reformulation est affichée dans le plan : la personne la voit avant d'approuver. Elle est échappée à son tour dans les étapes suivantes. Test : un résultat précédent hostile ne change ni les bases, ni le plan approuvé, ni les limites (cas ajouté à AC-16).
- L'historique ne va qu'à `understand`. La rédaction ne le reçoit pas.
- Un numéro `d1` ne vaut que pour cette préparation. Un nom ou un identifiant donné par la personne ne sert jamais à lire directement un document.
- Un appel d'outil demandé pendant `read` ou `write` est ignoré.
- `select` ne trouve rien, ou aucun document n'est lisible : message fixe, sans plan (AC-4).
- `read` ne relève rien d'utile dans aucun document : résultat `not_found`, sans appel de rédaction.

### Les cinq parties (FR-25)

| Partie | Module | Ce qu'elle contrôle elle-même |
|---|---|---|
| Chercher | `agents/blocks/search.py` | droits en SQL, Drive, modèle permis, nombre de recherches |
| Lire | `agents/blocks/read.py` | droits du document maintenant, modèle permis, volume, essais, délimitation |
| Rédiger | `agents/blocks/write.py` | droits de chaque document noté, modèle permis, délimitation, citations |
| Limiter | `agents/blocks/limits.py` | coût, durée, recherches, volume et essais ; seul point d'appel au modèle |
| Faire valider | `services/analyses.py` | personne, organisation, usage unique, expiration, documents du plan |

Chaque partie reçoit deux objets **obligatoires** : l'accès de la personne (`services/document_access.py`) et le compteur (`Meter`). Elle ne peut donc ni lire, ni appeler le modèle sans eux. Aucune interface commune ni moteur n'est créé : la 018 les écrira.

`Meter.call()` fait, dans cet ordre :

1. relit les niveaux des bases et les règles, puis `decide()` : modèle non permis → arrêt, sans repli ;
2. pendant une analyse, vérifie en base qu'elle est toujours en cours et prolonge son bail ;
3. vérifie la durée et réserve le coût ;
4. appelle le modèle, sans connexion à la base ;
5. remplace la réserve par le coût réel.

Le contrôle du modèle (étape 1) lui est fourni par `routes/agents.py`, sous forme de fonction : `decide()` garde son seul appelant.

### Prompts

- `agents/analyst/prompts.py` (comprendre, choisir) et `agents/blocks/prompts.py` (lire, rédiger), chacun avec sa version et son empreinte.
- Noms, titres, passages et notes passent par `escape_text` et `escape_attribute`, dans `<documents>`, `<document>`, `<passage>` et `<notes>`. Le rappel des règles vient en dernier, comme pour `rag`.
- Un relevé tiré d'un document reste non fiable. À la rédaction, il est échappé une nouvelle fois dans `<notes>`.

## Flux d'une analyse

### Préparation : `POST /agents/analyst/stream`

1. Code existant : permission, bases lisibles, conversation, modèle, puis connexion rendue. S'ajoute une condition : le modèle a un prix connu (P3).
2. Transaction courte : conversation créée si besoin ; plan précédent de la conversation → `abandoned`.
3. `understand`, `search`, `select`.
4. Droits et Drive relus. Taille des documents calculée, volume réparti, coût maximal calculé.
5. Transaction courte : tout autre plan en attente de la conversation → `abandoned`, puis plan enregistré `pending`. Seul le dernier plan affiché peut donc être approuvé.
6. Événement `plan`, puis `done`. Aucun document : événement `final`, échange écrit, statut `empty`.

### Accord : `POST /analyses/{id}/approve`

Tout se passe dans la transaction de la requête, avant d'ouvrir le flux :

1. analyse de cette personne et de cette organisation, sinon 404 `conversation_not_found` ;
2. statut `pending` et plan non expiré, sinon 409 `plan_not_pending` ;
3. documents gardés : au moins un, tous dans le plan, sinon 422 `documents_not_in_plan` ;
4. bases encore lisibles et modèle permis, sinon les refus existants ;
5. aucune autre analyse en cours, sinon 409 `analysis_already_running` ;
6. `pending` → `running`, documents retirés notés `removed`, bail posé. La limite `volume` du plan est retirée si aucun document gardé n'est coupé ; les autres restent.

Un refus aux étapes 3 à 5 laisse le plan en attente. Rien n'est lu.

### Lecture et rédaction

1. Pour chaque document, dans l'ordre du plan : droits relus, passages relus, une ou plusieurs parties envoyées, notes gardées en mémoire.
2. La lecture s'arrête quand il n'y a plus de document ou qu'une limite est atteinte.
3. Avant la rédaction, les droits de tous les documents lus sont revérifiés. Les notes d'un document devenu illisible sont jetées, et il est « non lu ». S'il n'en reste aucun : arrêt, sans résultat.
4. Rédaction, puis vérification des citations avec les droits du moment.
5. Dans une seule transaction : `running` → `completed`, échange écrit, lecture de chaque document notée. Si l'analyse n'est plus `running`, rien n'est écrit.
6. Événement `final`, puis `done`.

### Lire un document

- Passages triés par `ordinal`, relus par une requête filtrée par les droits, puis groupés en parties de 90 000 octets au plus une fois échappées et délimitées (environ 28 pages).
- **Répartition du volume** : 1,8 million de caractères pour l'analyse. Les documents les plus courts sont pris en entier ; les longs se partagent le reste à parts égales.
- **Document trop long** : ses passages sont classés par proximité avec la reformulation (vecteurs existants), pris jusqu'à sa part, puis remis dans l'ordre du texte. Il est annoncé « en partie » dans le plan. Ce classement compte pour une recherche.
- La part prévue est enregistrée. Si le document a grandi entre-temps, il n'est pas lu au-delà.
- **Notes** : 80 Ko au plus pour toute l'analyse, partagés entre les documents, 20 Ko au plus chacun. Le modèle connaît sa limite. Si ses notes la dépassent et sont coupées, le document est dit lu « en partie ».
- **Citation** : un passage n'est citable que s'il a été lu pendant cette analyse. Deux passages au même identifiant court : aucun n'est cité (règle actuelle).

## Coût maximal

### Garantie

Pour chaque appel, le compteur réserve :

> octets de l'entrée × prix d'entrée + sortie maximale × prix de sortie

- Un token couvre au moins un octet de texte : le nombre d'octets majore donc le nombre de tokens. Une marge de 2 000 tokens couvre les messages et la définition des outils.
- La sortie est plafonnée à 16 000 tokens par appel, **réflexion comprise**.
- L'entrée est limitée à 95 000 octets par appel, donc à moins de 100 000 tokens. Aucun supplément de prix pour entrée longue n'est atteint : 100 000 tokens pour Claude Haiku 5.5, 272 000 pour GPT-5.5. Le catalogue n'a pas besoin de porter les paliers.
- Les nouvelles tentatives cachées des bibliothèques sont coupées. Un second essai est un appel comme un autre, réservé et compté.
- Une lecture n'est lancée que si **dépense + réserve de cette lecture + réserve de la rédaction ≤ maximum**.
- Après l'appel, l'usage réel remplace la réserve. Usage inconnu (coupure, délai dépassé) : la réserve entière reste comptée.
- **Appel refusé** (décision de l'utilisateur, 23 décembre 2026) : rien n'est compté pour une erreur 429, chez tous les fournisseurs, ni pour une erreur 5xx de Google. Google écrit que les erreurs HTTP 4xx et 5xx ne sont [pas facturées](https://aistudio.google.com/docs/billing) (lu le 23 décembre 2026). Pour le 429 d'Anthropic et d'OpenAI, c'est une hypothèse : l'appel est refusé avant d'être traité, mais leurs pages ne parlent pas de facturation. Leurs erreurs 5xx gardent la réserve entière. Sans cette règle, deux refus sur un document pouvaient épuiser le maximum et empêcher de lire les autres (AC-6).
- Montants en millionièmes de dollar, en entiers arrondis au-dessus.

### Maximum annoncé

> le plus petit de 5 $ et de : préparation déjà dépensée + estimation des lectures + **deux** réserves de la plus grande lecture + réserve de la rédaction

**Deux réserves de lecture** (décision de l'utilisateur, 23 décembre 2026, après la revue) : une première lecture coupée, au coût inconnu, garde sa réserve. Avec une seule réserve, le second essai était refusé sur un petit plan, et toute l'analyse échouait. Chacune compte quatre octets par caractère, le plus long en UTF-8, dans la limite d'une partie : un texte dense, en chinois par exemple, tient donc aussi.

L'estimation compte un token pour deux octets et 4 000 tokens de sortie par partie. Elle peut être fausse sans danger : le compteur, lui, reste strict et l'analyse finit plus tôt. Si le calcul dépasse 5 $, le plan prévient que l'analyse peut s'arrêter avant la fin. Retirer un document ne recalcule pas le maximum : il reste vrai.

Exemples **calculés, non mesurés** (prix du catalogue, 22 décembre 2026) :

| Modèle | 4 documents de 12 pages | 12 documents de 10 pages | 20 documents de 30 pages |
|---|---|---|---|
| Claude Haiku 5.5 | 0,07 $ au plus (≈ 0,01 $ probable) | 0,10 $ (≈ 0,03 $) | 0,25 $ (≈ 0,12 $) |
| Claude Sonnet 5.6 | 1,40 $ (≈ 0,29 $) | 1,98 $ (≈ 0,67 $) | 4,83 $ (≈ 2,32 $) |
| Claude Opus 5.5 | 2,79 $ (≈ 0,58 $) | 3,95 $ (≈ 1,34 $) | 5 $, arrêt probable avant la fin |
| Claude Fable 5.2 | 5 $, arrêt possible en cas d'échec (≈ 1,16 $) | 5 $, arrêt possible | 5 $, arrêt probable avant la moitié |
| Gemini 3.8 Flash, 4 Hydrogen, Helium | 1,05 $ (≈ 0,22 $) | 1,48 $ (≈ 0,50 $) | 3,62 $ (≈ 1,74 $) |
| Gemini 4 Neon | 2,10 $ (≈ 0,44 $) | 2,97 $ (≈ 1,01 $) | 5 $, arrêt possible |
| Gemini 4 Carbon | 2,79 $ (≈ 0,58 $) | 3,95 $ (≈ 1,34 $) | 5 $, arrêt probable avant la fin |

L'utilisateur emploiera surtout des modèles Google. Leurs lignes sont déduites des prix du catalogue, à nombre de tokens égal.

Le maximum annoncé vaut donc souvent deux à cinq fois la dépense probable, surtout pour un petit plan. C'est le prix d'un maximum tenu.

### Ce qui reste une hypothèse

- Les prix sont ceux du catalogue, relevés à une date. Un changement chez le fournisseur n'est pas vu.
- Le compte suppose que le fournisseur respecte la sortie maximale, réflexion comprise. Google le documente ([réflexion](https://aistudio.google.com/docs/thinking), lu le 23 décembre 2026) : la limite inclut la réflexion et coupe la réponse ; la réflexion est facturée au prix de sortie. Cette page décrit l'API Interactions ; la référence de `generateContent`, utilisée par `langchain-google-genai`, ne le précise pas. Un appel réel, avec l'accord de l'utilisateur, le confirmera.
- `langchain-google-genai` ajoute les tokens de réflexion à la sortie (vérifié dans le paquet installé) : le compteur les voit.
- Chez Google, une réflexion longue peut consommer toute la sortie et rendre une réponse vide, facturée. Elle est traitée comme une sortie coupée : second essai pour une lecture. Test avec un modèle factice.
- Un 429 d'Anthropic ou d'OpenAI est supposé non facturé (voir « Garantie »).
- La page des [prix de Google](https://aistudio.google.com/docs/pricing) lue ne mentionne aucun supplément pour une entrée longue.
- Le compte se fie à l'usage déclaré par le fournisseur. Sa facture fait foi.

### Modèle sans prix

Un modèle au prix non communiqué ou hébergé par la plateforme n'est pas proposé : aucun maximum ne pourrait être annoncé, et Q6 écarte le modèle local.

### Construction du modèle

`bounded(entry, output_tokens)`, dans `core/llm/`, rend une copie de l'entrée du catalogue avec la sortie plafonnée et un seul essai (0 nouvelle tentative pour Anthropic et OpenAI, 1 essai total pour Google). `get_chat_model()` lit déjà ces deux champs : il ne change pas. `AgentSpec` porte le plafond, et le registre garde un modèle par couple (modèle, plafond).

## Limites

| Limite (Q4) | Valeur | Où elle s'applique | Effet |
|---|---|---|---|
| Documents | 20 | `select` | les 20 plus utiles, limite nommée dans le plan |
| Volume | 1,8 million de caractères (600 pages) | répartition du plan | documents « en partie », limite nommée dans le plan |
| Recherches | 20, dont une gardée pour classer les documents trop longs | `search` | recherches en trop non lancées |
| Durée | 30 min après l'accord, dont 5 gardées pour rédiger | avant chaque lecture | lecture arrêtée, puis rédaction |
| Coût | 5 $, préparation comprise | avant chaque appel | lecture arrêtée, puis rédaction |
| Essais | 2 échecs par document | `read` | document « non lu », ou « en partie » si une partie a été lue |

- Cinq réglages `ANALYST_*` permettent à l'exploitant de **baisser** ces valeurs ; le schéma refuse de dépasser Q4. Les deux essais sont fixes.
- Un appel dure 5 minutes au plus. Un appel de lecture encore en cours à la 25e minute est coupé : la rédaction garde ainsi ses 5 minutes.
- La rédaction est essayée une seconde fois seulement si le coût et la durée le permettent. Un résultat coupé par la sortie maximale est gardé jusqu'à sa dernière ligne entière et marqué « incomplet ».
- Clé refusée, permission refusée ou modèle inconnu : arrêt immédiat, sans essayer les autres documents.
- Toute limite atteinte, ou tout document non lu, rend le résultat « incomplet ».

## Droits et Drive

`services/document_access.py` est lié à une personne, une organisation et des bases. Il offre quatre lectures : lister, chercher, lire un document, vérifier des citations. Chacune est une transaction courte qui relit l'appartenance aux bases dans la requête SQL. Il réutilise `_citable_chunks`, `passages_in`, `still_citable` et `mounted`.

| Moment (FR-15) | Bases, niveaux, modèle | Drive |
|---|---|---|
| Préparation | avant chaque appel | 200 fichiers et 20 s au plus, liste et recherches comprises |
| Accord | dans la transaction | non : revérifié juste après, avant chaque lecture |
| Avant chaque lecture | oui | ce fichier, 5 s au plus |
| Avant la rédaction et après elle | oui | fichiers lus, 20 au plus, 10 s au plus |

- Chaque vérification crée une nouvelle instance de `LiveChecks`, qui sinon garderait ses décisions. Le cache de cinq minutes de la 006 s'applique (AC-13). Ses bornes deviennent des paramètres, avec les valeurs actuelles par défaut : `rag` ne change pas.
- **Drive est vérifié avant de compter** : la liste, les nombres, le volume et le coût ne portent que sur des documents permis.
- La liste prend plus de 200 lignes, vérifie, puis garde les 200 premières permises. Un document interdit ne prend donc la place d'aucun autre.
- Une borne Drive atteinte exclut sans rien dire.
- Si un dossier est branché, un avis fixe s'affiche : « Des documents Drive peuvent manquer. » Il ne dépend ni de la demande ni du résultat.
- Un document retiré en cours d'analyse est « non lu », sans raison, comme un document en échec.
- Si plus de 200 documents sont lisibles, le plan dit que la liste était incomplète. Ce nombre est compté après les droits.

## Modèle de données

Migration `0011_analyses.py` (`down_revision = "0010"`), en SQL explicite.

**`analyses`**

| Colonne | Type | Contrainte |
|---|---|---|
| `id` | uuid | clé primaire ; `UNIQUE (organization_id, user_id, id)` |
| `organization_id`, `user_id`, `conversation_id` | uuid | clé composite vers `conversations`, `ON DELETE CASCADE` |
| `request` | text | 1 à 2 000 caractères |
| `understanding` | text | 0 à 1 000 caractères ; écrite sans aucun texte de document |
| `status` | text | `CHECK` : `pending`, `running`, `refused`, `abandoned`, `empty`, `completed`, `interrupted`, `failed` |
| `searches_used` | integer | 0 à 20 |
| `spent_micros`, `max_cost_micros` | bigint | ≥ 0 ; dépense de la préparation, maximum annoncé |
| `limits` | text[] | `CHECK` : inclus dans `documents`, `volume`, `searches`, `duration`, `cost` |
| `created_at`, `expires_at` | timestamptz | horloge injectée |
| `lease_expires_at` | timestamptz, nul possible | non nul si et seulement si `status = 'running'` |
| `finished_at` | timestamptz, nul possible | |
| `message_id` | uuid, nul possible | réponse enregistrée, sans clé étrangère |

- Index unique partiel `(organization_id, user_id) WHERE status = 'running'` : une seule analyse en cours.
- Index unique partiel `(conversation_id) WHERE status = 'pending'` : un seul plan en attente par conversation.

**`analysis_documents`** : `organization_id`, `user_id`, `analysis_id`, `document_id`, `knowledge_base_id`, `position`, `planned_characters`, `total_characters`, `reading`.

- Clé primaire `(analysis_id, document_id)` ; clé composite vers `analyses`, `ON DELETE CASCADE`.
- `reading` : `CHECK` parmi `planned`, `removed`, `full`, `partial`, `unread`.
- Pas de clé vers `documents`, comme `conversation_knowledge_bases` : un identifiant étranger ne donnerait rien, car toute lecture repasse par la requête filtrée.

### Statuts

```
(préparation) → pending → running → completed | interrupted | failed
             ↘ empty    ↘ refused | abandoned
```

`failed` couvre l'erreur du modèle, le modèle devenu interdit et la perte de tous les documents. La raison va au journal, pas en base. Une préparation interrompue ou en erreur n'enregistre rien.

### RLS et droits

Les deux tables ont `ENABLE` et `FORCE ROW LEVEL SECURITY`, avec la politique `app_owner_isolation` existante : organisation **et** personne.

| Table | `forge_app` | Autres rôles |
|---|---|---|
| `analyses` | `SELECT`, `INSERT`, `UPDATE (status, limits, lease_expires_at, finished_at, message_id)` | aucun |
| `analysis_documents` | `SELECT`, `INSERT`, `UPDATE (reading)` | aucun |
| `conversations`, `conversation_messages`, `conversation_knowledge_bases` | inchangé : `SELECT`, `INSERT` | inchangé |
| `documents`, `chunks`, `drive_*`, `audit_events` | inchangé, suffisant | inchangé |

- La demande, le maximum et la liste des documents ne sont pas modifiables en base. Un plan affiché ne peut donc pas changer.
- Aucun `DELETE` ni fonction `SECURITY DEFINER`.

### Verrous

Toute transition (plan, accord, refus, arrêt, fin) commence par un verrou consultatif de transaction propre à la personne et à l'organisation. Le verrou de conversation d'`append_exchange` vient ensuite. L'ordre est unique, donc sans interblocage. Les index uniques restent une seconde protection.

**Bail** : 6 minutes, prolongé avant chaque appel (5 minutes au plus). Après un arrêt brutal du serveur, la personne peut relancer une analyse après 6 minutes au plus. L'accord suivant passe l'ancienne en `interrupted`.

### Mémoire

- Un résultat est écrit par `append_exchange`, sans changement : l'ouverture des citations fonctionne telle quelle.
- L'historique donné à `understand` vient d'`analyses` et de sa réponse, si elle existe. Une demande refusée, arrêtée ou en échec reste donc comprise au message suivant (AC-19).

### Listes fermées

| Liste | Changement |
|---|---|
| `ck_audit_events_target_type`, `AUDIT_OUTCOME_VALUES`, `RAG_OUTCOME_VALUES` | aucun |
| `AuditAction` (code et `api.ts`) | + `agent.plan_decided` |
| `RunResult` (code) | + `stopped` : droits perdus ou modèle devenu interdit, issue `denied` |
| Permissions et matrice | aucun : `agents:use` exclut déjà les Invités |

### Retour arrière

Suppression des deux tables. Les conversations `analyst` restent, inaccessibles à l'ancien code.

## Contrat API

Permission `agents:use`, session, CSRF et organisation active pour toutes les routes.

| Méthode | Chemin | Requête | Réponse | Erreurs propres |
|---|---|---|---|---|
| GET | `/agents` | | + `analyst` | |
| GET | `/agents/analyst/models` | bases, comme `rag` | `UsableModels`, modèles à prix connu seulement | existantes |
| POST | `/agents/analyst/stream` | `RunRequest`, comme `rag` | SSE : plan, ou `final` sans document | existantes |
| POST | `/agents/analyst/invoke` | | | 422 `agent_requires_approval` |
| POST | `/analyses/{analysis_id}/approve` | `{document_ids}`, 1 à 20, distincts | SSE : analyse | 404 `conversation_not_found`, 409 `plan_not_pending`, 409 `analysis_already_running`, 422 `documents_not_in_plan`, refus de modèle et de bases existants |
| POST | `/analyses/{analysis_id}/refuse` | | 204 | 404, 409 `plan_not_pending` |
| POST | `/analyses/{analysis_id}/stop` | | 204, même si elle est déjà finie | 404 |

L'analyse d'une autre personne, d'une autre organisation ou inexistante : même 404 `conversation_not_found`. Aucune route ne relit un plan : il disparaît avec la page (spec 014).

### Schémas (`schemas/analyses.py`)

- `PlannedDocument` : `document_id`, `name`, `pages`, `planned_pages`, `partial`. Une page vaut 3 000 caractères : l'écran dit « environ ».
- `AnalysisPlan` : `analysis_id`, `understanding`, `documents`, `model` (`ModelRef`, avec le fournisseur), `max_cost_usd`, `limits`, `may_stop_early`, `listing_incomplete`, `expires_at`.
- `ApproveRequest` : `document_ids`, `extra="forbid"`.
- `AnalysisFinal` : `text`, `outcome`, `citations`, `message_id`, `readings` (`[{document_id, reading}]`), `limits`, `incomplete`, `truncated`.

### Événements SSE

| Événement | Données | Quand |
|---|---|---|
| `metadata`, `notice`, `done` | existants ; `notice` gagne `drive_may_be_missing` | les deux flux |
| `step` | `step` parmi `understand`, `search`, `select`, `read`, `write`, `verify` ; `documents_read` et `documents_total` pour `read` | avant chaque étape |
| `plan` | `AnalysisPlan` | fin de la préparation |
| `final` | `AnalysisFinal` | résultat enregistré, ou aucun document |
| `error` | existant, plus `analysis_access_lost`, `analysis_model_not_allowed`, `analysis_stopped` | arrêt sans résultat |

- Pas d'événement `token` (P9).
- **Flux long** : `sse-starlette` envoie déjà un battement toutes les 15 s et surveille la fermeture. Ni uvicorn ni le proxy de Vite ne fixent ici de délai de réponse. En production, le délai de Cloud Run devra dépasser 30 minutes (5 par défaut) : à noter dans `architecture.md`.
- La fin est journalisée sous protection contre l'annulation, comme pour `rag`.

## Frontend

| Élément | Contenu |
|---|---|
| `ChatPanel` | « Analyste » dans les agents intégrés ; choix des bases et du modèle existants |
| `AnalystConversation`, `useAnalysis` | échanges, plan en attente, progression, erreurs ; un nouveau message remplace le plan affiché |
| `PlanCard` | compréhension, documents avec cases à cocher, « en partie : environ 210 pages sur 400 », modèle et fournisseur, coût maximal, avertissements, « Approuver et lire », « Refuser » |
| `AnalysisProgress` | étape, « 3 documents lus sur 12 », « Arrêter » |
| `AnalysisResult` | « Résultat incomplet » et limites en tête, documents lus en entier, en partie, non lus, texte mis en forme, « Copier » |
| `RichText` | titres, listes, tableaux et gras en éléments React ; marqueurs `[n]` d'`AnswerText` réutilisés |

- **`RichText`** : jamais de HTML, d'`img` ni d'`a`. Tableau avec en-têtes de colonne, dans une zone nommée, focalisable et défilable. Titres décalés sous ceux de la page. Seul l'Analyste l'utilise : l'affichage de `rag` ne change pas.
- **Arrêter** : appelle la route d'arrêt, puis ferme le flux. Fermer la page ferme le flux.
- **Annonces** : étapes et compteur dans une zone `role="status"` ; le focus va au plan, puis au résultat.
- **Copier** : le texte affiché, avec les numéros de citation. Un échec est annoncé.
- États : chargement, aucun document, plan expiré, analyse déjà en cours, erreur, arrêt.

## Journal d'usage

Cible `agent`, identifiant `analyst`. Des identifiants, des nombres et des valeurs de listes fermées seulement.

| Action | Quand | Détails |
|---|---|---|
| `agent.run`, `stage: preparation` | fin de la préparation, interrompue comprise | modèle, bases, appels, tokens, coût, résultat |
| `agent.plan_decided` | accord, refus, abandon | `decision` (`approved`, `refused`, `abandoned`), modèle, nombres de documents gardés et retirés |
| `agent.run`, `stage: analysis` | fin de l'analyse | idem, plus limites, `document_ids` lus, citations gardées et retirées, `reason` si `stopped` |
| `permission.denied` (existante) | Invité | inchangé |

« Abandonné » est constaté au prochain passage de la personne : un nouveau message, ou une demande après l'expiration. Si elle ne revient jamais, le journal montre une préparation sans décision. L'API ne peut pas balayer les plans des autres : la base les isole par personne.

Aucun message d'erreur de fournisseur ni de Postgres n'est journalisé avec son texte (règle existante).

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/migrations/versions/0011_analyses.py`, `app/db/tables.py` | créer, modifier | tables, RLS, droits |
| `backend/app/schemas/analyses.py` ; `schemas/{agents,audit}.py` | créer ; modifier | contrat, listes fermées |
| `backend/app/core/llm/costs.py` ; `core/config.py`, `.env.example` | créer ; modifier | coûts, `bounded`, sortie coupée ; réglages `ANALYST_*` |
| `backend/app/agents/blocks/{limits,search,read,write,prompts}.py` | créer | parties réutilisables |
| `backend/app/agents/analyst/{graph,context,prompts}.py` | créer | déroulé |
| `backend/app/agents/{registry,studio}.py`, `backend/langgraph.json` | modifier | enregistrement, plafond de sortie, accord exigé |
| `backend/app/services/document_access.py`, `services/analyses.py` | créer | accès aux documents ; plan, accord, bail, fin |
| `backend/app/services/{search,drive_access,model_gateway}.py` | modifier | liste et passages d'un document ; bornes en paramètres ; prix exigé, usage |
| `backend/app/api/analysis_runs.py`, `api/routes/analyses.py` | créer | flux SSE ; accord, refus, arrêt |
| `backend/app/api/routes/agents.py`, `app/main.py` | modifier | aiguillage, fonction de contrôle du modèle, routeur |
| `frontend/src/lib/{api,agents,errors}.ts` | modifier | miroir, libellés, messages |
| `frontend/src/features/chat/*`, `features/audit/auditFormat.ts` | créer, modifier | écrans, journal |
| `docs/architecture.md`, `docs/conventions.md`, `docs/backend/*`, `docs/frontend/*`, `frontend/CLAUDE.md` | modifier | routes, événements, données ; règle « texte brut » précisée |

La règle « jamais de rendu Markdown » devient : mise en forme permise seulement par `RichText`, vers des éléments React, sans HTML, image ni lien. À faire avec la tâche qui crée `RichText`.

## Stratégie de test

Fichiers dans `backend/tests/api/` sauf mention contraire. Ils rejoignent seuls une partie de `tests/run_parts.py`.

| Critère | Test (fichier::nom) | Type |
|---|---|---|
| AC-1 | `test_analyst_plan.py::test_plan_shows_everything_and_refusal_calls_nothing` ; `PlanCard.test.tsx` | API, UI |
| AC-2 | `test_analyst_runs.py::test_removed_document_never_reaches_the_model` | API |
| AC-3 | `test_analyst_plan.py::test_approval_is_single_use_and_bound_to_the_plan` ; `tests/services/test_analyses.py::test_concurrent_approvals_start_one_analysis` | API, DB |
| AC-4 | `test_analyst_plan.py::test_nothing_matching_gives_no_plan` | API |
| AC-5 | `test_analyst_runs.py::test_only_read_and_readable_passages_are_cited` | API |
| AC-6 | `test_analyst_runs.py::test_long_and_failing_documents_are_reported` | API |
| AC-7 | `RichText.test.tsx` | UI |
| AC-8 | `test_analyst_limits.py::test_each_limit_stops_reading_and_is_named` (paramétré) ; `tests/agents/test_blocks_limits.py::test_cost_never_exceeds_the_maximum` | API, unit |
| AC-9 | `test_analyst_runs.py::test_stop_and_disconnect_end_the_analysis` ; `AnalystConversation.test.tsx` | API, UI |
| AC-10 | `test_analyst_plan.py::test_guest_is_refused_and_logged` ; `::test_second_analysis_is_refused` | API |
| AC-11 | `test_analyst_rights.py::test_foreign_documents_never_reach_model_plan_or_result` | API |
| AC-12 | `test_analyst_rights.py::test_hidden_drive_document_is_undetectable` (interdit, Google muet) | API |
| AC-13 | `test_analyst_rights.py::test_lost_base_is_neither_read_nor_used` (avant l'accord, après lecture, deux bases, Drive) | API |
| AC-14 | `test_analyst_rights.py::test_unusable_model_is_refused_before_any_call` | API |
| AC-15 | `test_analyst_rights.py::test_base_turned_confidential_stops_the_analysis` | API |
| AC-16 | `test_analyst_rights.py::test_obedient_model_cannot_follow_a_document` ; `tests/agents/test_blocks_prompts.py::test_document_texts_stay_in_their_zone` | API, unit |
| AC-17 | `test_analyst_rights.py::test_analysis_of_another_person_looks_missing` | API |
| AC-18 | `tests/db/test_isolation.py::test_new_tables_leak[analyses…]`, `[analysis_documents…]` | DB |
| AC-19 | `test_analyst_logs.py::test_nothing_of_a_document_is_kept` ; `test_analyst_plan.py::test_follow_up_is_understood_and_needs_a_new_plan` | API |
| AC-20 | `test_analyst_logs.py::test_every_outcome_is_logged_without_content` | API |
| AC-21 | `tests/agents/test_blocks_alone.py::test_each_block_refuses_by_itself` (partie × refus) | DB |

**Compléments de sécurité**

- Coût : exemples générés avec textes multi-octets, réflexion, échecs et usage absent ; le compte ne dépasse jamais le maximum.
- AC-12 compare octet pour octet les messages envoyés au modèle et les événements, avec et sans le document.
- AC-19 lit toutes les tables, checkpoints compris, à la recherche de textes reconnaissables.
- AC-20 capture tous les journaux au niveau DEBUG.
- Un test vérifie qu'aucune connexion n'est empruntée pendant un appel au modèle.
- Bail expiré : une nouvelle analyse démarre, et l'ancienne ne peut plus écrire.

**Inventaires à compléter** : `UNSAFE_ROUTES_REVIEWED` (3 routes), `tests/route_requests.py`, `APP_PRIVILEGES`, `COLUMN_PRIVILEGES`, `NEW_TABLE_ACCESS`, `ORG_TABLES` et ses échantillons (`tests/db/conftest.py`), `EXPECTED_TABLES`, `test_registry.py`, `test_agents_access.py`.

**Aide de test** : `FakeModels` gagne des réponses calculées à partir des messages reçus et un usage déclaré, pour simuler un modèle qui demande sans fin et compter son coût.

## Dépendances nouvelles

Aucune, ni backend ni frontend.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Le maximum annoncé fait peur, car il dépasse la dépense probable | Le libellé dit « au plus ». L'estimation pourra être resserrée après des mesures réelles |
| 600 pages ne tiennent pas dans 5 $ avec les modèles les plus chers | Le plan prévient ; les documents les plus utiles sont lus d'abord |
| Un gros dossier est long : plus de 20 appels à la suite | Progression visible, limite de 30 minutes, arrêt à tout moment. Lecture en parallèle possible plus tard |
| La réflexion consomme la sortie et coupe une note ou le résultat | Sortie coupée détectée : second essai pour une lecture, résultat marqué « incomplet » |
| Avec beaucoup de documents, les notes sont courtes (4 Ko chacun pour 20) | Limite connue du modèle, informations les plus utiles d'abord. Qualité non mesurée |
| Plus de 200 fichiers Drive aux droits incertains : la borne exclut des fichiers permis | L'avis fixe prévient. Même limite de principe que la 006 |
| Le temps de réponse de Google varie avec un fichier interdit | Bornes de temps. Même exposition que la 006, non supprimée |
| `routes/agents.py` grossit (1 451 lignes) | Un aiguillage et une fonction ; le reste est dans de nouveaux modules |

## Découpage prévu

| Phase | Contenu | Tâches |
|---|---|---|
| 1. Socle | migration et tests de base ; schémas, audit et miroir TypeScript ; coûts, `bounded` et réglages ; registre et modèles à prix connu | 4 |
| 2. Accès et accord | liste et passages en SQL ; Drive et ses bornes ; plan, abandon et historique ; accord, analyse unique et bail ; fin, arrêt et lecture des documents | 5 |
| 3. Parties | compteur ; chercher ; lire ; rédiger ; refus de chaque partie seule | 5 |
| 4. Agent et routes | prompts et préparation ; graphe d'analyse ; flux de préparation ; flux d'analyse ; refus, arrêt et déconnexion ; limites de bout en bout ; droits et Drive ; confidentialité, injection et journaux | 8 |
| 5. Interface | `RichText` ; `useAnalysis` et client ; `PlanCard` ; progression et résultat | 4 |
| 6. Clôture | documentation ; `check.ps1` complet | 2 |
| **Total** | | **28** |

**Si `tasks.md` dépasse 30** : sortir Drive dans une spec courte (la tâche Drive de la phase 2 et sa part des tests de droits, soit 2 à 3 tâches). D'ici là, l'Analyste exclurait tous les documents Drive et l'avis fixe le dirait. FR-17 et AC-12 seraient déplacés avec l'accord de l'utilisateur.

## Décisions validées le 23 décembre 2026

### Limite d'essais

**Elle n'est pas nommée dans le résultat.** AC-8 demandait de nommer chaque limite atteinte. FR-9, FR-17 et AC-6 interdisent de dire pourquoi un document n'est pas lu. Si « essais » était affiché, son absence révélerait qu'un autre document non lu l'est à cause d'un droit retiré.

**Décision** : résultat « incomplet » et document « non lu », sans nommer les essais. Les cinq autres limites sont nommées. FR-12 et AC-8 sont précisés en ce sens.

### Décision d'architecture

**ADR-0014** : graphe fixe au lieu de deepagents, contrairement à D10. **Accepté.**

### Interprétations

1. Les 30 minutes partent de l'accord : l'attente de la personne ne compte pas.
2. Les 5 $ comprennent la préparation, déjà dépensée quand le plan s'affiche.
3. Un plan expire après une heure.
4. « Abandonné » n'est journalisé qu'au retour de la personne.
5. Un modèle sans prix connu n'est pas proposé.

## ADR créés

[ADR-0014](../../docs/adr/0014-analyste-graphe-fixe-et-accord-en-base.md), accepté : amende D10 de l'ADR-0002.
