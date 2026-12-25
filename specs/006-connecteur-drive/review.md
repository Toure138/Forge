# Revue : spec 006

Date : 2026-12-25 · Code relu : `2fb4860` (branche `feat/006-cloture`) · Résultat `check.ps1` : **vert** sur `13e8bb7`, non relancé (voir ci-dessous) · Verdict : **CHANGEMENTS REQUIS**

Première revue de cette spec, codée du 16 au 18 décembre 2026. Elle juge le code d'aujourd'hui, chemins ajoutés par les specs 007 à 020 compris.

**En bref**

- **Aucune fuite trouvée** : chaque chemin lu applique les droits de la base, puis le filtre SQL des droits copiés, puis la vérification en direct avec le jeton de la personne qui lit.
- **Une correction est exigée** (problème I1) : quand une personne retire l'accès de Forge dans son compte Google, Forge peut mettre jusqu'à environ 55 minutes à le voir. Pendant ce temps ses documents Drive disparaissent sans explication, et sa connexion reste affichée « connectée ». Le défaut va dans le sens sûr, mais AC-7 n'est pas tenu.
- **Un second point est à corriger avant tout usage réel** (I2) : certains refus de quota de Google seraient pris pour une perte d'accès au dossier.
- **AC-74 n'est pas prouvé** : le connecteur n'a jamais parlé au vrai Google. L'utilisateur a accepté de clore sans cet essai (2026-12-25, Q10, FR-69) ; ce n'est pas la cause du verdict.

## Ce qui a été vérifié, et comment

| Vérification | Résultat |
|---|---|
| `check.ps1` complet | **Non relancé**, sur consigne. Vert le 2026-12-25 sur `13e8bb7` d'après le Journal de la 019 : serveur 5 236 tests réussis et 55 ignorés, interface 1 022, ruff, mypy, lint et typecheck verts. `git log 13e8bb7..HEAD -- backend frontend scripts` est vide : c'est bien le code relu. |
| 163 tests sans base, lancés pendant la revue | Verts : client, OAuth, transport, journal et schémas Drive, téléchargement, annotations OOXML, chemin unique du modèle |
| Deux scripts d'essai hors dépôt | Avec le vrai service de connexion et de faux Google et Drive : ils reproduisent I1 en entier ; pour I2, le classement des réponses de Google ; pour M1, la date du cache |
| Lecture du code et des tests | Code Drive, chemins de lecture, migrations, écrans. Corps des tests lu pour les critères sensibles ; pour les autres, jugement d'après la table de couverture de `tasks.md` |
| Non exécuté | Tests avec base, tests d'interface, gardes « vues rouges », tests `models` et `live`, campagnes de niveau 2 et 3, vrai Google |

Les cases de `tasks.md` sont toutes cochées.

## Critères d'acceptation

« Lu » : le corps du test principal a été lu. « Table » : test désigné par la table de couverture, corps non lu ou lu en partie.

| AC | Test | Statut | Note |
|---|---|---|---|
| AC-1, 3, 4, 5, 6, 8 (connexion) | `test_drive_connection.py`, `test_drive_oauth.py` | ✅ | Table, plus lecture du code : PKCE, `state`, `nonce`, même compte Google exigé, scope vérifié, révocation en cas de refus |
| AC-2 (jeton chiffré) | `test_drive_tokens.py::test_refresh_token_is_never_stored_in_clear` | ✅ | Lu. Très probant : lit toutes les tables sous chaque contexte, prouve qu'aucune ligne n'a été manquée, lit aussi les fichiers |
| **AC-7** (accès retiré chez Google) | `test_refused_refresh_token_marks_reconnect_required`, `test_renewal_restores_drive_passages_and_keeps_mounts` | ⚠️ | Lu. Le test crée une application neuve à chaque question, donc sans jeton en mémoire. Il ne voit pas le cas normal : voir **I1** |
| AC-9, 55 (vie privée de la connexion) | `test_drive_privacy.py` | ✅ | AC-9 lu : compare les vues avant et après la connexion |
| AC-10 à 13, 15 à 17 (branchements) | `test_drive_mounts.py`, `test_drive_documents.py`, `test_kb_admin.py` | ✅ | Table |
| AC-14 (débranchement) | `test_unmount_deletes_documents_really_and_writes_nothing_to_drive` | ✅ | Lu. Documents, passages, travaux et éléments vérifiés en base ; aucune requête à Drive |
| AC-18 (suspension, purge) | `test_drive_suspension.py` | ✅ | Suspension et purge lues : chaque cause, purge à 30 jours, intersection maintenue pendant la suspension |
| AC-19, 23 à 25, 27, 29 (synchronisation) | `test_drive_sync.py`, `test_drive_schedule.py`, `test_drive_mounts.py` | ✅ | Table |
| AC-20, 21, 22 (reprise, suivi, remplacement) | `test_drive_sync.py`, `test_drive_content.py` | ✅ | Lus. Arrêt brutal à trois moments ; jamais deux versions mélangées |
| **AC-26** (quota, panne) | `test_quota_and_outage_delay_without_loss` | ⚠️ | Lu. Le faux Drive ne connaît que 429 et `userRateLimitExceeded` : voir **I2** |
| AC-28 (cloisonnement du worker) | `test_isolation.py::test_worker_drive_writes_cannot_reach_other_org`, `test_reading_a_drive_file_opens_no_connection` | ✅ | Lus. Refus par le RLS et par les clés étrangères composées |
| AC-30 (fichiers refusés) | `test_refused_files_are_ignored_with_reason` | ✅ | Lu. Le téléchargement interdit par le propriétaire n'est pas prévu : voir M4 |
| AC-31, 32, 34 (fichiers natifs, raccourcis) | `test_drive_content.py`, `test_ooxml_annotations.py`, `test_drive_sync.py` | ✅ | Structure scriptée à ce niveau, complétée par AC-33 |
| AC-33 (local) | `tests/models/test_drive_exports.py` | ✅ | Réussi le 2026-12-17 d'après le Journal, non rejoué |
| AC-35, 36, 38 à 41, 43 à 47, 50 (intersection) | `test_drive_intersection.py` | ✅ | Lu. Le cœur de la spec, probant : filtre avant Google et avant le modèle, jeton du seul lecteur, doute exclu |
| AC-37, 42 (délai de cinq minutes) | `test_revoked_share_applies_within_five_minutes`, `test_access_cache_is_per_person_and_five_minutes` | ✅ | Lus. Réserve : le délai réel dépasse un peu cinq minutes, voir M1 |
| AC-48 (aucune copie, lien Drive) | `test_no_copy_of_drive_files_remains`, `test_open_in_drive_after_live_check`, `drive.test.ts` | ✅ | Premier test lu |
| AC-49 (liste des fichiers) | `test_drive_file_list_obeys_intersection` | ✅ | Réserve : la pagination laisse compter des fichiers cachés, voir M2 |
| AC-51, 52 (confidentialité, injection) | `test_rag_confidentiality.py`, `test_external_injection_changes_nothing` | ✅ | L'agent `rag` n'a aucun outil |
| AC-53, 54 (organisations) | `test_isolation.py`, `test_cross_org_ids.py` | ✅ | `test_personal_tables_are_private` lu ; RLS forcé dans les migrations 0006, 0007 et 0015 |
| AC-56, 57 (permissions) | `test_permission_matrix.py`, `test_kb_permission_matrix.py`, `test_route_protection.py` | ✅ | Table |
| AC-58 à 60 (audit, journaux, usage) | `test_drive_audit.py`, `test_drive_logs.py`, `test_model_usage_log.py` | ✅ | AC-59 et AC-60 lus |
| AC-61 à 65 (interface) | Tests de `features/drive`, `knowledge-bases`, `chat`, `lib` | ✅ | Table. Aucun `dangerouslySetInnerHTML` |
| AC-66 à 69 (campagnes) | `ev/test_campaign*.py`, `ev/test_dataset.py`, `ev/test_reports.py` | ✅ | AC-67 lu : retirer l'une ou l'autre protection fait échouer la campagne |
| AC-70 (local) | `test_level2_drive_leak_campaign_found_no_witness` | ✅ | Lu. Rapport du 2026-12-18 : 223 couples dont 96 Drive, aucun témoin trouvé ; non rejoué |
| AC-71 à 73 (environnement) | `test_no_network.py`, `test_corpus_inventory.py`, `test_config.py` | ✅ | Table |
| **AC-74** (vrai Google) | `tests/live/test_drive_live.py` | ❌ | Jamais lancé. Accepté par l'utilisateur ; voir la section suivante |

### Chemins ajoutés après la spec 006

| Chemin | Protection constatée |
|---|---|
| Agents configurés, partages, Invités | Mêmes filtres SQL et même vérification ; un Invité ne reçoit jamais de passage Drive, même s'il a une connexion (`test_guest_never_gets_drive_even_connected`) |
| Analyste | Droits relus à chaque lecture par `document_access.py` ; document caché indétectable (`test_hidden_drive_document_is_undetectable`) |
| Workflows et leur partage | Droits de la personne qui lance, jamais ceux du propriétaire (`test_excluded_drive_document_changes_nothing`, `test_drive_document_of_the_owner_changes_nothing`) |
| Recherche hybride | Les deux branches, sens et mots exacts, partagent les mêmes filtres (`search.py`, `test_hybrid_drive.py`) |

## Ce qui repose sur des faits Google non vérifiés (AC-74)

**Le seul fait dont l'erreur ferait fuir un contenu.** La vérification en direct lit seulement des métadonnées (`files.get`, champs `id,trashed`). Elle suppose que « Google répond 200 » veut dire « la personne peut ouvrir le contenu ». Si Google montre à quelqu'un la fiche d'un fichier dont il ne peut pas lire le contenu, par exemple dans un dossier à accès limité, Forge pourrait lui donner des passages. Il faudrait aussi que les droits copiés l'incluent ou soient incertains. Je n'ai pas pu vérifier ce comportement. L'ADR-0007 affirme que toute hypothèse fausse mène à un refus : c'est inexact pour celle-ci.

**Ce qui pourrait casser au premier usage réel, sans fuite :**

- API Drive non activée dans le projet Google : l'utilisateur lirait « dossier introuvable », sans trace technique (I2).
- Connexions à renouveler tous les 7 jours, tant que l'application est en mode test.
- Téléchargement redirigé vers `googleusercontent.com` : cet hôte n'est pas autorisé, la lecture échouerait.
- Adresses Gmail équivalentes ou modifiées : une personne qui a le droit pourrait être écartée.
- Anciens fichiers partagés par lien avec une clé de ressource : réponse 404, donc exclus.
- Non éprouvés aussi : retour OAuth sur `localhost`, champ `scope` renvoyé, remise du jeton de rafraîchissement, effet immédiat d'une révocation, suivi des changements, absence du champ `permissions` pour un simple lecteur, exports Office (toutes les feuilles, commentaires), Drive partagés et « Ordinateurs », lien « Ouvrir dans Drive ».

**À savoir, voulu par FR-37 :** un fichier ouvert à « toute personne disposant du lien » devient trouvable par tout membre de la base qui a connecté son Drive.

## Constitution

- **X, XI, XII (organisations, droits, données)** : respectées dans le code lu. RLS forcé sur toutes les tables Drive, permissions déclarées par route, contenu traité comme une donnée. M2 est une petite entorse à « rien ne le révèle ».
- **Vrai LLM en test, `get_chat_model()`, secrets, dépendances** : aucun écart. Jetons de rafraîchissement chiffrés et liés à la personne ; jetons d'accès en mémoire seulement ; journal Drive à champs fermés.
- **Un seul module parle à Google Drive** : respecté. Seul `app/auth/google.py` nomme aussi un hôte Google, pour l'identité.
- **Gouvernance** : l'ADR-0007 est toujours « proposé » ; il devait être accepté au plus tard à cette revue.

## Problèmes

### Bloquant

Aucun problème de fuite ou de perte de données. I1 suffit à refuser la clôture, car un critère d'acceptation n'est pas tenu.

### Important

**I1. Accès retiré chez Google : non détecté pendant jusqu'à environ 55 minutes.**
`backend/app/services/drive_access.py:230-241` et `:259-290`, `backend/app/drive/client.py:158-171`.

- *Scénario reproduit* : à 10 h 00, Eve interroge la base et obtient ses passages Drive. Elle retire l'accès de Forge dans son compte Google. À 10 h 06 et à 10 h 50, tous ses documents Drive sont exclus, sans avis, et sa connexion est toujours « connectée ». L'avis « connexion à renouveler » n'arrive qu'à 10 h 56.
- *Cause* : la réponse 401 est classée `error` et le jeton refusé reste en mémoire jusqu'à son expiration. La valeur `reconnect_required` existe dans `AccessDecision` mais n'est jamais rendue. La liste des dossiers (`drive_connections.py:548-572`) et le worker (`drive_sync.py:979-983`) traitent, eux, ce cas.
- *Aggravant* : « Mon Drive » ne propose pas de reconnecter tant que l'état est « connecté ».
- *Contraire à* : FR-8, FR-43, AC-7 et au plan.

**I2. Certains refus de quota ou de configuration sont pris pour une perte d'accès.**
`backend/app/drive/client.py:63`, `:145-155`, `:174-179` ; `backend/app/services/drive_connections.py:323-328` ; `backend/app/ingestion/drive_sync.py:977`.

- *Constaté* : les refus 403 `dailyLimitExceeded` et `accessNotConfigured` sont classés comme un refus d'accès, sans ligne de journal.
- *Scénario, par lecture* : le quota journalier est atteint pendant la nuit. Les branchements passent à « suspendu : le titulaire a perdu l'accès » au lieu de « retardé », contre FR-28. Une question posée au même moment met en cache des refus pendant cinq minutes.
- *Limite* : aucune suppression immédiate. Le contrôle quotidien rétablit le branchement ; la purge n'arrive qu'après 30 jours.
- *Incertitude* : les raisons exactes envoyées par le vrai Google ne sont pas vérifiées.

### Mineur

- **M1. Délai de cinq minutes dépassé** (`drive_access.py:295`) : le cache est daté de la fin du lot, pas de chaque réponse. Dépassement possible : 3 s pour une question, 20 s pour l'Analyste ou un workflow. Le réglage `drive_access_cache_seconds` (`core/config.py:181`) n'a pas de plafond, donc une configuration peut dépasser FR-45.
- **M2. Fichiers cachés dénombrables** (`services/drive_mounts.py:510-547`) : en demandant la liste avec `limit=1`, une personne voit avancer `next_offset` sur des fichiers au partage incertain qu'elle ne peut pas ouvrir. Elle en déduit leur nombre et leur place alphabétique, jamais leur nom.
- **M3. Attente hors budget** (`drive_access.py:146-170`, `:400-428`) : l'obtention du jeton n'entre pas dans les 3 s prévues. Si Google est lent, une question peut attendre jusqu'à 20 s par appel. `DocumentAccess` borne déjà ce cas.
- **M4. Téléchargement interdit par le propriétaire** (`ingestion/worker.py:588`) : après plusieurs essais, le document est « en erreur : erreur interne », au lieu d'être ignoré avec une raison claire.
- **M5. Vérifications jamais purgées** : `drive_access_checks` garde ses lignes jusqu'à la déconnexion de la personne, et au-delà pour les organisations qu'elle a quittées. Aucun nom, mais des identifiants de fichiers.
- **M6. Tests de sécurité absents de `SECURITY`** (`backend/tests/run_parts.py:40`) : `api/test_drive_connection.py`, `test_drive_documents.py`, `test_drive_audit.py`, `test_hybrid_drive.py`, `services/test_drive_tokens.py`, `ingestion/test_drive_suspension.py`. Ils tournent dans `check.ps1`, mais pas dans le lot de sécurité.
- **M7. Documents** : `docs/architecture.md:398` oublie les agents configurés et les workflows parmi les lecteurs de documents Drive ; dans le Journal, les chiffres de fin des phases 3 et 5 sont ceux des phases 2 et 4.

## Recommandations

**Tâches correctives à ajouter à `tasks.md`**

1. **T077 (exigée pour la clôture, I1)** : sur un 401 pendant une vérification en direct, oublier le jeton et le renouveler une fois. Si Google refuse, marquer la connexion à renouveler et afficher l'avis dès cette question. Couvrir aussi `DocumentAccess` et `FileAccess`. Test : **un même client**, une question réussie, l'accès retiré, cache expiré, puis une seconde question.
2. **T078 (avant tout usage réel, I2)** : traiter comme refus d'accès une liste fermée de raisons 403 ; toute autre raison devient une panne, journalisée et retardée. L'exclusion du passage reste la règle dans tous les cas. Ajouter ces réponses au faux Drive.
3. **T079 (mineurs)** : M1, M2 et M6 d'abord, car courts et liés aux droits ; puis M3, M4, M5 et M7.

**Avant le premier usage avec de vrais documents**

- Faire l'essai AC-74, et y ajouter un cas : un fichier dont la personne voit la fiche sans pouvoir ouvrir le contenu. S'il répond 200, demander aussi à Google le droit de lecture du contenu avant d'autoriser.
- Corriger l'affirmation de l'ADR-0007 sur les hypothèses fausses, puis le faire accepter par l'utilisateur.

**Statut** : `spec.md` est à `review`. Il devrait repasser à `in-progress` jusqu'à T077, puis à `done` après un `check.ps1` complet et vert sur le code corrigé. Selon la consigne de cette revue, seul ce fichier a été écrit : ni `spec.md` ni `tasks.md` n'ont été modifiés.
