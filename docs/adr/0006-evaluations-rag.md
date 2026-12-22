# ADR-0006 : Évaluations du RAG, outillage hors plateforme, base dédiée, résumés versionnés et cadence des modèles

- **Statut** : accepté (2026-12-11, à la relecture du plan de la spec 005, décision de l'utilisateur)
- **Date** : 2026-12-11
- **Spec liée** : specs/005-evaluations-rag
- **Précise** : ADR-0002, section 4 (« Outil d'observabilité ») et les conséquences de D11 (« les tests d'évaluation tournent sur chaque modèle du catalogue »). Ne modifie pas l'ADR-0002, accepté. Interprète la constitution III pour les campagnes d'évaluation, sans l'amender.

## Contexte

La spec 005 mesure la chaîne RAG de la 004 (lecture, découpage, recherche filtrée, réponse, vérification des citations) sur un jeu de référence. Elle mesure aussi le cloisonnement (campagne de fuite) et la résistance aux injections. Elle doit :

- tourner sur le système réel (FR-10) sans rien ajouter à la plateforme (FR-47) ;
- ne jamais toucher les données de l'utilisateur (FR-12) ;
- réutiliser un index déjà construit, sans charger ensemble bge-m3, Docling et le modèle local sur un poste de 16 Gio (FR-40) ;
- payer de vrais modèles seulement à la demande, avec un accord propre à chaque campagne et sous un plafond (FR-37 à FR-39) ;
- garder les résultats comparables d'une spec à l'autre sans versionner de texte (FR-46).

L'ADR-0002 laissait ouvert le choix d'un outil d'observabilité ou d'évaluation (LangSmith, Langfuse, Phoenix…), et prévoyait que les évaluations tournent sur chaque modèle du catalogue. La constitution III interdit les vrais modèles dans les tests, et réserve leur usage à de rares vérifications à la demande.

## Décision

1. **Outillage hors plateforme.** Les évaluations sont un paquet de test, `backend/tests/evaluations/`, lancé par `uv run python -m tests.evaluations <commande>`. Aucune route, aucune table, aucun écran, aucune dépendance de production. Le code de `app/` n'est pas modifié.
2. **Aucun outil d'observabilité en 005** (clôt la section 4 de l'ADR-0002 pour cette spec). Les rapports sont des fichiers produits par l'outil. Une campagne force `LANGSMITH_TRACING=false` et refuse toute connexion sortante autre que la boucle locale et, au niveau 3, les seuls hôtes des fournisseurs évalués. Un outil d'observabilité pourra être proposé par une spec dédiée, avec son propre ADR.
3. **Trois niveaux.** Le niveau 1 (faux modèles, sans réseau, sur `forge_test`) est un test `pytest`, donc dans `check.ps1`. Les niveaux 2 (vrais lecteur et embeddings, aucun modèle de conversation) et 3 (vrais modèles de conversation) **ne sont pas des tests** : `pytest` refuse de les lancer, et aucun marqueur `RUN_*` ne les ouvre.
4. **Lecture de la constitution III pour le niveau 3.** Une campagne de niveau 3 en respecte l'esprit : elle est à la demande, rare (la référence en deux exécutions, puis une campagne à la fin de la 007 et une à la fin de la 008), annoncée (questions, modèles, durée, mémoire, coût), et ne démarre qu'avec un code de confirmation propre à ses paramètres et au jour. Ce code est donné par l'annonce, et l'utilisateur le transmet. Une clé de fournisseur configurée ne vaut jamais accord. Règle de travail, écrite dans `CLAUDE.md` : l'agent ne fournit jamais lui-même ce code. Chaque campagne a un plafond de 5 $ par défaut, vérifié avant chaque appel sur une estimation prudente. La campagne de fuite utilise un modèle factice, car les témoins ne se devinent pas.
5. **Cadence des modèles** (écart avec les conséquences de D11). Tout modèle du catalogue **peut** être évalué. Une campagne porte **par défaut** sur `LLM_MODEL` (Claude, défaut de la plateforme) et sur le modèle local. Gemini et OpenAI ne sont évalués que sur demande explicite. C'est un écart de cadence, pas de capacité, motivé par le coût et par la constitution III.
6. **Base dédiée `forge_eval`.** Elle est créée dans le conteneur Postgres existant par un script idempotent (`infra/postgres/initdb/30-evaluations.sql`) et rejoué par `dev.ps1` et `check.ps1`. Elle a les mêmes rôles, les mêmes migrations et le même RLS forcé que `forge`. Ses URL se déduisent des URL de test, en remplaçant le nom de la base, donc sans nouvelle variable d'environnement. Une garde refuse toute autre base, avant toute connexion. La base est vidée au début et à la fin de chaque campagne. Les originaux vont dans un dossier temporaire, supprimé à la fin.
7. **Réutilisation de l'index par un cache hors de la base.** Les lectures Docling (indexées par le SHA-256 du fichier et l'empreinte du lecteur) et les vecteurs (indexés par l'empreinte du texte et le modèle d'embeddings) sont gardés dans `data/evaluations/cache/`. Le vrai worker les rejoue, par un lecteur et un *embedder* de cache. Le dépôt, le découpage et l'écriture restent réels. La clé d'index couvre le corpus, le lecteur, le découpage et le modèle d'embeddings. Toute modification de l'un d'eux reconstruit ce qui a changé. L'indexation (phase A : enfant Docling et service bge-m3 en processus enfants) se termine avant le premier appel au modèle local (phase B : vecteurs des questions rejoués). Des seuils de mémoire mesurés en 004 bloquent le départ de chaque phase. *Amendé par l'[ADR-0011](0011-juge-de-fidelite-des-evaluations.md) (2026-12-22)* : pour un modèle distant, le service d'embeddings reste allumé en phase B, afin de chercher les questions réécrites (spec 008).
8. **Capture par *callback*.** Ce que le modèle reçoit est capté par un *callback* LangChain posé sur le modèle construit par `get_chat_model()`, dans le processus de la campagne. Rangs et scores viennent d'un appel à `app.services.search.search` (la fonction de l'agent) à l'identité de la personne. Un contrôle de fidélité à chaque question exige que les k premiers résultats soient exactement les passages captés. Rien n'est journalisé.
9. **Résumés versionnés, détails locaux.** Pour les niveaux 2 et 3, le résumé (`summary.json` et `summary.md`, sans aucun texte de passage, de question ni de réponse) est versionné dans `backend/tests/evaluations/reports/`, avec les verdicts humains et le pointeur de référence. Le détail complet reste dans `data/evaluations/`, ignoré par git. Les comparaisons se font à partir des résumés et du registre des versions du jeu (`versions.toml`).

## Alternatives considérées

| Option | Pour | Contre |
|---|---|---|
| Outil d'évaluation ou d'observabilité (LangSmith, Langfuse, Phoenix, Ragas) | tableaux prêts, métriques LLM-juge | dépendance ou service nouveau ; envoi de données hors du poste (FR-48) ; métriques par LLM-juge payantes et non déterministes ; constitution VII |
| Campagnes sur `forge_test` | aucune infrastructure | `check.ps1` vide `forge_test` : une campagne de plusieurs heures et une vérification se détruiraient l'une l'autre en silence |
| Campagnes sur `forge` avec un préfixe ou une organisation dédiée | aucune base de plus | mélange avec les données de l'utilisateur, contraire à FR-12 ; un `TRUNCATE` y serait interdit |
| Conteneur Postgres séparé | isolement total | second conteneur, second port, autre mémoire ; aucun gain sur une base du même conteneur avec une garde de nom |
| Garder l'index dans `forge_eval` d'une campagne à l'autre | aucun cache | contraire à FR-12 (espace vidé à la fin) ; état caché entre campagnes |
| Capture en remplaçant `search.search` dans le processus | simple | ne voit pas ce que le modèle reçoit vraiment (filtrage par la route, construction du prompt) ; gardé comme repli si la propagation des *callbacks* change |
| Instrumenter `app/` (hooks, événements SSE de diagnostic) | durées exactes de chaque étape | modifie la plateforme (FR-47) ; surface d'attaque nouvelle |
| Évaluer tous les modèles du catalogue à chaque campagne (lecture stricte de D11) | couverture complète | coût et durée multipliés ; prix non confirmés pour Gemini et OpenAI, donc plafond non garanti |
| Versionner les détails | rapports autonomes | publierait les passages et les réponses, contraire à FR-46 |

## Conséquences

- **Positives** :
  - aucune surface nouvelle dans la plateforme ;
  - les campagnes ne touchent jamais `forge` ;
  - l'index se réutilise d'une campagne à l'autre, et la mémoire reste dans les limites mesurées ;
  - les comparaisons d'une spec à l'autre se lisent dans git ;
  - le niveau 1 garde le cloisonnement et la résistance aux injections sous contrôle à chaque `check.ps1`.
- **Négatives / dettes** :
  - le code de confirmation ne distingue pas un humain d'un agent : la garantie est procédurale, comme pour `RUN_LIVE=1` ;
  - le plafond n'est tenu qu'à l'erreur d'estimation d'un appel près ;
  - la durée de la recherche de l'agent n'est pas mesurée directement (c'est celle de la recherche de diagnostic) ;
  - le seuil de mémoire du modèle local (3,5 Gio), d'abord déduit, est confirmé par les deux campagnes de la référence (3,88 et 4,13 Gio disponibles, `qwen3:1.7b` chargé à 3,4 Gio) ; il reste propre à ce poste et à ce modèle ;
  - le cache de `data/evaluations/cache/` peut grossir et se vide à la main ;
  - la capture dépend de la propagation des *callbacks* de LangChain, surveillée par le contrôle de fidélité.
- **Ce que ça engage pour la suite** :
  - la 007 (recherche hybride, reranking) et la 008 se mesurent contre la référence enregistrée (`reports/reference.json`, 2026-12-16 : Claude Opus 5.5 et `qwen3:1.7b`) ;
  - la profondeur de diagnostic (50) correspond aux candidats prévus pour le reranking en D9 ;
  - un changement de prompt, de découpage ou de modèle d'embeddings se voit dans la fiche d'identité et dans la clé d'index ;
  - un outil d'observabilité, une évaluation de charge (100 000 passages) ou un LLM-juge demanderont une spec et un ADR dédiés.
