# ADR-0008 : Recherche par les mots exacts : plein texte de Postgres, sans statistique de corpus, fusionné par les rangs

- **Statut** : proposé (2026-12-18, avec le plan de la spec 007 ; à accepter par l'utilisateur à la revue de la 007, au vu de la campagne de niveau 2 qui le confirme ou l'infirme, FR-28)
- **Date** : 2026-12-18
- **Spec liée** : specs/007-recherche-hybride
- **Précise** : ADR-0002, section 4 (ligne « Plein texte Postgres ou vecteurs creux bge-m3 : à trancher par la mesure ») et D9 (point 3 et « Conséquences »). Ne modifie pas l'ADR-0002, accepté. Précise l'ADR-0005 (décision 4, index HNSW) pour la recherche, sans retirer l'index.

## Contexte

La spec 007 ajoute à la recherche par le sens (bge-m3, pgvector) une recherche par les **mots exacts**, fusionnée par les rangs (RRF, D9.3), sous les mêmes droits (D9.5, constitution XI). L'ADR-0002 renvoie à cette spec le choix entre le plein texte de Postgres et les vecteurs creux de bge-m3, « par la mesure ». La décision Q1 de la spec (2026-12-18) demande de construire et de mesurer **un seul** candidat, choisi ici ; l'autre ne serait essayé que dans une spec séparée, si le premier échoue à la règle de SC-3.

Contraintes qui pèsent sur le choix :

1. **FR-13, indépendance du classement.** L'ordre, les scores et le nombre des résultats ne doivent dépendre d'aucun passage que la personne ne peut pas lire, statistiques sur les mots comprises. Une pondération par la rareté d'un mot dans tout l'index (IDF de BM25) ferait du classement d'Eve un canal vers le contenu de Globex ou de la base RH.
2. **FR-3.** Français et anglais, sans casse ni accents, singulier et pluriel, mots vides sans effet ; une référence se retrouve quelle que soit la langue ; un passage qui mêle les deux langues reste trouvable par les mots de chacune.
3. **FR-4.** La question est du texte, jamais une expression d'un langage de requête.
4. **FR-17, FR-18.** Aucun service tiers, aucun modèle chargé dans l'API ni dans le worker ; le rattrapage ne relit aucun original et n'appelle pas Google.
5. **Constitution VII.** Pas de dépendance ni de service nouveau sans nécessité. L'image Postgres du projet (`pgvector/pgvector:0.8.7-pg18-trixie`) contient les extensions de `contrib`, dont `unaccent`, extension « trusted » que le propriétaire de la base peut créer (vérifié le 2026-12-18 dans le conteneur : `pg_available_extension_versions.trusted = t`).

Faits vérifiés le 2026-12-18 dans le conteneur Postgres 18.7 du projet, dans une transaction annulée :

- `ts_rank(tsvector, tsquery, integer)`, `to_tsvector(regconfig, text)`, `array_to_tsvector`, `tsvector_to_array` et `ts_match_vq` (`@@`) sont déclarées **IMMUTABLE** dans `pg_proc` : par définition, elles ne lisent aucune table, donc aucune statistique d'autres lignes.
- L'analyseur par défaut découpe « CTR-2024-118 » en `CTR`, `-2024`, `-118` : sans traitement, une référence n'est jamais un mot entier.
- Un dictionnaire `simple` avec `ACCEPT = false` et la liste `french` (ou `english`) écarte les mots vides et passe les autres au dictionnaire suivant : deux configurations peuvent écarter l'**union** des mots vides français et anglais sans fichier ajouté au serveur.

## Décision

1. **Moyen retenu : le plein texte de Postgres**, dans la même requête que la recherche par le sens, sur le même ensemble de passages admissibles (FR-11).
2. **Représentation d'un passage** : une colonne `chunks.search_vector tsvector`, calculée par une fonction SQL unique, `app_search_vector(nom_du_document, chemin_des_titres, texte)` : le nom du document sans son extension, le chemin des titres de section et le texte du passage (FR-5), normalisés par **deux** configurations, `forge_fr` et `forge_en` (mots vides français **et** anglais écartés, `unaccent`, puis racinisation Snowball française ou anglaise), concaténées ; plus chaque référence entière (suite de lettres et chiffres reliés par `-`, `/`, `.` ou `_`), en minuscules et sans accents, comme un mot ; les séparateurs entre lettres et chiffres sont lus comme des espaces, pour que « CTR-2024-118 » donne aussi `ctr`, `2024` et `118`. Index GIN. Aucune détection de langue : les deux configurations s'appliquent à tout passage et à toute question.
3. **Représentation d'une question** : `app_search_query(question)` passe la question par la **même** fonction, puis réunit ses mots normalisés par un OU. La question n'est jamais lue comme une syntaxe de requête ; seuls des mots produits par Postgres (lettres, chiffres et `-/._`) entrent dans la requête. Une question sans mot utile donne une requête vide, donc le classement par le sens seul (FR-4, FR-7).
4. **Classement par les mots** : `ts_rank(search_vector, requête, 1)`, fonction IMMUTABLE d'un seul passage et de la question (fréquence des mots de la question dans le passage, divisée par 1 + log de la longueur **de ce passage**). Aucune statistique de corpus : ni rareté, ni longueur moyenne.
5. **Fusion** : RRF, `1 / (60 + rang)` dans chaque classement, poids égaux, 50 premiers de chaque classement, rangs ex æquo partagés (`rank()`) ; à score égal, le meilleur rang par les mots, puis la proximité par le sens, puis l'identifiant du passage. Ces réglages sont fixés **a priori** (valeurs usuelles de la littérature), jamais ajustés sur la partie de contrôle, et figurent dans la fiche d'identité des rapports d'évaluation.
6. **Recherche par le sens exacte** : son classement n'utilise pas l'index HNSW (graphe approché, construit sur les passages de **toutes** les organisations, dont le parcours pourrait dépendre de passages illisibles) ; il calcule la distance de chaque passage admissible. À l'échelle mesurée par la 004, Postgres choisissait déjà ce balayage exact (30 à 35 ms pour ≈ 5 400 passages). L'index reste en place, inutilisé par la recherche.
7. **Rattrapage** des passages déjà indexés par le worker (`forge_worker`), organisation par organisation, par lots, à partir d'une table d'état `search_backfill` sous RLS forcé et d'une fonction `SECURITY DEFINER` en lecture seule, `app_search_backfill_status()`, possédée par `forge_dispatcher` (identifiants et compteurs seulement). La colonne ne reçoit plus jamais de valeur nulle après la migration (contrainte `CHECK … NOT VALID`).

## Alternatives considérées

| Option | Pour | Contre |
|---|---|---|
| **Vecteurs creux de bge-m3** (poids lexicaux du modèle) | multilingues par construction ; aucun IDF de corpus (poids calculés par le modèle sur le seul texte), donc compatibles avec FR-13 | repasser **tous** les passages dans bge-m3 (rattrapage de plusieurs dizaines de minutes à des heures sur le poste, service d'embeddings chargé), changer son protocole (sortie creuse), ajouter `FlagEmbedding` ou une tête maison, un type `sparsevec` et son index ; les vecteurs de la question passent aussi par le service ; décision Q1 : spec séparée seulement si le plein texte échoue |
| BM25 en extension (`pg_search` de ParadeDB, VectorChord-bm25, `pg_textsearch`) | classement BM25 de référence | absentes de l'image, création réservée au superutilisateur, non garanties sur Cloud SQL (010) ; l'IDF et la longueur moyenne se calculent sur tout l'index, contraire à FR-13, sauf à les recalculer par question sur les passages admissibles |
| BM25 « maison » avec IDF calculé par question sur les passages admissibles | pondération par la rareté sans fuite | une agrégation sur tous les passages lisibles de la personne à chaque question ; plus de code, de coût et de risque ; gain incertain à mesurer, alors que les questions visées (références, noms propres) sont déjà rares par nature |
| Détection de la langue de chaque passage (D9, « Conséquences ») | une seule racinisation par passage | dépendance de plus (`lingua`, `langdetect`) ; échoue sur les passages mixtes et courts (FR-3, AC-4) ; la question devrait aussi être classée ; les deux configurations concaténées couvrent les deux langues sans rien deviner |
| Configuration unique `simple` + `unaccent` (sans racinisation) | la plus simple | « contrats » ne retrouve plus « contrat » (FR-3) |
| Fichier de mots vides commun déposé dans le serveur | une seule configuration | fichier à ajouter à l'image et au futur Cloud SQL, qui l'interdit ; les dictionnaires `simple` en chaîne donnent le même effet sans fichier |
| `pg_trgm` (trigrammes) | tolère les fautes de frappe | hors périmètre (spec, « Hors périmètre ») ; ni racinisation ni mots vides ; bruit sur les références voisines (« CTR-2024-119 ») |
| Fusion par les scores (combinaison linéaire) | un poids réglable | échelles sans rapport (spec, encadré 2) ; un passage bourré de mots pourrait dépasser la première place |
| `websearch_to_tsquery` ou `to_tsquery` sur la question | requêtes riches | interprètent guillemets, `-`, `or`, `&`, `|`, `!` : contraire à FR-4 |
| Recherche par le sens par HNSW, comme aujourd'hui | rapide à grande échelle | approchée : son résultat dépend d'un graphe qui contient les passages des autres organisations et des bases illisibles, ce que FR-13 interdit ; à rouvrir avec la mesure, au-delà de ≈ 100 000 passages par organisation |
| Rattrapage dans la migration, en une transaction | aucun code dans le worker | verrouille `chunks` pendant tout le calcul (recherches bloquées), ne reprend pas en cours, aucun état visible : contraire à FR-19 et FR-20 |
| Rattrapage sans table d'état, la fonction transverse lisant `chunks` | une table de moins | `forge_dispatcher` lirait les mots des passages de toutes les organisations ; la table d'état ne contient que des identifiants et des compteurs |

## Conséquences

- **Plus facile** : aucune dépendance Python ni service nouveau ; `unaccent` vient de `contrib`, déjà dans l'image ; tout se teste sans réseau avec `FakeEmbedder` ; la sécurité de la 004 et de la 006 s'applique à la recherche par les mots sans copie des droits ; un passage supprimé emporte ses mots (même ligne) ; FR-13 se démontre sur des fonctions que Postgres déclare immuables.
- **Plus difficile** : deux configurations de recherche, deux dictionnaires et deux fonctions SQL à maintenir dans les migrations ; un `tsvector` par passage (de l'ordre de 2 à 4 Kio, à mesurer) et un index GIN ; la recherche par le sens devient un balayage exact, linéaire en nombre de passages lisibles par la personne ; une table d'état et une fonction `SECURITY DEFINER` de plus (liste blanche) ; un renommage d'un document Drive réécrit les mots de ses passages.
- **À surveiller** :
  - la mesure de niveau 2 (SC-3) confirme ou infirme ce choix ; en cas d'échec, l'utilisateur décide de garder ou de retirer la recherche hybride, et les vecteurs creux ne sont essayés que dans une spec séparée ;
  - la racinisation croisée (un mot français racinisé par la configuration anglaise et inversement) peut créer de faux rapprochements ; la catégorie « interlangue » (Q034) et les questions perdues le diront ;
  - la durée de la recherche (cible indicative : médiane sous 1 s à 20 000 passages) ; au-delà, partitionner l'index par organisation ou revenir à un index approché filtré, avec un nouvel ADR ;
  - une montée de version de Postgres qui changerait la racinisation Snowball ou `unaccent` change les mots indexés : la version de la normalisation (`forge-fts-v1`) figure dans la fiche d'identité des rapports ; une telle montée demande une nouvelle version et un nouveau rattrapage ;
  - la contrainte `CHECK (search_vector IS NOT NULL) NOT VALID` pourra être validée, puis la colonne passée `NOT NULL`, par une migration ultérieure, une fois le rattrapage terminé partout.
