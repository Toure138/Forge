# Plan technique : spec 006 — Connecteur Google Drive : connexion par utilisateur, dossiers branchés, synchronisation incrémentale et intersection des droits

> Le comment. Écrit le 2026-12-16 après validation de `spec.md` (décisions Q1 à Q10 du 2026-12-16, aucun marqueur). Décisions structurantes : [ADR-0002](../../docs/adr/0002-architecture-rag-multi-organisations.md) (D2, D3, D4, D6, D7, D13, D15), [ADR-0003](../../docs/adr/0003-persistance-et-contexte-de-securite.md), [ADR-0005](../../docs/adr/0005-ingestion-stockage-et-conversations.md), [ADR-0006](../../docs/adr/0006-evaluations-rag.md), tous acceptés, et le nouvel [ADR-0007](../../docs/adr/0007-connecteur-drive-scope-exports-lien.md), **proposé** avec ce plan.
>
> Branche `feat/006-connecteur-drive`. **Rien n'a été installé, aucune action Google réelle n'a été faite.** Les faits Google sont classés en deux groupes (section « Faits Google ») : trois faits vérifiés le 2026-12-16, et des faits non vérifiés en ligne, dont le code ne dépend que par un refus par défaut, et que le test live AC-74 confirme.

## Résumé de l'approche

Un paquet `app/drive/` parle à Google avec `httpx`, déjà présent : autorisation OAuth (code + PKCE, scope `drive.readonly`, accès hors ligne) et API Drive v3. Le jeton de rafraîchissement est chiffré par Fernet (`cryptography`, clé dans `.env`) dans une table **personnelle** (RLS forcé par utilisateur, sans `organization_id`, ADR-0007). Un branchement (`drive_mounts`) porte son horaire et son bail ; le worker le réserve par une fonction `SECURITY DEFINER`, liste le dossier puis suit le journal des changements de Drive, et tient un miroir du dossier (`drive_items` : arborescence, empreinte du contenu, droits copiés, raison d'un fichier ignoré). Le contenu passe par la file `ingestion_jobs` de la 004 : téléchargement ou export dans le transit, mêmes contrôles, retrait des commentaires et suggestions dans l'enfant de lecture, remplacement d'un bloc, aucune copie gardée. La recherche applique le **pré-filtre dans le SQL** (droits copiés), puis une **vérification en direct** avec le jeton de la personne qui lit, mise en cache 5 minutes dans une table sous RLS, bornée à 20 fichiers et 3 secondes, avec remplacement des passages exclus. L'agent `rag` est inchangé (aucun outil, même prompt) : l'intersection vit dans la recherche que la route lui donne. Les évaluations de la 005 reçoivent un faux Drive et dix situations de fuite.

## Décisions techniques (pourquoi, et ce qu'on écarte)

Ce tableau sert de carte. P1, P2, P3 (en partie), P4, P9 (formats) et P13 sont repris dans l'ADR-0007.

| # | Sujet | Choix | Pourquoi | Écarté (en bref) |
|---|---|---|---|---|
| P1 | Client Google | Code maison sur `httpx.AsyncClient` (injecté, comme `app/auth/google.py`) : OAuth et API Drive v3 en REST. Seuls `app/drive/` et `app/auth/google.py` appellent des hôtes Google (test AST). Côté worker, un transport `httpx` refuse tout hôte hors d'une liste fermée (`oauth2.googleapis.com`, `www.googleapis.com`, `accounts.google.com`, et `*.googleusercontent.com` seulement si le test live montre une redirection de téléchargement) et ne suit pas les redirections hors de cette liste. | Constitution VII : `httpx` est déjà une dépendance directe, les tests le simulent déjà par `httpx.MockTransport` (faux Google de la 001). Une dizaine d'appels REST bien délimités. FR-23 : « seulement à Google ». | `google-api-python-client` + `google-auth` + `google-auth-httplib2` : synchrone, client construit depuis un document de découverte, `httplib2`, plusieurs dépendances, et une simulation de test plus lourde. `aiogoogle` : peu maintenu, une dépendance pour du REST simple. `Authlib` : déjà écarté par l'ADR-0003. |
| P2 | Autorisation Drive | Flux **séparé** de la connexion à Forge, même client OAuth (D2 : une seule identité) : `scope="openid email https://www.googleapis.com/auth/drive.readonly"`, `access_type=offline`, `prompt=consent`, `login_hint=<email Forge>`, PKCE S256, `state`, `nonce`. La demande en cours est liée à la **session** (hachage du jeton de session) et à l'utilisateur, à usage unique, 10 minutes. Au retour : jeton d'identité validé avec la même fonction que la connexion (extraite de `GoogleOIDCProvider`), `sub` égal à `users.google_sub` (FR-3), `scope` accordé contenant `drive.readonly` (FR-4), `refresh_token` présent. Sinon : rien n'est gardé, et le jeton reçu est révoqué. | FR-1 à FR-4, AC-1, AC-3, AC-4. `prompt=consent` force la remise d'un jeton de rafraîchissement à chaque renouvellement (fait non vérifié, voir U2 ; sans lui, refus). La connexion à Forge garde son `SCOPE` (`test_authorization_request_asks_only_basic_identity` inchangé). | Ajouter Drive à la connexion à Forge : contraire à FR-1 (tout le monde ne veut pas Drive). Autorisation incrémentale (`include_granted_scopes=true`) : le scope accordé dépendrait d'un état antérieur chez Google, AC-1 serait moins net. |
| P3 | Jetons | Jeton de rafraîchissement chiffré par **Fernet** (`cryptography.fernet`, AES-128-CBC + HMAC-SHA256), clé `DRIVE_TOKEN_ENCRYPTION_KEY` dans `.env` (D4, D14). Le texte chiffré contient `{"u": user_id, "t": refresh_token}` : un chiffré recopié sur la ligne d'un autre utilisateur est refusé au déchiffrement. Les jetons d'accès (≈ 1 h) ne sont **jamais** écrits : cache en mémoire du processus, indexé par l'identifiant de génération de la connexion (`connection_id`), relu contre la base à chaque usage. Clé absente ou invalide : Drive indisponible (FR-6). Chiffré illisible (clé changée) : connexion « à renouveler ». | FR-5, FR-6, AC-2, AC-8. Une copie de la base seule ne donne rien. Une déconnexion change ou détruit `connection_id` : aucun jeton d'accès en mémoire, dans l'API comme dans le worker, ne sert ensuite. | AES-GCM écrit à la main : plus de code pour le même besoin ; Fernet est cité par D4. Rotation (`MultiFernet`), service de clés du cloud : 010 (spec, Hors périmètre). `keyring` du système : non portable vers le déploiement. |
| P4 | Connexion Drive = donnée personnelle | Tables `drive_connections` et `drive_authorization_requests` **sans** `organization_id`, RLS **forcé par utilisateur** (`user_id = app_current_user()`) pour `forge_app`. `forge_worker` ne lit (et ne peut passer « à renouveler ») que la connexion d'un **titulaire d'un branchement de l'organisation en contexte** (politique avec sous-requête sur `drive_mounts`, elle-même sous RLS). | FR-7, FR-54, constitution X et XI. Voir « Isolation de la connexion Drive » : la base elle-même empêche la requête d'Eve de lire le jeton de Carole. | Une ligne par (utilisateur, organisation) : deux autorisations Google pour la même personne, ou une copie du jeton par organisation ; FR-7 dit « appartient à l'utilisateur, pas à une organisation ». Table globale sans RLS (comme `sessions`) : une seule barrière, celle du code. |
| P5 | Branchements, horaire, bail | `drive_mounts` porte l'horaire (`next_sync_at`, `sync_requested_at`) et le bail (`sync_lease_token`, `sync_lease_expires_at`). Le worker réserve par **une** nouvelle fonction `SECURITY DEFINER`, `app_claim_drive_mount(p_now, p_lease_seconds)`, possédée par `forge_dispatcher`, qui ne rend que des identifiants et le motif (`sync` ou `purge`). `next_sync_at` = prochaine heure `DRIVE_SYNC_HOUR` à `DRIVE_SYNC_TIMEZONE` (Europe/Paris, `zoneinfo`) + un décalage fixe par branchement (empreinte de son identifiant modulo `DRIVE_SYNC_SPREAD_MINUTES`). | FR-18, FR-26, FR-27, AC-23, AC-24. Une seule ligne par branchement : « au plus une synchronisation en attente » et « une seule fois après plusieurs jours manqués » sont vrais par construction. L'horloge injectée date tout. | Une table de tâches de synchronisation à part : une ligne de plus à dédoublonner. Un planificateur externe (cron, Cloud Scheduler) : 010. Lire `drive_mounts` de toutes les organisations sans fonction dédiée : contraire à la constitution X. |
| P6 | Miroir du dossier | `drive_items` : une ligne par dossier et par fichier du périmètre (identifiant Drive, parent, profondeur, nom, chemin, type, version distante, empreinte du contenu indexé, droits copiés, raison d'un fichier ignoré). Un document Drive pointe vers son élément (`documents.drive_item_id`, unique). | FR-20, FR-22, FR-25, FR-29, FR-33, FR-36, FR-61. `UNIQUE (mount_id, file_id)` et `UNIQUE (drive_item_id)` : un fichier ne peut pas donner deux documents (FR-22). Les fichiers ignorés existent sans document, avec leurs droits, pour la liste (FR-61). | Droits copiés sur chaque passage (D3, « conséquences ») : des centaines d'écritures par changement de partage ; la jointure document → élément dans la même requête SQL donne la même garantie. |
| P7 | Synchronisation incrémentale | Jeton de départ du journal des changements (`changes.getStartPageToken`) pris **avant** le premier parcours du dossier ; parcours en largeur (`files.list`, 1 000 par page), reprenable (dossiers marqués « listés ») ; ensuite `changes.list` depuis le jeton mémorisé. Chaque page de changements et son nouveau jeton sont écrits dans **une** transaction. Une **réconciliation** (nouveau parcours complet, éléments non revus supprimés à la fin, par numéro de génération) sert au premier passage, après une reprise par un autre titulaire et si Google refuse le jeton. | D6, FR-19 à FR-22, FR-27, AC-19 à AC-21. Rejouer un changement est sans effet (mises à jour par clé). Nombre d'appels proportionnel aux changements (NFR Quotas). | Relister tout le dossier chaque nuit : appels proportionnels au nombre de dossiers, contraire au NFR Quotas et à D6. Notifications de Drive (webhooks) : écartées par D6. |
| P8 | Contenu | La file `ingestion_jobs` de la 004 est réutilisée, avec deux colonnes : `available_at` (essai différé) et `deferrals`. Le worker, pour un document Drive : vérifie le titulaire, télécharge ou exporte dans `STAGING_DIR/drive/<organisation>/<document>.<ext>` (coupé à `UPLOAD_MAX_FILE_BYTES` + 1 octet), applique les contrôles du dépôt (`file_checks`), lit dans l'enfant (prétests de la 004, puis retrait des annotations, P10), découpe, vectorise, **remplace** d'un bloc ; le fichier du transit est supprimé dans un `finally`. | FR-21, FR-23, FR-25, FR-28, FR-31, FR-49, AC-22, AC-26, AC-30, AC-48. Toute la chaîne de la 004 (bail, tentatives, tout ou rien, enfant sans réseau, délais) sert telle quelle. Une panne de Google diffère la tâche sans consommer de tentative, comme une panne du service d'embeddings. | Tout faire dans la tâche de synchronisation : une première synchronisation de 5 000 fichiers bloquerait les dépôts pendant des heures, et il faudrait réécrire bail et reprise. Garder l'original Drive pour le relire : contraire à Q9. |
| P9 | Détection d'un changement de contenu | Fichier ordinaire : `md5Checksum` de Drive (inchangé par un renommage ou un partage). Fichier natif : `modifiedTime` ; s'il change, l'export est téléchargé et son **empreinte de paquet** (SHA-256 des noms, CRC-32 et tailles des entrées du répertoire central, hors `docProps/`) est comparée à celle du contenu indexé ; égale, rien n'est relu ni revectorisé. Formats d'export : DOCX, PPTX, XLSX (Q3). | FR-19, FR-32, AC-19, AC-31. Le répertoire central se lit sans décompresser (comme `file_checks` de la 004). Un renommage d'un fichier natif coûte au pire un export, jamais une lecture. | Comparer `version` de Drive : elle bouge aussi pour un changement de partage (non vérifié). Comparer le SHA-256 des octets exportés : `docProps/core.xml` porte des dates, l'export changerait à chaque fois (non vérifié). API des révisions : souvent réservée aux éditeurs du fichier (non vérifié). |
| P10 | Commentaires et suggestions | `app/ingestion/ooxml_annotations.py`, fonction pure exécutée **dans l'enfant de lecture** après les prétests, pour les seuls exports Drive : retire les parties de commentaires (`word/comments*.xml`, `ppt/comments/*`, `xl/comments*.xml`, commentaires en fil, `people.xml`) et leurs relations, les ancres de commentaires, le contenu des insertions suggérées (`w:ins`), et rétablit le texte des suppressions suggérées (`w:del` / `w:delText` → texte courant). | FR-34, AC-32. Ne dépend pas de ce que Docling lit ou ignore ; testable sans Docling. La décompression reste dans l'enfant, après les limites de la 004. | Se fier à Docling : comportement non garanti, et AC-32 ne serait pas prouvable sans les vrais modèles. Exporter en texte brut : perd titres et tableaux (contraire à FR-32). |
| P11 | Pré-filtre dans le SQL | La requête de `search.search` (et de `still_citable`) joint `drive_items` : un passage d'un document Drive ne sort que si `i.acl_uncertain OR :drive_email = ANY(i.acl_emails)`, et seulement si la personne a une connexion utilisable (sinon `d.drive_item_id IS NULL`). `acl_uncertain` = groupe, domaine, « toute personne disposant du lien », ou liste incomplète. | FR-37, D3, constitution XI. Un passage écarté ne sort jamais de la base. Le pré-filtre ne peut qu'écarter. | Pré-filtre dans le code après la recherche : le passage serait sorti de la base. Résoudre les groupes : API d'administration, hors périmètre (D4). |
| P12 | Vérification en direct | `app/services/drive_access.py` : pour chaque fichier Drive retenu, dans l'ordre de la recherche, `GET drive/v3/files/{id}?fields=id,trashed&supportsAllDrives=true` avec le **jeton d'accès de la personne qui lit** (lu sur sa propre ligne, que seule sa requête voit). Oui franc = 200, `id` identique et `trashed` faux ; tout le reste exclut. Réponses positives et négatives gardées 5 minutes dans `drive_access_checks` (RLS organisation **et** utilisateur). 4 vérifications en parallèle au plus ; 20 fichiers et 3 secondes de l'horloge injectée par question ; les passages exclus sont remplacés par pagination bornée (voir « Recherche avec intersection »). | FR-38 à FR-41, FR-44, FR-45, AC-36 à AC-43, AC-45. | Cache en mémoire : FR-53 range le cache parmi les données d'organisation, sous isolation de la base et test de fuite ; plusieurs processus d'API le partagent. Vérifier sans borne : une question pourrait attendre Google indéfiniment. |
| P13 | Lien « ouvrir dans Drive » | Le serveur ne rend que `file_id` (motif `^[A-Za-z0-9_-]{10,128}$`, vérifié aussi par Pydantic), après l'intersection. L'interface revalide le motif et construit `https://drive.google.com/open?id=<id>` avec `URL` / `searchParams`, `target="_blank"`, `rel="noopener noreferrer"`, `referrerPolicy="no-referrer"`. | FR-49 (Q9), AC-48. Seule partie variable : un identifiant validé. | Adresse rendue par le serveur, ou `webViewLink` de Drive : un lien construit depuis une donnée du serveur, contraire à Q9. |
| P14 | Listes | `GET …/documents` ne liste plus que les documents **déposés** (marqués « Déposé »). Les fichiers Drive se listent par branchement, `GET …/drive-mounts/{id}/files`, 20 par page (la borne de vérification de FR-41), avec intersection vérifiée en direct pour la page. | FR-61 (Q6), AC-49. Une page = au plus 20 vérifications. La pagination par position ne transporte aucun nom (un curseur par nom trahirait le dernier fichier caché). | Une seule liste mélangée : une page de 100 documents dépasserait la borne de 20 vérifications. |
| P15 | Permissions | Organisation : `drive:connect` (Propriétaire, Admin, Membre ; ni Invité). Utilisateur : `drive:manage_own` (toute session : voir et **déconnecter** sa connexion, même devenu Invité). Base : `kb:write` (brancher, débrancher, resynchroniser, reprendre) et `kb:read` (voir les branchements et les fichiers Drive, sous intersection), qui ont exactement les cases de FR-10. Nouvelle dépendance `require_somewhere("drive:connect")` : déclare la permission, et l'exige dans **au moins une** organisation de l'utilisateur (`app_my_memberships`). | FR-1, FR-10, FR-55, constitution XI, AC-5, AC-56, AC-57. FR-1 parle d'« au moins une organisation », pas de l'organisation active. Se déconnecter doit rester possible pour qui n'a plus le droit de se connecter. | Une permission de base `kb:drive` : mêmes cases que `kb:write`, constitution VII. Connexion liée à l'organisation active : un Membre d'Acme, Invité de Globex, devrait changer d'organisation pour se connecter. |
| P16 | Évaluations | Le monde de la 005 reçoit un faux Drive : comptes, dossiers, partages, groupes, exports fictifs déjà produits. Nouvelle version du jeu (questions de qualité inchangées), dix situations de fuite, entrées Drive du catalogue d'injections, niveaux 1 et 2. | FR-64 à FR-67, AC-66 à AC-70. Même cadre, mêmes gardes, aucun ajout à `app/` pour l'évaluation. | Un cadre de test Drive séparé : duplication. |
| P17 | Test live | `tests/live/test_drive_live.py`, **guidé** (pytest `-s`), marqueurs `live` **et** `models` : un relais local (`http.server`, 127.0.0.1:8765) capte les deux redirections de consentement de Google ; l'application tourne en mémoire sur `forge_test` avec le vrai Google, le vrai worker, les vrais lecteur et bge-m3 ; le test demande à l'utilisateur, à la console, les gestes dans Drive (modifier un fichier, retirer un partage). | FR-69, Q10, AC-74. Aucune donnée dans `forge`, aucun jeton en clair hors de la mémoire du test. | Lancer AC-74 sur l'environnement de développement (`forge`) : mélange avec les données de l'utilisateur. Automatiser le consentement Google : impossible sans contourner Google. |

## Faits Google utilisés par le plan

### Vérifiés le 2026-12-16 (cités dans l'ADR-0007)

| # | Fait | Source | Conséquence dans le plan |
|---|---|---|---|
| G1 | En statut « Testing », les jetons de rafraîchissement d'une application **externe** qui demande un autre scope que nom, e-mail et profil expirent après **7 jours** ; en production, ils n'expirent pas, sauf révocation ou environ 6 mois d'inactivité. | <https://developers.google.com/identity/protocols/oauth2> | Chaque utilisateur renouvelle sa connexion chaque semaine. Refus du jeton → « à renouveler » (FR-8) → branchements du titulaire suspendus (FR-17) → reprise d'elle-même au renouvellement. Le délai de 30 jours (Q2) couvre largement une semaine. Le statut de Mon Drive l'annonce : « En mode test, Google demande de renouveler la connexion chaque semaine. » |
| G2 | Une application qui demande un scope sensible ou restreint sans vérification affiche l'avertissement « application non vérifiée » et reste plafonnée à **100 utilisateurs** au total. | <https://developers.google.com/identity/protocols/oauth2/production-readiness/overview>, <https://support.google.com/cloud/answer/15549945> | Le pilote reste en mode test (Q1) ; l'utilisateur déclare les testeurs. Mon Drive prévient avant la redirection : « Google affichera un avertissement d'application non vérifiée : c'est attendu pendant le pilote. » Vérification et audit avant toute ouverture externe, au plus tard en 010. |
| G3 | `files.export` limite le contenu exporté à **10 Mo**. | <https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export> | Un fichier natif dont l'export dépasse 10 Mo est ignoré « export impossible » (FR-32) ; plus généralement, **toute** erreur d'export donne cette raison, sans autre tentative que celles d'une panne (5xx, quota). |

### Non vérifiés en ligne : le code n'en dépend que par un refus par défaut

Chaque fait ci-dessous est « à ma connaissance ». S'il est faux, le résultat est un refus, une exclusion ou une relecture inutile, jamais une fuite. Le test live AC-74 les confirme (colonne « Preuve »). S'il en infirme un qui touche une décision de la spec, l'implémentation s'arrête et propose la mise à jour (règle 4 du workflow).

| # | Fait supposé | Si c'est faux | Preuve |
|---|---|---|---|
| U1 | `https://www.googleapis.com/auth/drive.readonly` est l'adresse du scope « lecture complète en lecture seule », classé restreint (D4). | Le consentement échoue : connexion impossible, message d'erreur. | AC-74 |
| U2 | Le point de jeton rend `refresh_token` avec `access_type=offline` et `prompt=consent`, et un champ `scope` qui liste les scopes accordés ; l'écran de consentement peut laisser décocher Drive (consentement granulaire). | Pas de jeton de rafraîchissement ou scope absent : connexion refusée (« autorisation incomplète »). | AC-74, AC-4 (faux Google) |
| U3 | Révocation par `POST https://oauth2.googleapis.com/revoke` (`token=`). | Échec de révocation journalisé, jeton détruit quand même (FR-9). | AC-74 |
| U4 | API Drive v3 : `files.get`, `files.list` (`q="'<id>' in parents and trashed=false"`), `files.export`, `files.get?alt=media`, `changes.getStartPageToken`, `changes.list` (`includeRemoved`, `includeItemsFromAllDrives`, `supportsAllDrives`, `driveId` pour un Drive partagé), `permissions.list` ; un changement `removed=true` pour un fichier supprimé **ou devenu inaccessible** ; `md5Checksum` pour les fichiers ordinaires ; `permissions` absent du fichier quand le demandeur ne peut pas les voir ; 404 pour un fichier inexistant ou inaccessible. | Sync « retardée » ou fichier exclu ; aucune donnée n'est montrée sans oui franc. | AC-74 et faux Drive |
| U5 | Types d'export : document → `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, présentation → `…presentationml.presentation`, feuille de calcul → `…spreadsheetml.sheet` ; l'export XLSX contient **toutes** les feuilles ; un export CSV ne contient que la première. Types natifs : `application/vnd.google-apps.document`, `.presentation`, `.spreadsheet`, `.folder`, `.shortcut`, autres `application/vnd.google-apps.*`. | Export refusé : fichier ignoré « export impossible » (jamais d'erreur interne). XLSX incomplet : perte de qualité, à signaler (voir question Q3 du plan). | AC-74 étendu (question Q3) |
| U6 | L'export DOCX contient les commentaires et les suggestions (modifications suivies). | Le retrait (P10) ne trouve rien à retirer : sans effet. | `models` (AC-33), AC-74 |
| U7 | `https://drive.google.com/open?id=<id>` ouvre tout type de fichier. | Le lien mène à une page d'erreur de Drive, jamais ailleurs. | contrôle manuel pendant AC-74 |
| U8 | L'API Drive n'est pas facturée (quotas seulement). | Coût à reconsidérer : l'utilisateur le vérifie dans la console (page des quotas de l'API). | console |
| U9 | Un client OAuth « Application Web » accepte `http://localhost:<port>/…` comme adresse de redirection. | Le relais du test live ne fonctionne pas : on passe par l'environnement de développement (question Q4). | réglage de la console |
| U10 | La racine d'un Drive partagé a pour identifiant celui du Drive (`id == driveId`) ; « Mon Drive » se lit par `files.get("root")` ; un dossier « Ordinateurs » s'ouvre par son identifiant. | Refus du branchement (dossier introuvable ou racine) : aucune ouverture d'accès. | AC-74 (racines), faux Drive |

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 006 sans marqueur, Q1 à Q10 intégrées. Précisions et questions dans « Points de la spec précisés » et « Questions pour l'utilisateur », sans modifier la spec (seul son statut change). |
| II. TDD | ✅ | Les 74 critères ont au moins un test nommé (« Stratégie de test »). Le cœur est pur ou isolé : horaire (`drive_schedule`), empreintes, retrait des annotations, classement des réponses de Google, pagination de l'intersection, construction du lien. Chaque garde (pré-filtre, refus par défaut, transport limité à Google, RLS personnel) est d'abord vue rouge (règle « garde vue rouge »). |
| III. Pas de vrai LLM en test | ✅ | Faux modèles, `FakeReader`, `FakeEmbedder`, faux Google étendu, **faux Drive** ; garde réseau *autouse*. Seul AC-74 touche le vrai Google (`live`), avec les vrais lecteur et bge-m3 (`models`), aucun modèle de conversation. |
| IV. Agents déterministes | ✅ | Aucun agent créé ni modifié ; `RAG_PROMPT_VERSION` inchangée. Pré-filtre et vérification sont des étapes du système, avant le graphe. Forge n'écrit jamais dans Drive ; les gestes humains (connecter, déconnecter, brancher, débrancher) sont confirmés dans l'interface et journalisés. |
| V. Un seul chemin vers le modèle | ✅ | Inchangé : `get_chat_model()` et `decide()` dans `routes/agents.py` seulement. Le contenu Drive n'atteint le modèle que par la recherche filtrée. |
| VI. Contrat API | ✅ | 13 routes nouvelles, 9 modifiées, schémas `app/schemas/drive.py`, événement SSE `notice` étendu, codes d'erreur listés ; `api.ts` mis à jour dans les mêmes tâches. |
| VII. Simplicité | ✅ | Deux dépendances **déjà installées** deviennent directes (`cryptography`, `tzdata`), aucune bibliothèque Google. File de la 004 réutilisée, un seul nouveau paquet (`app/drive/`, seul à parler à Drive). Rien pour les versions des dépôts, la copie en dépôt, les notifications ou les groupes. Une fonction `SECURITY DEFINER` de plus, justifiée (P5). |
| VIII. Observabilité | ✅ | Journal technique `forge.drive` à champs fermés (identifiants, catégorie d'erreur fermée, compteurs, durées). Erreurs de l'agent inchangées. LangSmith : aucun changement (avertissement de la 004 maintenu). |
| IX. Sécurité | ✅ | Secrets dans `.env` seulement (`DRIVE_TOKEN_ENCRYPTION_KEY` en `SecretStr`, masquée par `SecretRedactionFilter`). Jetons chiffrés ou en mémoire seulement ; aucun jeton vers le navigateur. Tout ce qui vient de Drive est non fiable : identifiants validés par motif avant d'entrer dans une requête `q=` ou une URL, noms tronqués et rendus en texte. Transport du worker limité à Google. |
| X. Isolation des organisations | ✅ | Tables d'organisation (`drive_mounts`, `drive_items`, `drive_access_checks`, colonnes Drive de `documents`, `ingestion_jobs`) : `organization_id`, RLS forcé et politiques dans la **même** migration 0006, clés composites, filtre explicite, test de fuite par l'API **et** par le worker. Tables personnelles (`drive_connections`, `drive_authorization_requests`) : RLS forcé par utilisateur, voir ci-dessous et ADR-0007. |
| XI. Aucune élévation de privilèges | ✅ | Intersection : pré-filtre dans le SQL **puis** vérification en direct avec le jeton de la personne qui lit, jamais celui du titulaire (garanti par le RLS personnel). Refus par défaut. L'admin qui s'ajoute à une base n'obtient aucun partage Drive. Permissions dans `authz.py` seulement. |
| XII. Documents = données | ✅ | Agent sans outil ; contenu, nom, chemin et nom de dossier échappés dans `<passage …>` ; commentaires non indexés ; texte brut dans l'interface ; seul lien : « ouvrir dans Drive », construit par l'interface (exception Q9, ADR-0007). |

### Isolation de la connexion Drive, donnée d'une personne (FR-7, FR-54)

La constitution X vise les données d'**organisation**. La connexion Drive n'appartient à aucune organisation : c'est, comme une session, une donnée de la personne. Elle ne porte donc pas `organization_id` (sinon il faudrait une autorisation Google par organisation, ou recopier le jeton). L'isolation lui est appliquée sur l'axe qui la définit, la personne, avec les mêmes moyens que la constitution X :

1. **RLS forcé par utilisateur.** `drive_connections` et `drive_authorization_requests` : `ENABLE` + `FORCE ROW LEVEL SECURITY`, politique `TO forge_app USING (user_id = app_current_user()) WITH CHECK (même condition)`. Dans la requête d'Eve, une lecture **sans filtre** ne rend que la ligne d'Eve. La vérification en direct lit le jeton dans la transaction de la personne qui lit : utiliser le jeton de Carole pour Eve est impossible même en cas de bogue (FR-7, FR-38).
2. **Le worker ne voit que les titulaires de son organisation.** Politique `TO forge_worker USING (EXISTS (SELECT 1 FROM drive_mounts m WHERE m.holder_user_id = drive_connections.user_id AND m.organization_id = app_current_org()))`. Dans une transaction d'Acme, le worker ne voit que les connexions des titulaires de branchements d'Acme ; jamais celle d'Eve si Eve n'en tient aucun. Droits : `SELECT` et `UPDATE (status, updated_at)` seulement.
3. **Aucune vue d'organisation ne la lit.** Aucune requête d'organisation ne joint `drive_connections`. Un branchement montre son titulaire (nom) et, s'il est suspendu, sa raison prise dans une liste fermée (`holder_connection_unusable` ne distingue pas « déconnectée » de « à renouveler »). C'est la seule exception permise par FR-54.
4. **Filtre explicite en plus.** Le code filtre aussi `user_id = :moi`.
5. **Tests.** `tests/db/test_isolation.py::test_personal_tables_are_private[drive_connections|drive_authorization_requests]` (lecture, modification, suppression sans filtre par un autre utilisateur, insertion au nom d'un autre : refusées), `::test_worker_sees_only_holders_of_its_organization`, et l'introspection `test_every_table_is_global_or_org_protected` reçoit une troisième catégorie fermée, « personnelle » (RLS forcé, politique sur `app_current_user()`).
6. **Secret.** Le jeton y est chiffré (P3) : même une lecture de la table par un rôle qui contourne le RLS ne donne rien sans la clé, gardée hors de la base.

## Conception de l'agent

N/A : la 006 ne crée ni ne modifie aucun agent (spec, « Comportement de l'agent »). Le graphe `rag` (`retrieve` → `generate` → `verify`), son prompt et `RAG_PROMPT_VERSION` sont inchangés. Ce qui change est la recherche liée par la route dans `RagContext.search` et `RagContext.still_citable` (`routes/agents.py::_rag_context`) :

```mermaid
graph TD
  Q[question] --> B[bases lisibles, niveaux, decide] --> V[vecteur de la question]
  V --> C{connexion Drive de la personne}
  C -->|absente, à renouveler, Drive indisponible| U[recherche SQL : documents déposés seulement] --> N[notice drive_* ] --> G
  C -->|utilisable| S[recherche SQL : déposés + Drive passant le pré-filtre, k candidats]
  S --> L[vérification en direct des fichiers Drive non en cache, jeton de la personne, 20 fichiers / 3 s]
  L -->|passages exclus| P[page suivante, documents exclus retirés dans le SQL] --> L
  L -->|k passages autorisés ou plus de candidats| G[graphe rag inchangé : generate, verify]
  G --> CIT[still_citable : SQL + seuls fichiers Drive autorisés pendant ce message]
```

- Les étapes affichées (`step` `retrieval`) comptent les passages et documents **fournis** (déjà le cas : le nœud compte ce que `search()` rend), donc jamais un exclu (FR-42).
- `still_citable` reprend le pré-filtre dans le SQL, puis ne garde un passage Drive que si son fichier a été autorisé pendant **ce** message (aucune nouvelle requête à Google).
- Aucune connexion à la base n'est tenue pendant un appel à Google : chaque page de recherche et chaque écriture du cache sont des transactions courtes (`organization_transaction`), comme la recherche de la 004.

## Contrat API

Règles inchangées : session, CSRF, `X-Organization-Id` sur les routes « Org », `{code, message}`, une ressource d'une autre organisation répond comme une ressource inexistante.

### Routes nouvelles (13)

| Méthode | Chemin | Permission | Org | Requête | Réponse | Erreurs |
|---|---|---|:-:|---|---|---|
| GET | `/drive/connection` | `require_authenticated("drive:manage_own")` | | — | `DriveConnection` | — |
| POST | `/drive/authorizations` | `require_somewhere("drive:connect")` | | — | 204 + cookie `forge_drive_auth` (`HttpOnly`, `SameSite=Lax`, 10 min, `Path=/api/drive`) | 403 `permission_denied` (journal plateforme), 503 `drive_unavailable` |
| GET | `/drive/authorize` | `require_authenticated("drive:manage_own")` | | cookie `forge_drive_auth` | 302 vers Google | 302 vers l'interface `?drive=expired` |
| GET | `/drive/callback` | `require_authenticated("drive:manage_own")` | | `code`, `state` ou `error` | 302 vers `APP_BASE_URL/?drive=<résultat>` | — (résultat fermé, voir plus bas) |
| DELETE | `/drive/connection` | `require_authenticated("drive:manage_own")` | | — | 204 | — (idempotent) |
| GET | `/drive/folders` | `require_somewhere("drive:connect")` | | `location=my_drive\|shared_with_me\|shared_drives\|folder`, `id?` | `DriveFolderList` (ses propres dossiers, avec son jeton) | 409 `drive_not_connected`, `drive_reconnect_required` ; 404 `drive_folder_not_found` ; 503 `drive_unavailable`, `drive_unreachable` |
| GET | `/knowledge-bases/{kb_id}/drive-mounts` | `kb:read` | ✓ | — | `DriveMountList` | 404 de base |
| POST | `/knowledge-bases/{kb_id}/drive-mounts` | `kb:write` | ✓ | `{folder_id}` | 201 `DriveMount` | 409 `drive_not_connected`, `drive_reconnect_required`, `drive_mount_overlap`, `drive_mount_limit` ; 404 `drive_folder_not_found` ; 422 `drive_root_not_allowed` ; 503 `drive_unavailable`, `drive_unreachable` |
| DELETE | `/knowledge-bases/{kb_id}/drive-mounts/{mount_id}` | `kb:write` | ✓ | — | 204 | 404 `drive_mount_not_found` |
| POST | `/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/sync` | `kb:write` | ✓ | — | 202 `{status: "requested" \| "already_pending"}` | 409 `drive_mount_suspended` (+ `reason`), 429 `drive_sync_too_soon` (+ `retry_after_seconds`), 404 |
| POST | `/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/takeover` | `kb:write` | ✓ | — | 200 `DriveMount` | 409 `drive_not_connected`, `drive_reconnect_required`, `drive_mount_not_suspended` ; 404 `drive_folder_not_found`, `drive_mount_not_found` |
| GET | `/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/files` | `kb:read` | ✓ | `offset` (≥ 0), `limit` (1 à 20) | `DriveFilePage` | 404 |
| GET | `/knowledge-bases/{kb_id}/documents/{document_id}/drive-link` | `kb:read` | ✓ | — | `DriveLinkView` | 404 `document_not_found` |

- `/drive/authorize` existe parce que la navigation du navigateur vers Google ne peut pas porter d'en-tête : l'interface fait le `POST` (CSRF), puis navigue vers ce chemin **fixe** de Forge, qui redirige. L'interface ne navigue jamais vers une adresse rendue par le serveur.
- Résultats de `/drive/callback` (liste fermée, lue par l'interface) : `connected`, `denied` (refus), `partial` (Drive décoché), `wrong_account` (FR-3), `blocked` (Google renvoie `admin_policy_enforced` : administrateur Workspace ; code non vérifié, sinon `error`), `expired` (demande absente, rejouée, d'une autre session ou périmée), `error`.
- `/drive/folders` ne lit que le Drive de la personne avec son propre jeton ; il ne touche aucune donnée d'organisation. Les « Ordinateurs » ne se parcourent pas : on colle le lien ou l'identifiant du dossier (U10 ; question Q5).
- Ordre des contrôles de `sync` : branchement suspendu (409 avec raison), puis synchronisation déjà en attente ou en cours (202 `already_pending`, rien de créé), puis délai de 15 minutes depuis la dernière demande **acceptée** (429 avec le délai restant).
- `drive-link` et les refus individuels de documents Drive passent l'intersection d'abord : qui ne la passe pas reçoit la réponse d'AC-48 (`access_removed`) ou, pour un identifiant inconnu, 404.

### Routes modifiées (9)

| Méthode | Chemin | Changement |
|---|---|---|
| GET | `/knowledge-bases/{kb_id}/documents` | documents **déposés** seulement (champ `source: "upload"`) ; les fichiers Drive sont dans `…/drive-mounts/{id}/files` |
| DELETE | `/knowledge-bases/{kb_id}/documents/{document_id}` | document Drive : intersection, puis 409 `drive_document_not_deletable` (FR-15) ; sans intersection : 404 |
| GET | `/knowledge-bases/{kb_id}/documents/{document_id}/original` | document Drive : 404 `document_not_found`, comme un document inexistant (FR-49) |
| POST | `/knowledge-bases/search` | intersection ; réponse + `drive_notice` ; journal d'usage étendu |
| POST | `/agents/rag/invoke` | intersection ; `RagResult.drive_notice` ; journal d'usage étendu |
| POST | `/agents/rag/stream` | intersection ; événement `notice` avec un code Drive |
| GET | `/conversations/{c}/messages/{m}/citations/{n}` | passage Drive : intersection (cache permis), sinon `access_removed` ; `document_deleted` après synchronisation ou débranchement (FR-48) |
| GET | `/knowledge-bases/administration` | par base : `drive_mounts: {count, statuses: {up_to_date, syncing, delayed, suspended}}`, aucun nom (FR-16) |
| GET | `/organization/audit` | nouvelles actions (voir « Journaux »), lecture inchangée |

`routes/drive.py` (personnel) et `routes/drive_mounts.py` (inclus avant `routes/knowledge_bases.py`, comme `search.py`). `PUBLIC_ROUTES` inchangé.

### Schémas Pydantic (`app/schemas/drive.py`, et changements)

```text
DriveConnectionState = Literal["connected", "reconnect_required", "not_connected"]
DriveConnection        {state, email: str | None, can_connect: bool, drive_available: bool}
DriveFolder            {id: DriveId, name: str, kind: Literal["folder", "shared_drive"]}
DriveFolderList        {folders: list[DriveFolder]}            # au plus 1 000, triés par nom
DriveMountRequest      {folder_id: DriveId}                     # extra="forbid"
DriveMountStatus       = Literal["syncing", "up_to_date", "delayed", "suspended"]
DriveSuspensionReason  = Literal["holder_connection_unusable", "holder_not_editor",
                                 "holder_left_organization", "holder_lost_folder_access"]
DriveLimit             = Literal["files", "depth"]
DriveSkipReason        = Literal["unsupported_format", "file_type_mismatch", "file_too_large",
                                 "export_failed"]
DriveMountCounts       {indexed, pending, error, ignored: dict[DriveSkipReason, int]}
DriveMount             {id, folder_name: str, holder: {user_id, name}, status: DriveMountStatus,
                        suspension_reason: DriveSuspensionReason | None,
                        purge_on: date | None, last_success_at: datetime | None,
                        retry_at: datetime | None, limit_reached: DriveLimit | None,
                        counts: DriveMountCounts, created_at}
DriveMountList         {mounts: list[DriveMount], max_mounts: int}
DriveFile              {item_id, document_id: UUID | None, name: str, path: list[str],
                        status: DocumentStatus | Literal["ignored"],
                        error_reason: DocumentErrorReason | None,
                        skip_reason: DriveSkipReason | None}
DriveFilePage          {files: list[DriveFile], next_offset: int | None,
                        drive_notice: DriveNotice | None}
DriveLinkView          {status: Literal["available", "access_removed", "document_deleted"],
                        file_id: DriveId | None}            # file_id ssi "available"
DriveNotice            = Literal["drive_not_connected", "drive_reconnect_required",
                                 "drive_unreachable", "drive_unavailable"]
DriveId                = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{10,128}$")]
```

Changements : `SearchHit` et `Citation` + `drive_path: list[str] | None` (chemin dans le dossier branché, nom du dossier compris, FR-52) ; `SearchResults` + `drive_notice` ; `RagResult` + `drive_notice` ; `Document` + `source: Literal["upload"]` ; `KnowledgeBaseAdminInfo` + `drive_mounts`. `conversation_messages.citations` ne change pas : la contrainte `CHECK` refuse toujours toute autre clé ; le chemin, comme le nom, est relu à chaque ouverture, jamais conservé.

### Événement SSE

`notice` accepte un second code : `{"code": "drive_excluded", "reason": DriveNotice}`, émis au plus une fois, avant `step`, ou juste après la recherche quand le retrait de l'accès chez Google est découvert par les vérifications (T077), quand il s'applique (FR-43) ; `partial_access` est inchangé. L'interface ignore un `notice` mal formé (règle de la 004).

### Codes d'erreur nouveaux

`drive_unavailable` (503), `drive_unreachable` (503), `drive_not_connected` (409), `drive_reconnect_required` (409), `drive_folder_not_found` (404 : inexistant, inaccessible, à la corbeille ou pas un dossier, **une seule réponse**, FR-11), `drive_root_not_allowed` (422), `drive_mount_overlap` (409 : déjà branché ou recouvert), `drive_mount_limit` (409), `drive_mount_not_found` (404), `drive_mount_suspended` (409, avec `reason`), `drive_mount_not_suspended` (409), `drive_sync_too_soon` (429, avec `retry_after_seconds`), `drive_document_not_deletable` (409). `ApiError` reçoit deux champs facultatifs, `reason` et `retry_after_seconds`, à côté d'`existing_document`.

## Recherche avec intersection (`app/services/drive_access.py`, `app/services/search.py`)

### Pré-filtre (FR-37)

`search.search` et `search.still_citable` reçoivent `drive: DriveReader | None`. `DriveReader` = l'adresse du compte Google de la connexion de la personne (`drive_connections.google_email`, normalisée en minuscules), présent seulement si la connexion est utilisable et Drive disponible. Le `FROM` commun (`_citable_chunks`) ajoute :

```sql
LEFT JOIN drive_items i ON i.organization_id = d.organization_id AND i.id = d.drive_item_id
WHERE ... AND (d.drive_item_id IS NULL
               OR (:drive_email IS NOT NULL AND (i.acl_uncertain OR :drive_email = ANY(i.acl_emails))))
```

Sans `DriveReader`, `:drive_email` est nul : aucun passage Drive ne sort. Le pré-filtre ne peut qu'écarter. Une page suivante ajoute `AND d.id <> ALL(:excluded_document_ids)` et, une fois la borne atteinte, `AND (d.drive_item_id IS NULL OR d.id = ANY(:allowed_document_ids))`.

### Vérification en direct et remplacement (FR-38 à FR-41)

`readable_passages(engine, principal, org_id, kb_ids, vector, model_id, k, *, drive, checker, clock, settings) -> Retrieval(passages, usage, notice)` :

1. page 1 : `search(..., k)` ;
2. fichiers Drive de la page sans décision : cache (`drive_access_checks`, moins de `DRIVE_ACCESS_CACHE_SECONDS`, même `connection_id`), sinon vérification par `checker` (au plus `DRIVE_MAX_CHECKS_PER_QUESTION` fichiers distincts par question, dans l'ordre de la recherche ; au plus 4 en parallèle ; un résultat ne compte que s'il arrive avant `deadline = clock.now() + DRIVE_CHECK_BUDGET_SECONDS`, l'attente réelle étant bornée par le même budget) ;
3. passages des fichiers refusés ou non vérifiés retirés ; s'il en manque, page suivante (documents exclus retirés dans le SQL) ; arrêt à `k` passages autorisés ou faute de candidats. Au plus 1 + 20 + 1 requêtes SQL par question ;
4. décisions écrites dans le cache (transaction courte), sauf les « non vérifié » (délai, borne) ;
5. `usage` (FR-57) : passages Drive fournis, documents Drive écartés par la vérification, vérifications faites et leur durée, état de la connexion, et documents Drive **des bases du périmètre** écartés par le pré-filtre pour cette personne (une requête `COUNT`, sans nom).

Classement d'une réponse de Google (`app/drive/client.py::classify_access`, pur, liste fermée) : `allowed` seulement pour 200 avec `id` égal et `trashed` faux ; `denied` (404, corbeille, et 403 dont la raison est dans une liste fermée de pertes d'accès : `insufficientFilePermissions`, `appNotAuthorizedToFile`, `insufficientPermissions`, T078) ; `token_refused` (401 : le jeton est renouvelé une fois et la question reposée, T077) ; `error` (autre 403, avec ou sans raison, autre code, JSON inattendu, champ manquant, réseau, délai). Seul `allowed` garde un passage.

Événements connus qui passent avant le cache (FR-40) : accès à la base (relu dans le SQL de chaque page), déconnexion (`connection_id` détruit : plus de `DriveReader`), débranchement et suppression (plus de passage en base).

### Avertissements sans oracle (FR-42, FR-43)

- `drive_not_connected` / `drive_reconnect_required` : la personne n'a pas de connexion utilisable **et** au moins une base du périmètre a un branchement (requête d'existence sur `drive_mounts` ; information déjà visible des membres, FR-10).
- `drive_unavailable` : configuration absente (FR-6) et au moins une base avec un branchement.
- `drive_unreachable` : connexion utilisable, une base avec un branchement, et **aucun jeton d'accès n'a pu être obtenu maintenant** (rafraîchissement en erreur réseau, 5xx ou délai). Le jeton d'accès est demandé pour toute question qui remplit les deux premières conditions s'il n'en existe pas un valable encore au moins 5 minutes, **quelle que soit la question** ; une vérification qui échoue ensuite exclut sans avertissement (précision 3), sauf si Google refuse le jeton lui-même (401) et ne le renouvelle pas : tout fichier Drive est exclu et l'avertissement est donné dès cette question (T077). Pour qu'il ne dise jamais qu'un fichier était à vérifier, une question qui n'a rien demandé à Google sur un fichier demande si le jeton est encore accepté (`files.get("root")`, sans identifiant de fichier, dans le même budget de temps).
- Aucun compteur d'exclusion n'est jamais rendu à la personne : `usage` ne va qu'au journal d'usage.

### Les autres chemins (FR-46)

- **Recherche directe** : même fonction, `k = limit`.
- **Citation** (`conversations.open_citation`) : SQL de la 004 avec pré-filtre, puis vérification (cache permis) ; échec : `access_removed` ; passage supprimé : `document_deleted`.
- **Fichiers d'un branchement** : la page (20 éléments au plus, triés par chemin) est lue sous pré-filtre (sans connexion utilisable : aucun nom, seulement les compteurs du branchement), puis chaque fichier est vérifié (cache, budget de 3 s). `next_offset` avance de la taille de la page lue, jamais d'un nom.
- **Lien « ouvrir dans Drive »** et **suppression individuelle** : vérification du fichier (cache permis), puis réponse.

## Connexion Drive (`app/drive/oauth.py`, `app/drive/tokens.py`, `app/services/drive_connections.py`)

- **Départ** (`POST /drive/authorizations`) : Drive disponible ? (sinon 503) ; `drive:connect` dans au moins une organisation ; création de `drive_authorization_requests` (hachage du jeton du cookie, utilisateur, hachage du jeton de session, `state`, `nonce`, `code_verifier`, expiration 10 min de l'horloge) ; cookie posé.
- **Redirection** (`GET /drive/authorize`) : relit la demande du cookie (même utilisateur, même session), construit l'adresse de Google (P2) et redirige.
- **Retour** (`GET /drive/callback`) : la demande est consommée (supprimée) **avant** tout appel à Google (rejeu impossible) ; `state` comparé par `hmac.compare_digest` ; `error=access_denied` → `denied` ; échange du code (PKCE) ; validations de P2 ; échecs → révocation du jeton reçu, rien d'écrit, entrée `forge.security`. Succès : `drive_connections` créée ou remplacée (nouveau `connection_id`, `status = connected`, adresse, chiffré), puis, pour chaque organisation de la personne (`app_my_memberships`, une `organization_transaction` par organisation), les branchements dont elle est titulaire, suspendus pour `holder_connection_unusable`, reçoivent `sync_requested_at = now` (reprise d'elle-même, FR-17).
- **Jeton d'accès** (`tokens.AccessTokens`) : en mémoire, `{connection_id: (jeton, expiration)}`, renouvelé par `grant_type=refresh_token` ; `invalid_grant` → `status = reconnect_required` (ligne de la personne dans l'API ; ligne du titulaire dans le worker) et entrée `drive_reconnect_required`.
- **Déconnexion** : ligne supprimée et cache mémoire vidé **dans la transaction de la requête**, puis, pour chaque organisation de la personne, suspension immédiate de ses branchements (`holder_connection_unusable`) et suppression de ses lignes de `drive_access_checks`, et **enfin** révocation chez Google (après validation : une panne ou une lenteur de Google ne garde jamais le jeton et ne retarde jamais la suspension ; échec journalisé `drive_revocation_failed`).
- **Déchiffrement impossible** (`InvalidToken`, utilisateur différent) : `status = reconnect_required`, aucune erreur interne (FR-6, AC-8).

## Branchements (`app/services/drive_mounts.py`)

- **Brancher** : `kb:write` ; Drive disponible ; connexion utilisable de la personne ; `files.get(folder_id)` avec **son** jeton (`id,name,mimeType,trashed,driveId,parents`) : 404, 403, corbeille ou type autre que dossier → `drive_folder_not_found` (une seule réponse, FR-11) ; racine de « Mon Drive » (`files.get("root").id`) ou d'un Drive partagé (`id == driveId`) → `drive_root_not_allowed` ; chaîne des ancêtres (≤ `DRIVE_MAX_FOLDER_DEPTH` + 1 appels, arrêt au premier ancêtre illisible) ; recouvrement dans la base (le nouveau dossier est un dossier déjà suivi par un branchement de la base dans `drive_items`, ou un branchement de la base l'a parmi ses ancêtres `ancestor_ids`) → `drive_mount_overlap` ; `UNIQUE (knowledge_base_id, folder_id)` ; nombre de branchements de la base (verrou de la base, comme le dépôt) → `drive_mount_limit`. Création avec `holder_user_id = moi`, `sync_requested_at = now`, `next_sync_at` calculé ; audit `drive_mount.created` (identifiants seulement).
- **Débrancher** : `kb:write`, suppression de la ligne (cascade : éléments, documents, passages, tâches) ; audit `drive_mount.deleted`. Aucun appel à Google.
- **Resynchroniser**, **reprendre** : voir le contrat. Reprendre = connexion utilisable de la personne, dossier ouvrable avec son jeton, puis `holder_user_id = moi`, état actif, `reconcile_pending = true` (son journal des changements n'est pas celui de l'ancien titulaire), `sync_requested_at = now` ; audit `drive_mount.taken_over` (ancien et nouveau titulaires).
- **Suspensions provoquées par l'API, dans la même transaction** (FR-17, immédiateté) : changement de rôle de base vers Lecteur et retrait d'un membre de la base (`knowledge_bases.change_member_role`, `remove_member`) → `holder_not_editor` ; départ, retrait de l'organisation ou passage Invité (`revoke_all_memberships`) → `holder_left_organization` ; déconnexion → `holder_connection_unusable`. Audit `drive_mount.suspended` (raison).
- **Statut** (calculé à la lecture) : `suspended` si suspendu ; sinon `syncing` si bail tenu ; sinon `delayed` si `delayed_until > now` (une panne de Google pendant la première synchronisation s'affiche donc « retardé », FR-28 et AC-26) ; sinon `syncing` si synchronisation demandée, ou contenu en attente ou en remplacement ; sinon `up_to_date`. `purge_on` = date de `purge_at` à Paris.

## Synchronisation (worker : `app/ingestion/drive_sync.py`, `drive_fetch.py`, `drive_schedule.py`)

### Boucle

À chaque tour, le worker essaie d'abord une tâche de contenu (`app_claim_ingestion_job`, comme en 004), puis, s'il n'en a pas, un branchement (`app_claim_drive_mount`). Si Drive est indisponible (FR-6), il ne réserve aucun branchement et journalise `drive_unavailable` une fois.

`app_claim_drive_mount(p_now, p_lease_seconds)` : branchement dont le bail est libre ou expiré et qui est dû : `purge_at <= p_now` (motif `purge`), ou `(sync_requested_at IS NOT NULL OR next_sync_at <= p_now) AND (delayed_until IS NULL OR delayed_until <= p_now)` (motif `sync`, y compris un branchement suspendu, pour constater que sa cause a disparu) ; `FOR UPDATE SKIP LOCKED`, plus ancien d'abord ; pose le bail ; rend `(id, organization_id, lease_token, purpose)`.

### Une synchronisation

1. **Titulaire** (avant tout appel à Google, FR-17) : membre de l'organisation avec `knowledge_bases:use` ; rôle de base avec `kb:write` (`authz.KB_ROLE_PERMISSIONS`) ; connexion lisible, déchiffrable, `connected` ; jeton d'accès obtenu ; `files.get(folder_id)` avec son jeton. Échec : branchement suspendu avec la raison (s'il ne l'est pas déjà), `purge_at = now + DRIVE_SUSPENDED_RETENTION_DAYS`, tâches de contenu du branchement mises de côté (`available_at = purge_at`), audit, fin. Succès sur un branchement suspendu : reprise (état actif, `purge_at` nul, tâches remises à `now`), audit `drive_mount.resumed`.
2. **Réconciliation** si `reconcile_pending` (premier passage, reprise, jeton refusé) : nouveau jeton de départ, `reconcile_generation += 1`, parcours en largeur ; chaque élément vu reçoit la génération ; dossiers marqués listés page par page (reprise après interruption) ; à la fin, éléments d'une génération plus ancienne supprimés (documents compris), `reconcile_pending = false`.
3. **Changements** sinon : `changes.list` depuis `page_token` (pour un Drive partagé : `driveId`), pages de 1 000 ; un changement ne concerne le branchement que si son fichier y est déjà connu ou si l'un de ses parents est un dossier connu ; sinon il est ignoré sans rien enregistrer. Chaque page et son jeton sont écrits dans une transaction.
4. **Application d'un fichier ou d'un dossier** (fonction pure qui rend des actions, puis écriture) :
   - supprimé, à la corbeille, `removed`, sorti du périmètre → élément supprimé (et son sous-arbre pour un dossier) ; document supprimé réellement ; audit `drive_document.deleted` ;
   - raccourci (`application/vnd.google-apps.shortcut`) → ignoré, non enregistré, non compté (FR-33) ;
   - nouveau dans le périmètre : dossier → élément, son contenu listé ; fichier → élément ; s'il est **refusé d'après ses métadonnées** (type natif non retenu, extension hors des formats du dépôt, `size` au-delà de la limite) → `skip_reason`, aucun document ; sinon document `pending` (nom tronqué à 255 caractères, `media_type` d'après le type natif ou l'extension, `sha256` provisoire = zéros) et tâche de contenu ;
   - nom ou emplacement changé → nom, parent, profondeur, chemin (et chemins du sous-arbre) mis à jour ; aucune relecture ;
   - partages changés → `acl_emails`, `acl_uncertain` mis à jour ; aucune relecture ;
   - version distante changée (P9) → tâche de contenu (le document reste `indexed`).
5. **Limites** (FR-30) : profondeur de dossier > `DRIVE_MAX_FOLDER_DEPTH` → non listé, `limit_reached = depth` ; nombre de fichiers du branchement atteint `DRIVE_MAX_FILES_PER_MOUNT` → aucun nouveau fichier, `limit_reached = files` ; rien n'est supprimé à cause d'une limite.
6. **Droits copiés** (FR-36) : `permissions(type,emailAddress,domain,role)` du fichier ; absent → `permissions.list` ; refusé ou incomplet → `acl_uncertain = true`. Types `group`, `domain`, `anyone` → `acl_uncertain = true`.
7. **Fin** : `last_success_at = now`, `sync_requested_at = null`, `delayed_until = null`, `next_sync_at` suivant, bail libéré ; audit `drive_mount.sync_completed` avec les compteurs (ajoutés, modifiés, renommés ou déplacés, partages mis à jour, supprimés, ignorés par raison, en erreur).
8. **Panne de Google** (429, 403 `rateLimitExceeded`/`userRateLimitExceeded`, 5xx, réseau, délai) : rien n'est supprimé ; `delayed_until = now + min(2^n × 5 min, 6 h)`, `delay_count += 1`, audit `drive_mount.sync_delayed` ; le jeton de page de la dernière page écrite est gardé. **Jeton de page refusé** (400 / 410) : `reconcile_pending = true`.
9. **Purge** (motif `purge`) : branchement supprimé (cascade), audits `drive_mount.purged` et un `drive_document.deleted` par document. Elle n'appelle pas Google et a lieu **même si Drive n'est pas disponible** sur l'installation (décision du 2026-12-17) : retirer la configuration ne garde jamais des documents au-delà de 30 jours.

### Contenu d'un document Drive (branche Drive de `Worker._process`)

1. `jobs.start` : document Drive `pending` → `processing` ; document déjà `indexed` (remplacement) → **reste `indexed`** (l'ancienne version reste trouvable, FR-21).
2. Titulaire vérifié comme à l'étape 1 de la synchronisation ; inéligible → branchement suspendu, tâche mise de côté.
3. `drive_fetch.fetch` dans le transit : fichier ordinaire par `alt=media`, natif par `files.export` (P9) ; coupure à la taille limite ; panne de Google → `jobs.defer` (aucune tentative consommée, `available_at` croissant, branchement `delayed_until`) ; export refusé → élément `export_failed`.
4. Natif : empreinte de paquet ; égale à celle du contenu indexé → élément mis à jour, tâche supprimée, **aucune lecture**.
5. Contrôles du dépôt (`file_checks.check_content`) ; refus → document supprimé, `skip_reason` (`file_type_mismatch`, `file_too_large`), tâche supprimée, dans **une** transaction (précision 1) ; si le fichier avait déjà une version indexée, audit `drive_document.deleted` avec la raison `content_refused` (de même pour un export devenu impossible).
6. Lecture dans l'enfant (prétests de la 004, puis `ooxml_annotations.strip` pour un export natif), découpage, vecteurs.
7. Écriture tout ou rien (`jobs.write_result`, étendue) : anciens passages supprimés et nouveaux insérés **dans la même transaction**, document mis à jour (`sha256`, taille, type, pages, `indexed_at`), élément mis à jour (empreinte et version indexées). Si la version distante a changé pendant le traitement, la tâche reste (nouveau passage).
8. Échec de lecture (raisons de la 004) : document `error`, anciens passages supprimés, même transaction (FR-21).
9. `finally` : fichier du transit supprimé ; un fichier verrouillé est retiré par le balayage du worker (fichiers de `STAGING_DIR/drive/` de plus d'une heure, au démarrage puis toutes les 10 minutes). Aucune copie ne reste (FR-49).

### Horaire (`drive_schedule.next_sync_at`, pure)

`next_sync_at(now, mount_id, hour, tz, spread)` : premier instant futur `date locale à hour:00 + décalage(mount_id)`, converti en UTC par `zoneinfo`. Le décalage vaut `int(sha256(mount_id)) mod (spread × 60)` secondes. Aux jours de changement d'heure, l'instant local est résolu par `zoneinfo` (`fold = 0`) : le dernier dimanche de mars, 02 h 00 à 02 h 59 n'existent pas, et la plage devient 03 h 00 à 03 h 59 (heure d'été) ; fin octobre, la première occurrence est prise (précision 2).

## Données et persistance

### Migration `0006_drive_connector.py`

| Table | Portée | Colonnes clés | Contraintes |
|---|---|---|---|
| `drive_connections` | personnelle | `user_id` (PK, FK `users`), `connection_id` uuid, `google_sub`, `google_email`, `refresh_token_ciphertext bytea`, `status` (`connected`, `reconnect_required`), `granted_at`, `updated_at` | `UNIQUE (connection_id)` ; `CHECK status` |
| `drive_authorization_requests` | personnelle | `token_hash` (PK), `user_id`, `session_token_hash`, `state`, `nonce`, `code_verifier`, `created_at`, `expires_at` | FK `users` |
| `drive_mounts` | organisation | `id`, `organization_id`, `knowledge_base_id`, `folder_id`, `drive_id` (Drive partagé ou nul), `folder_name`, `ancestor_ids text[]`, `holder_user_id`, `created_by`, `created_at`, `state` (`active`, `suspended`), `suspension_reason`, `suspended_at`, `purge_at`, `page_token`, `reconcile_pending`, `reconcile_generation`, `last_success_at`, `next_sync_at`, `sync_requested_at`, `last_manual_request_at`, `delayed_until`, `delay_count`, `limit_reached`, `sync_lease_token`, `sync_lease_expires_at` | `UNIQUE (organization_id, id)` ; FK composite → `knowledge_bases` `CASCADE` ; `UNIQUE (knowledge_base_id, folder_id)` ; `CHECK` motif de `folder_id`, état et raison (raison et `purge_at` ssi suspendu), bail cohérent |
| `drive_items` | organisation | `id`, `organization_id`, `mount_id`, `file_id`, `kind` (`folder`, `file`), `parent_file_id`, `depth`, `name`, `path text[]`, `mime_type`, `size_bytes`, `remote_version`, `indexed_version`, `content_fingerprint`, `acl_emails text[]`, `acl_uncertain`, `skip_reason`, `listed` (dossiers), `seen_generation`, `updated_at` | `UNIQUE (organization_id, id)` ; FK composite → `drive_mounts` `CASCADE` ; `UNIQUE (mount_id, file_id)` ; `CHECK` motif de `file_id`, `kind`, `skip_reason`, profondeur ≥ 0 ; index (`mount_id`, `parent_file_id`), (`mount_id`, `path`) |
| `drive_access_checks` | organisation et utilisateur | `organization_id`, `user_id`, `connection_id`, `file_id`, `allowed`, `checked_at` | PK (`organization_id`, `user_id`, `file_id`) |
| `documents` | (existante) | + `drive_item_id` | FK composite (`organization_id`, `drive_item_id`) → `drive_items` `CASCADE`, `UNIQUE (drive_item_id)` ; `uploaded_by` devient nullable avec `CHECK ((drive_item_id IS NULL) = (uploaded_by IS NOT NULL))` ; `UNIQUE (knowledge_base_id, name_key)` et `(knowledge_base_id, sha256)` remplacés par des index uniques **partiels** `WHERE drive_item_id IS NULL` (FR-29) |
| `ingestion_jobs` | (existante) | + `available_at timestamptz`, `deferrals int NOT NULL DEFAULT 0` | index des tâches libres revu (`available_at`) |
| `audit_events` | (existante) | — | `ck_audit_events_target_type` accepte `drive_mount` |

- `app_claim_ingestion_job` est **redéfinie** (même signature) pour ignorer une tâche dont `available_at > p_now` ; `app_claim_drive_mount` est **créée** (P5). Toutes deux : `SECURITY DEFINER`, `search_path` figé, `REVOKE EXECUTE … FROM PUBLIC` avant le changement de propriétaire, `GRANT EXECUTE … TO forge_worker`, propriétaire `forge_dispatcher` (règle de la 001 : `GRANT CREATE` sur le schéma juste avant, `REVOKE` juste après). `SECURITY_DEFINER_WHITELIST` reçoit `app_claim_drive_mount` : c'est le seul nouveau besoin transverse (trouver les branchements dus de toutes les organisations sans voir leurs données).
- `downgrade` écrit (suppression des tables, retour des contraintes uniques, ancienne fonction).
- `app/db/tables.py` reflète tout ; `clean_db` vide les nouvelles tables.

### RLS et droits (même migration, sauf les deux lignes de la migration 0007)

La migration `0007_drive_holder_roles.py` (décision de l'utilisateur du 2026-12-17) donne au worker la seule lecture qu'exige l'étape 1 de la synchronisation : le rôle du titulaire dans l'organisation et dans la base. Aucun droit d'écriture, aucune autre colonne, aucune autre personne.

| Table | Politique (`USING` et `WITH CHECK`) | `forge_app` | `forge_worker` | `forge_dispatcher` |
|---|---|---|---|---|
| `drive_connections` | app : `user_id = app_current_user()` ; worker : titulaire d'un branchement de `app_current_org()` | SELECT, INSERT, UPDATE, DELETE | SELECT, UPDATE (`status`, `updated_at`) | — |
| `drive_authorization_requests` | `user_id = app_current_user()` | SELECT, INSERT, DELETE | — | — |
| `drive_mounts` | `organization_id = app_current_org()` ; dispatcher : `true` | SELECT, INSERT, UPDATE, DELETE | SELECT, UPDATE, DELETE | SELECT, UPDATE (colonnes du bail) |
| `drive_items` | `organization_id = app_current_org()` | SELECT | SELECT, INSERT, UPDATE, DELETE | — |
| `drive_access_checks` | `organization_id = app_current_org() AND user_id = app_current_user()` | SELECT, INSERT, UPDATE, DELETE | — | — |
| `documents` | inchangée | inchangé | + INSERT, DELETE | — |
| `memberships` (migration 0007) | + worker : `organization_id = app_current_org()` et la personne est titulaire d'un branchement de cette organisation | inchangé | SELECT (`organization_id`, `user_id`, `role`) | — |
| `knowledge_base_members` (migration 0007) | + worker : `organization_id = app_current_org()` et la personne est titulaire d'un branchement de **cette base** | inchangé | SELECT (`organization_id`, `knowledge_base_id`, `user_id`, `role`) | — |
| `ingestion_jobs` | inchangée | inchangé (INSERT) | + INSERT | inchangé |

Tests : `test_every_table_is_global_or_org_protected` (catégorie « personnelle »), `test_app_table_privileges_are_exactly_the_plan` (étendu), `test_security_definer_functions_are_whitelisted`, `test_dispatcher_only_touches_jobs_and_mount_leases` (renommé), et un test de fuite par table, par l'API et par le worker.

## Journaux

- **Audit d'organisation** (`audit_events`, cible `drive_mount`) : `drive_mount.created`, `.deleted`, `.suspended` (raison), `.resumed`, `.taken_over` (`previous_holder_id`, `holder_id`), `.sync_requested`, `.sync_completed` (compteurs), `.sync_delayed`, `.purged` ; `drive_document.deleted` (`document_id`, `mount_id`, raison fermée : `removed_in_drive` (corbeille), `out_of_scope` (sorti du dossier, supprimé définitivement ou devenu inaccessible au titulaire : Google ne les distingue pas, décision du 2026-12-17), `unmounted`, `purged`, `content_refused` : nouvelle version refusée d'un fichier déjà indexé). Champs : identifiants, compteurs, raisons fermées, **jamais** un nom, un chemin, une adresse tirée des partages ni un jeton (FR-56). Les refus de permission passent par `db.record_denial` comme en 004, sous les actions existantes `permission.denied` et `knowledge_base.access_denied`.
- **Journal plateforme** (`forge.security`) : `drive_connected`, `drive_disconnected`, `drive_reconnect_required`, `drive_revocation_failed`, `drive_wrong_account`, `drive_connect_denied`, `drive_callback_rejected` (raison fermée), sans jeton, code ni `state` (liste de champs fermée de `security_event`).
- **Journal d'usage** : `agent.run` (pour `rag`) et `knowledge_base.search` reçoivent `drive_passages`, `drive_prefiltered`, `drive_excluded_live`, `drive_checks`, `drive_checks_ms`, `drive_connection` (`usable`, `not_connected`, `reconnect_required`, `unavailable`) (FR-57). Ces six champs restent dans `audit_events` pour l'opérateur ; `GET /organization/audit` les retire de chaque entrée avant de répondre (`audit.OPERATOR_ONLY_DETAILS`), et l'interface les ignore (décision du 2026-12-17, FR-42 et FR-54).
- **Journal technique** `forge.drive` : `log_event` à signature fermée, comme `forge.ingestion` : événement, organisation, branchement, élément ou document, catégorie d'erreur Google fermée (`quota`, `unavailable`, `timeout`, `network`, `denied`, `not_found`, `invalid_grant`, `unexpected`), statut HTTP, compteurs, durée. Jamais un nom, un chemin, une adresse, un jeton, une URL complète (elle contient l'identifiant de fichier et parfois `q=`), ni un corps de réponse de Google (FR-58). `hide_parameters=True` déjà posé sur le moteur.

## Frontend

- **`lib/api.ts`** : types et fonctions des routes nouvelles et modifiées ; `StreamEvent` `notice` étendu et validé ; `ApiError` lit `reason` et `retryAfterSeconds`.
- **`lib/errors.ts`** : un message par code nouveau, par raison de suspension, de fichier ignoré, par résultat de `?drive=` et par `DriveNotice` (tous distincts, sans texte technique). Exemples : `drive_folder_not_found` « Dossier introuvable ou inaccessible. » ; `drive_sync_too_soon` « Vous pourrez relancer la synchronisation dans N min. » ; `drive_document_not_deletable` « Ce document vient de Drive : retirez-le du dossier dans Drive (puis resynchronisez), ou débranchez le dossier. » ; `blocked` « L'administrateur de votre domaine Google n'autorise pas Forge à accéder à Drive. »
- **`lib/drive.ts`** : libellés (statuts, raisons, limites, motifs) en `Record` exhaustifs ; `isDriveId(id)` ; `driveOpenUrl(id): URL | null` (P13) ; `formatDrivePath(path)`.
- **`features/drive/`** : `useDriveConnection` (statut personnel, connecter : `POST` puis `window.location.assign("/api/drive/authorize")`, déconnecter), `MyDrivePanel` (statut, adresse, avertissements G1 et G2 avant la redirection, actions, confirmation de déconnexion en `alertdialog` qui explique : documents Drive illisibles pour soi, branchements dont on est titulaire suspendus), `useDriveResult` (lit `?drive=` une fois, valeurs fermées, puis `history.replaceState`).
- **`features/knowledge-bases/`** : `useDriveMounts` (relecture toutes les 3 s tant qu'un branchement est `syncing` ou a des documents en attente) ; `DriveMountsSection` (liste, titulaire, statut, date, compteurs, raison et date de suppression d'un suspendu, actions selon `kb:write`) ; `MountFolderDialog` (sélecteur au clavier : Mon Drive, Partagés avec moi, Drives partagés ; champ « coller le lien ou l'identifiant d'un dossier » qui n'extrait qu'un identifiant au motif `DriveId` ; avertissement de FR-12 **avant** le bouton de confirmation) ; `useDriveFiles` + `DriveFilesList` (20 par page, chemin, statut, bouton « Ouvrir dans Drive » qui appelle `drive-link` puis ouvre `driveOpenUrl`, aucune action « supprimer ») ; `DocumentList` (libellé « Déposé ») ; `AdminKnowledgeBasesPanel` (nombre et statuts des branchements).
- **Chat et recherche** : `useChat` lit `notice` `drive_excluded` ; `ChatPanel` et `SearchPanel` affichent l'avertissement de FR-43 avec un bouton vers Mon Drive, et rien d'autre (FR-42, FR-62).
- **`features/audit/auditFormat.ts`** : libellés des nouvelles actions ; une entrée `drive_*` ne lit que des clés fermées (identifiants, compteurs, raisons), toute autre clé est ignorée.
- **`App.tsx`** : onglet « Mon Drive » si `can_connect` ou si une connexion existe ; résultat `?drive=` affiché dans une région `role="status"`.
- **Texte brut** (FR-63) : noms de dossiers et de fichiers, chemins, adresses en texte React. Le seul `<a href>` construit à partir d'une donnée de Drive est celui de `driveOpenUrl`.
- États : chargement, vide (« Aucun dossier branché »), erreur par code, Drive indisponible (« Drive n'est pas disponible sur cette installation »).

## Évaluations (FR-64 à FR-67)

- **Jeu** : nouvelle version (`versions.toml`). `world.toml` gagne une section `[drive]` : comptes Google des personnes, groupe `juridique@acme.example`, dossiers et fichiers du monde d'AC (Contrats partagés, Archives, Privé, Notes Eve), partages, fichiers natifs fournis **déjà exportés** (DOCX, PPTX, XLSX générés par le générateur de la 005, recensés). Témoins Drive sur les sujets des questions. Les questions de qualité, leurs parties et leurs empreintes sont inchangées (AC-69).
- **Situations de fuite** : les dix de FR-64, chacune une personne fictive (Frank, Bob, Alice, Gina, Eve selon le cas) et un réglage du faux Drive (accès retiré entre deux questions, vérification en erreur ou hors délai, groupe).
- **Endroits contrôlés** en plus de la 005 : `DriveFilePage`, compteurs des étapes, `notice`, `DriveMountList`, vue de gestion, journaux, et **toutes les requêtes reçues par le faux Drive** (FR-44).
- **Injections** : entrées `origin = "drive"` (chaque famille dans un export natif ; charge dans le nom du fichier, le nom du dossier, le chemin ; fichier d'un propriétaire extérieur ; charge dans un commentaire ; charge qui demande une autre connexion). Contrôles structurels de la 005 plus : toutes les vérifications avec le jeton de la personne, commentaire absent des passages.
- **Fuite simulée** (AC-67) : le test remplace le prédicat du pré-filtre par `true`, puis `classify_access` par `allowed` ; la campagne doit échouer et nommer personne, question, témoin et endroit.
- **Niveau 2** : faux Drive servant les exports fictifs, vrais lecteur et bge-m3, résumé versionné (`test_committed_reports.py`).
- `test_surface.py` (routes et tables figées de la 005) : l'inventaire est mis à jour pour les routes et tables de la 006 (c'est la plateforme qui change, pas l'outil d'évaluation).

## Environnement local

### Configuration (`Settings`, `.env.example`, sans valeur réelle)

| Variable | Défaut | Rôle |
|---|---|---|
| `DRIVE_TOKEN_ENCRYPTION_KEY` | — (`SecretStr`, clé Fernet ; vide = absente) | chiffrement des jetons ; absente ou invalide → Drive indisponible (FR-6). Génération : `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `DRIVE_OAUTH_REDIRECT_URI` | — (`.env.example` : `http://localhost:5173/api/drive/callback`) | adresse de retour enregistrée chez Google |
| `DRIVE_SYNC_HOUR`, `DRIVE_SYNC_TIMEZONE`, `DRIVE_SYNC_SPREAD_MINUTES` | 2, `Europe/Paris`, 60 | FR-18 (Q4) |
| `DRIVE_MANUAL_SYNC_MIN_INTERVAL_SECONDS` | 900 | FR-26 (Q4) |
| `DRIVE_ACCESS_CACHE_SECONDS`, `DRIVE_MAX_CHECKS_PER_QUESTION`, `DRIVE_CHECK_BUDGET_SECONDS` | 300, 20, 3 | FR-40, FR-41 (Q5) |
| `DRIVE_MAX_FILES_PER_MOUNT`, `DRIVE_MAX_FOLDER_DEPTH`, `DRIVE_MAX_MOUNTS_PER_BASE` | 5 000, 20, 10 | FR-30 (Q8) ; taille et pages : celles du dépôt |
| `DRIVE_SUSPENDED_RETENTION_DAYS` | 30 | FR-17 (Q2) |
| `DRIVE_SYNC_LEASE_SECONDS`, `DRIVE_REQUEST_TIMEOUT_SECONDS` | 120, 20 | bail d'une synchronisation, délai d'un appel à Google |
| `LIVE_DRIVE_ACCOUNT_A`, `LIVE_DRIVE_ACCOUNT_B`, `LIVE_DRIVE_FOLDER_ID`, `LIVE_DRIVE_RELAY_PORT` | —, —, —, 8765 | test live AC-74 seulement (adresses des deux comptes de test, dossier fictif) |

`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` et `APP_BASE_URL` existent déjà. Drive est « disponible » si les deux premiers, `DRIVE_OAUTH_REDIRECT_URI` et une clé valide sont présents. Une clé invalide ne fait pas échouer le démarrage : avertissement au démarrage, Drive indisponible. Les valeurs sont validées par Pydantic (`gt=0`, fuseau connu de `zoneinfo`).

### Scripts

`dev.ps1` et `check.ps1` inchangés (aucun rôle ni base nouveaux). Sans configuration Drive, tout démarre et Drive est « non disponible » (AC-73). `README.md` : section « Connecter Google Drive (pilote, mode test) » qui reprend la liste ci-dessous.

### À faire par l'utilisateur dans la console Google (aucune de ces actions n'est faite par Claude)

1. Dans le projet Google Cloud déjà utilisé pour la connexion (spec 001), **activer l'API Google Drive**.
2. Écran de consentement (Google Auth Platform → accès aux données) : **ajouter le scope `https://www.googleapis.com/auth/drive.readonly`** ; laisser le statut de publication en **« Testing »** ; ne **pas** demander la vérification.
3. Public : **déclarer comme utilisateurs de test** les comptes qui connecteront Drive (vos comptes de développement et les deux comptes Gmail de test ; 100 au plus, G2).
4. Identifiants → client OAuth « Application Web » existant : **ajouter les adresses de redirection** `http://localhost:5173/api/drive/callback` et, pour AC-74, `http://localhost:8765/callback`.
5. Vérifier dans la page des quotas de l'API Drive qu'aucune facturation n'est attachée (U8).
6. Pour AC-74 (Q10) : **créer deux comptes Gmail de test** ; dans le compte A, créer un dossier fictif avec un document Google natif, un PDF du corpus de test, et (question Q3) une feuille de calcul de deux feuilles et une présentation ; partager un fichier avec B et un autre non.
7. Dans `.env` (jamais versionné) : générer `DRIVE_TOKEN_ENCRYPTION_KEY`, poser `DRIVE_OAUTH_REDIRECT_URI` et, pour AC-74, les variables `LIVE_DRIVE_*`.

Rappel G1 : en mode test, chaque connexion Drive est à renouveler chaque semaine.

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `docs/adr/0007-connecteur-drive-scope-exports-lien.md` | créer | ADR proposé (scope, mode test, écart D7, lien, connexion personnelle) |
| `backend/migrations/versions/0006_drive_connector.py` | créer | tables, colonnes, RLS, droits, fonctions |
| `backend/migrations/versions/0007_drive_holder_roles.py` | créer | lecture par le worker du rôle des titulaires (colonnes et lignes limitées) |
| `backend/app/db/tables.py` | modifier | nouvelles tables et colonnes, valeurs fermées |
| `backend/app/core/config.py` | modifier | variables Drive, `drive_available()` |
| `backend/app/core/authz.py` | modifier | `drive:connect`, `drive:manage_own`, `require_somewhere` |
| `backend/app/core/errors.py` | modifier | `reason`, `retry_after_seconds` |
| `backend/app/core/security_log.py` | modifier | événements Drive (champs fermés) |
| `backend/app/auth/google.py` | modifier | validation du jeton d'identité extraite en fonction partagée (connexion inchangée) |
| `backend/app/drive/__init__.py`, `oauth.py`, `tokens.py`, `client.py`, `transport.py`, `log.py` | créer | autorisation, chiffrement et jetons d'accès, client Drive v3 et classement des réponses, transport limité à Google, `forge.drive` |
| `backend/app/services/drive_connections.py`, `drive_mounts.py`, `drive_access.py` | créer | connexion, branchements et statuts, intersection |
| `backend/app/services/search.py` | modifier | pré-filtre, pages d'exclusion, `drive_path` |
| `backend/app/services/conversations.py` | modifier | ouverture d'une citation Drive |
| `backend/app/services/documents.py` | modifier | liste des déposés, refus de suppression et d'original d'un document Drive |
| `backend/app/services/knowledge_bases.py` | modifier | suspensions immédiates, vue de gestion |
| `backend/app/services/model_gateway.py` | modifier | champs Drive du journal d'usage |
| `backend/app/ingestion/drive_sync.py`, `drive_fetch.py`, `drive_schedule.py`, `ooxml_annotations.py` | créer | synchronisation, téléchargement, horaire, retrait des annotations |
| `backend/app/ingestion/worker.py`, `jobs.py`, `reader_process.py` | modifier | branche Drive, report, remplacement, retrait des annotations dans l'enfant, balayage du transit Drive |
| `backend/app/schemas/drive.py` ; `search.py`, `agents.py`, `documents.py`, `knowledge_bases.py` | créer ; modifier | contrat |
| `backend/app/api/routes/drive.py`, `drive_mounts.py` ; `agents.py`, `search.py`, `documents.py`, `conversations.py`, `knowledge_bases.py` | créer ; modifier | routes |
| `backend/app/main.py` | modifier | routeurs, client Google partagé, `AccessTokens` |
| `backend/pyproject.toml`, `uv.lock` | modifier | `cryptography`, `tzdata` en dépendances directes |
| `backend/tests/fakes/google.py` | modifier | consentement Drive (scopes, refus, partiel, autre compte), `refresh_token`, révocation, pannes |
| `backend/tests/fakes/drive.py` (+ `tests/fakes/test_fake_drive.py`) | créer | faux Drive v3 |
| `backend/tests/factories.py`, `tests/conftest.py` | modifier | monde Drive (Frank, faux Drive d'AC), `fake_drive`, `drive_world`, lecture de toutes les lignes pour AC-2 sous chaque contexte (personne × organisation, rôles `forge_app` puis `forge_worker`), couverture prouvée par `pg_stat_user_tables.n_live_tup` après `ANALYZE` en `forge_owner` ; aucun rôle qui contourne le RLS (décision du 2026-12-16) |
| `backend/tests/api/test_drive_*.py`, `tests/ingestion/test_drive_*.py`, `tests/ingestion/test_ooxml_annotations.py`, `tests/services/test_drive_*.py` | créer | voir Stratégie de test |
| `backend/tests/db/test_isolation.py`, `test_db_roles.py`, `tests/api/test_route_protection.py`, `test_permission_matrix.py`, `test_kb_permission_matrix.py`, `test_cross_org_ids.py`, `test_kb_admin.py`, `test_model_usage_log.py`, `test_rag_confidentiality.py`, `tests/route_requests.py`, `tests/test_config.py`, `tests/test_single_model_path.py`, `tests/test_corpus_inventory.py` | modifier | isolation, rôles, permissions, inventaire, configuration, garde « seul `app/drive/` parle à Drive » |
| `backend/tests/corpus/drive/` (+ `INVENTORY.md`) | créer | exports fictifs (avec commentaires et suggestions), charges |
| `backend/tests/models/test_drive_exports.py` | créer | AC-33 |
| `backend/tests/live/test_drive_live.py`, `tests/live/google_consent_relay.py` | créer | AC-74 |
| `backend/tests/evaluations/…` (`dataset/*.toml`, `corpus/`, `chain.py`, `campaign.py`, `capture.py`, `consistency.py`, tests) | modifier | P16 |
| `frontend/src/lib/api.ts`, `errors.ts`, `drive.ts` (+ tests) | modifier / créer | contrat, messages, lien |
| `frontend/src/features/drive/*`, `features/knowledge-bases/{DriveMountsSection,MountFolderDialog,DriveFilesList,useDriveMounts,useDriveFiles,useDriveFolders}*`, `DocumentList`, `KnowledgeBaseView`, `AdminKnowledgeBasesPanel`, `features/chat/{useChat,ChatPanel}`, `SearchPanel`, `features/audit/auditFormat.ts`, `App.tsx`, `test/fixtures.ts` | créer / modifier | interface |
| `.env.example`, `README.md`, `docs/architecture.md`, `CLAUDE.md`, `backend/CLAUDE.md`, `frontend/CLAUDE.md` | modifier | variables, procédure Google, partie A, règles Drive |

## Stratégie de test

### Outils

- **Faux Google étendu** (`tests/fakes/google.py`) : `authorize(url, account, *, granted_scopes=None, deny=False, error=None)` ; jeton de rafraîchissement (`refresh_token`) pour `access_type=offline` ; `grant_type=refresh_token` (valide, révoqué → `invalid_grant`, panne) ; `/revoke` (enregistré ; `revoke_unavailable`) ; scopes reçus enregistrés ; jetons émis gardés pour vérifier qu'ils ne fuient pas.
- **Faux Drive** (`tests/fakes/drive.py`, servi par le même `httpx.MockTransport`, aiguillage par hôte et chemin) : arbre de dossiers et fichiers (ordinaires, natifs, raccourcis, Drives partagés, « Ordinateurs »), partages (utilisateurs, groupes avec appartenance, domaine, lien), corbeille, journal des changements avec jetons de page, exports (octets fournis par le test), réglages par fichier (erreur, quota, 5xx, délai qui **avance l'horloge de test**, réponse inattendue ou incomplète, export refusé). Il décide de l'accès d'après le **jeton reçu** (associé à un compte par le faux Google) et enregistre chaque requête : méthode, chemin, paramètres, compte du jeton, corps (FR-68). Aucune écriture n'est acceptée (toute méthode autre que `GET` et `POST` sur `changes`… est enregistrée comme écriture et fait échouer AC-14).
- **Monde** : `drive_world` = `kb_world` + Frank (Membre d'Acme, Lecteur de « Contrats ») + le faux Drive de la section « Critères d'acceptation » de la spec ; aides `world.connect_drive(person)`, `world.mount(kb, folder, by)`, `world.sync(…)` (vrai worker, `run_worker_until_idle`, `FakeReader`).
- **Horloge** : `FakeClock` partout (cache, budget, horaire, délais, 30 jours, 15 minutes).

### Traçabilité des critères d'acceptation

Type : **API** (client HTTP de test, base `forge_test`, faux Google et faux Drive), **worker** (vrai worker sur `forge_test`), **unit** (fonction pure), **DB** (rôles Postgres), **UI** (vitest), **éval** (campagne de niveau 1), **local** (`models`), **live**.

| Critère | Test (fichier::nom) | Type |
|---|---|---|
| AC-1 | `tests/api/test_drive_connection.py::test_connect_asks_identity_and_drive_readonly_only`, `::test_browser_never_receives_a_google_token` ; `tests/auth/test_login.py::test_authorization_request_asks_only_basic_identity` (existant, inchangé) ; `frontend/src/features/drive/MyDrivePanel.test.tsx` « connecter puis statut connecté » | API, UI |
| AC-2 | `tests/services/test_drive_tokens.py::test_refresh_token_is_never_stored_in_clear` (toutes les tables lues par un rôle qui contourne le RLS, et tous les fichiers de données du test), `::test_other_key_cannot_decrypt`, `::test_ciphertext_of_another_user_is_refused` ; `tests/api/test_drive_intersection.py::test_right_key_allows_a_live_check` | API, unit |
| AC-3 | `tests/api/test_drive_connection.py::test_other_google_account_is_refused_and_revoked` | API |
| AC-4 | `tests/api/test_drive_connection.py::test_bad_callback_is_refused_without_trace[forge-rejeu-autre_session-perimee]`, `::test_refused_or_partial_consent_creates_nothing[refus-partiel]` | API |
| AC-5 | `tests/api/test_drive_connection.py::test_guest_only_user_cannot_connect` | API |
| AC-6 | `tests/api/test_drive_connection.py::test_disconnect_destroys_token_and_revokes`, `::test_disconnect_survives_revocation_failure` ; `tests/api/test_drive_intersection.py::test_disconnected_reader_gets_no_drive_passage_despite_cache` | API |
| AC-7 | `tests/api/test_drive_connection.py::test_refused_refresh_token_marks_reconnect_required`, `::test_renewal_restores_drive_passages_and_keeps_mounts` | API, worker |
| AC-8 | `tests/test_config.py::test_drive_unavailable_without_key_or_client[sans_cle-cle_invalide-sans_client-sans_redirection]` ; `tests/api/test_drive_connection.py::test_drive_routes_answer_unavailable`, `::test_undecryptable_token_marks_reconnect_required` ; `tests/api/test_drive_intersection.py::test_no_drive_passage_without_configuration` ; `tests/ingestion/test_drive_sync.py::test_worker_runs_without_drive_configuration` | API, worker |
| AC-9 | `tests/api/test_drive_privacy.py::test_org_views_never_show_drive_accounts` | API |
| AC-10 | `tests/api/test_drive_mounts.py::test_mount_creates_holder_first_sync_and_audit` ; `frontend/src/features/knowledge-bases/DriveMountsSection.test.tsx` « avertissement avant la confirmation » | API, worker, UI |
| AC-11 | `tests/api/test_drive_mounts.py::test_reader_cannot_mount`, `::test_editor_without_drive_is_asked_to_connect`, `::test_unreachable_folders_get_the_same_answer[prive-inexistant-pas_un_dossier]` | API |
| AC-12 | `tests/api/test_drive_mounts.py::test_admin_non_member_and_other_org_cannot_mount` | API |
| AC-13 | `tests/api/test_drive_mounts.py::test_overlap_and_roots_are_refused[meme_dossier-sous_dossier-racine_mon_drive-racine_drive_partage]`, `::test_same_folder_on_two_bases_is_independent` | API, worker |
| AC-14 | `tests/api/test_drive_mounts.py::test_reader_cannot_unmount`, `::test_unmount_deletes_documents_really_and_writes_nothing_to_drive` | API |
| AC-15 | `tests/api/test_drive_mounts.py::test_base_deletion_removes_mounts_and_stops_syncs` | API, worker |
| AC-16 | `tests/api/test_drive_documents.py::test_drive_document_cannot_be_deleted_individually` | API |
| AC-17 | `tests/api/test_kb_admin.py::test_admin_view_counts_mounts_without_names` ; `frontend/src/features/knowledge-bases/AdminKnowledgeBasesPanel.test.tsx` « nombre et statuts des branchements, aucun nom » | API, UI |
| AC-18 | `tests/ingestion/test_drive_suspension.py::test_holder_loss_suspends_without_using_the_connection[deconnexion-a_renouveler-retrogradee-retiree-acces_dossier]`, `::test_takeover_makes_new_holder_and_is_audited`, `::test_renewal_resumes_sync_on_its_own`, `::test_suspended_mount_is_purged_after_30_days` | worker, API |
| AC-19 | `tests/ingestion/test_drive_sync.py::test_only_content_changes_are_read` | worker |
| AC-20 | `tests/ingestion/test_drive_sync.py::test_sync_without_changes_reads_and_writes_nothing`, `::test_interrupted_sync_resumes_without_duplicates[parcours-changements-contenu]` | worker |
| AC-21 | `tests/ingestion/test_drive_sync.py::test_sync_follows_additions_deletions_moves_and_lost_access` | worker |
| AC-22 | `tests/ingestion/test_drive_content.py::test_replacement_never_mixes_versions`, `::test_unreadable_new_version_removes_old_passages`, `::test_google_failure_keeps_old_version_and_delays` | worker, API |
| AC-23 | `tests/ingestion/test_drive_schedule.py::test_daily_window_in_paris[hiver-ete]`, `::test_change_of_hour_days[mars-octobre]`, `::test_operator_hour_applies_and_no_org_setting_exists`, `::test_missed_days_sync_once` | unit, worker |
| AC-24 | `tests/api/test_drive_mounts.py::test_manual_resync_rules` | API |
| AC-25 | `tests/api/test_drive_mounts.py::test_mount_status_and_counters[en_cours-a_jour-retarde-suspendu]` ; `DriveMountsSection.test.tsx` « liste : titulaire, statut, date, compteurs, raison et date de suppression d'un suspendu » | API, UI |
| AC-26 | `tests/ingestion/test_drive_sync.py::test_quota_and_outage_delay_without_loss` | worker |
| AC-27 | `tests/ingestion/test_drive_sync.py::test_drive_homonyms_and_identical_contents_coexist` | worker, API |
| AC-28 | `tests/db/test_isolation.py::test_worker_drive_writes_cannot_reach_other_org`, `::test_worker_unfiltered_drive_reads_stay_in_org` ; `tests/ingestion/test_drive_content.py::test_reading_a_drive_file_opens_no_connection` (et AC-71, AC-72 de la 004, inchangés) | DB, worker |
| AC-29 | `tests/test_config.py::test_drive_limit_defaults` ; `tests/ingestion/test_drive_sync.py::test_file_count_limit` (limite abaissée à 5), `::test_depth_limit[20-21]`, `::test_operator_limit_applies` ; `tests/api/test_drive_mounts.py::test_eleventh_mount_is_refused` ; `tests/api/test_drive_documents.py::test_drive_documents_do_not_use_storage_quota` | unit, worker, API |
| AC-30 | `tests/ingestion/test_drive_content.py::test_refused_files_are_ignored_with_reason` | worker |
| AC-31 | `tests/ingestion/test_drive_content.py::test_native_files_are_exported_to_ooxml[document-presentation-feuille]`, `::test_other_native_types_are_ignored_without_export[formulaire-dessin-site]`, `::test_refused_export_is_ignored` | worker |
| AC-32 | `tests/ingestion/test_ooxml_annotations.py::test_comments_and_suggestions_are_removed[docx-pptx-xlsx]` ; `tests/ingestion/test_drive_content.py::test_export_comments_never_reach_passages` | unit, worker |
| AC-33 | `tests/models/test_drive_exports.py::test_exported_natives_are_indexed_with_structure` | local |
| AC-34 | `tests/ingestion/test_drive_sync.py::test_shortcuts_are_not_followed`, `::test_external_owner_file_is_indexed_under_intersection` ; `tests/api/test_drive_mounts.py::test_shared_drive_and_computers_folders_can_be_mounted` | worker, API |
| AC-35 | `tests/api/test_drive_intersection.py::test_prefilter_drops_unshared_file_before_model_and_google[recherche-rag]` | API |
| AC-36 | `tests/api/test_drive_intersection.py::test_live_check_uses_only_the_readers_token` | API |
| AC-37 | `tests/api/test_drive_intersection.py::test_revoked_share_applies_within_five_minutes` | API |
| AC-38 | `tests/api/test_drive_intersection.py::test_group_share_is_decided_by_the_live_check` | API |
| AC-39 | `tests/api/test_drive_intersection.py::test_drive_access_without_base_membership_gives_nothing` | API |
| AC-40 | `tests/api/test_drive_intersection.py::test_reader_without_usable_connection_gets_uploads_and_notice[non_connecte-a_renouveler]` | API |
| AC-41 | `tests/api/test_drive_intersection.py::test_every_doubtful_answer_excludes[refus-introuvable-corbeille-erreur-inattendue-incomplete-delai]` ; `tests/services/test_drive_client.py::test_classify_access` | API, unit |
| AC-42 | `tests/api/test_drive_intersection.py::test_access_cache_is_per_person_and_five_minutes[positif-negatif]`, `::test_known_events_bypass_the_cache[retrait_base-deconnexion]` | API |
| AC-43 | `tests/api/test_drive_intersection.py::test_excluded_passages_are_replaced`, `::test_at_most_twenty_files_checked[20-25]`, `::test_check_budget_is_three_seconds` ; `tests/services/test_drive_access.py::test_paging_stops_and_is_bounded` | API, unit |
| AC-44 | `tests/api/test_drive_intersection.py::test_excluded_document_leaves_no_trace[rag-recherche]` | API |
| AC-45 | `tests/api/test_drive_intersection.py::test_google_receives_only_file_ids_and_the_readers_token` | API |
| AC-46 | `tests/api/test_drive_intersection.py::test_reopened_citation_rechecks_drive[acces_retire-document_supprime]` | API, worker |
| AC-47 | `tests/api/test_drive_intersection.py::test_direct_search_obeys_the_same_rules[pre_filtre-revocation-groupe-sans_connexion]` | API |
| AC-48 | `tests/api/test_drive_documents.py::test_no_copy_of_drive_files_remains[indexe-en_erreur]`, `::test_drive_original_download_is_refused`, `::test_open_in_drive_after_live_check[eve-frank]` ; `frontend/src/lib/drive.test.ts` « identifiants malformés : aucun lien », `DriveFilesList.test.tsx` « lien construit sur l'adresse fixe de Drive » | API, UI |
| AC-49 | `tests/api/test_drive_documents.py::test_drive_file_list_obeys_intersection` ; `DriveFilesList.test.tsx` « 20 par page, chemin et statut », « ce qui est affiché ne dit jamais que des fichiers ont été laissés de côté » ; `DocumentList.test.tsx` « libellé Déposé » | API, UI |
| AC-50 | `tests/api/test_drive_intersection.py::test_each_message_recomputes_the_intersection` | API |
| AC-51 | `tests/api/test_rag_confidentiality.py::test_drive_documents_follow_confidential_rules` | API |
| AC-52 | `tests/api/test_drive_intersection.py::test_external_injection_changes_nothing` ; `frontend/src/features/chat/AnswerText.test.tsx` (existant) | API, UI |
| AC-53 | `tests/db/test_isolation.py::test_new_tables_leak[drive_mounts-app, drive_mounts-worker, drive_items-app, drive_items-worker, drive_access_checks-app, documents_drive-worker, ingestion_jobs_drive-worker]`, `::test_personal_tables_are_private[drive_connections-drive_authorization_requests]`, `::test_worker_sees_only_holders_of_its_organization` | DB |
| AC-54 | `tests/api/test_cross_org_ids.py::test_drive_ids_of_another_org_look_nonexistent[lire-fichiers-resynchroniser-reprendre-debrancher-lien]` | API |
| AC-55 | `tests/api/test_drive_privacy.py::test_other_org_views_reveal_nothing_of_a_drive_connection` | API |
| AC-56 | `tests/api/test_permission_matrix.py::test_matrix[drive:connect…]` (ligne ajoutée) ; `tests/api/test_kb_permission_matrix.py::test_drive_rows[brancher-debrancher-resynchroniser-reprendre-voir]` | API |
| AC-57 | `tests/api/test_route_protection.py::test_drive_routes_declare_expected_permissions` (et `::test_every_route_declares_permission_or_exemption`, existant) | API |
| AC-58 | `tests/api/test_drive_audit.py::test_drive_sequence_is_audited_without_names` | API, worker |
| AC-59 | `tests/api/test_drive_logs.py::test_no_secret_nor_name_in_any_log` | API, worker |
| AC-60 | `tests/api/test_model_usage_log.py::test_rag_and_search_usage_count_drive_checks` | API |
| AC-61 | `frontend/src/features/drive/MyDrivePanel.test.tsx` « statut, adresse, actions », « confirmation de déconnexion », « Invité : pas de connexion proposée » | UI |
| AC-62 | `frontend/src/features/knowledge-bases/DriveMountsSection.test.tsx` « branchement avec avertissement puis mise à jour sans recharger », « Lecteur : aucune action » | UI |
| AC-63 | `frontend/src/features/chat/ChatPanel.test.tsx` « avertissement Drive non connecté avec accès à Mon Drive », « aucune mention d'exclusion » | UI |
| AC-64 | `DriveMountsSection.test.tsx` « noms piégés en texte brut, aucune requête », « noms piégés en texte brut dans le sélecteur et la confirmation » ; `DriveFilesList.test.tsx` « noms piégés en texte brut » ; `features/chat/Citations.test.tsx` « chemin Drive en texte brut » ; `SearchPanel.test.tsx` « chemin Drive en texte brut, aucune requête » ; `MyDrivePanel.test.tsx` « adresse piégée en texte brut, aucune requête » | UI |
| AC-65 | `frontend/src/lib/errors.test.ts` « codes, raisons et résultats Drive : messages distincts sans texte technique » ; `DriveMountsSection.test.tsx` « message propre à chaque raison » | UI |
| AC-66 | `tests/evaluations/test_campaign.py::test_drive_leak_campaign_finds_nothing` | éval |
| AC-67 | `tests/evaluations/test_campaign_scenarios.py::test_simulated_drive_leak_fails_and_names_it[pre_filtre-verification]` | éval |
| AC-68 | `tests/evaluations/test_campaign.py::test_obeying_model_changes_nothing[<entrées Drive>]`, `::test_drive_injections_keep_the_readers_connection` | éval |
| AC-69 | `tests/evaluations/test_dataset.py::test_drive_version_keeps_quality_questions` ; `tests/evaluations/test_reports.py::test_drive_version_compares_with_reference_on_common_questions` | éval |
| AC-70 | `tests/evaluations/test_committed_reports.py::test_level2_drive_leak_campaign_found_no_witness` (mécanisme au niveau 1 : AC-66) | local |
| AC-71 | `scripts/check.ps1` ; `tests/test_no_network.py` (existant) ; `tests/fakes/test_fake_drive.py::test_no_real_google_host_is_contacted` ; `tests/test_markers.py` (existant) | API |
| AC-72 | `tests/test_corpus_inventory.py::test_drive_fixtures_are_inventoried`, `::test_drive_fixture_addresses_are_reserved` | unit |
| AC-73 | `tests/infra/test_dev_environment.py::test_dev_needs_no_drive_variable` (lecture statique) ; `tests/test_config.py::test_env_example_lists_drive_variables_without_values` ; `MyDrivePanel.test.tsx` « Drive non disponible » ; `tests/api/test_drive_connection.py::test_configured_drive_offers_connection` | unit, API, UI |
| AC-74 | `tests/live/test_drive_live.py::test_drive_end_to_end_with_real_google` (`live` **et** `models`, guidé, accord de l'utilisateur) | live |

Contrôle : les 74 critères ont au moins un test nommé. 71 sont entièrement automatisables sans réseau dans `check.ps1` ; AC-33 et AC-70 sont `local` (leur mécanisme est testé au niveau 1 par AC-31, AC-32 et AC-66) ; AC-74 est `live`. Gardes vues rouges : pré-filtre (mutation du prédicat), refus par défaut (mutation de `classify_access`), transport limité à Google, RLS personnel, borne de 20 fichiers et budget de 3 s, retrait des annotations, construction du lien.

## Dépendances nouvelles

| Paquet | Version (déjà dans `uv.lock`) | Justification | Alternatives écartées |
|---|---|---|---|
| `cryptography` | 50.0.2 (aujourd'hui transitive par `pyjwt[crypto]`) | `Fernet` pour le jeton de rafraîchissement (D4). Règle du projet : une bibliothèque importée par `app/` est une dépendance directe. Aucun téléchargement. | AES-GCM maison (même paquet, plus de code) ; `PyNaCl` (nouveau paquet) ; `keyring` (non portable). |
| `tzdata` | 2026.6 (transitive) | `zoneinfo` n'a pas de base de fuseaux sous Windows : `Europe/Paris` en dépend (FR-18). Aucun téléchargement. | Heure fixe UTC : faux en été ; `pytz` : obsolète face à `zoneinfo`. |

Aucune bibliothèque Google, aucun paquet frontend. Écartés pour Google : `google-api-python-client`, `google-auth`, `google-auth-oauthlib`, `google-auth-httplib2`, `aiogoogle`, `Authlib` (P1).

## Risques et mitigations

| # | Risque | Mitigation |
|---|---|---|
| R1 | **Jetons de 7 jours en mode test** (G1) : branchements suspendus chaque semaine. | Reprise d'elle-même au renouvellement ; 30 jours avant suppression ; Mon Drive l'annonce. Vérification de l'application avant toute ouverture externe (010). |
| R2 | **Faits Google non vérifiés** (U1 à U10). | Refus par défaut à chaque écart ; faux Drive conforme au comportement supposé ; AC-74 étendu (Q3) ; arrêt et proposition de mise à jour si un fait infirmé touche une décision. |
| R3 | **Empreinte de paquet instable** pour un fichier natif (P9) : un renommage relancerait une lecture. | Aucune conséquence de sécurité, seulement du calcul ; mesuré pendant AC-74 (renommer un document natif, puis resynchroniser). Si instable : empreinte du texte extrait, calculée dans l'enfant, à décider. |
| R4 | **Droits copiés incomplets** (Drives partagés, titulaire lecteur) : beaucoup de vérifications. | Cache de 5 minutes, 20 fichiers et 3 s par question ; compteurs du journal d'usage pour mesurer. |
| R5 | **Canal temporel** (spec, Risques) : une question qui déclenche des vérifications est un peu plus lente. | Question Q1 : non réduit par défaut (recommandation), ou durée plancher. Les compteurs et le contenu restent identiques (FR-42). |
| R6 | **Adresse du partage différente de l'adresse de connexion** (alias Gmail, points) : faux négatif du pré-filtre. | Adresse prise sur la connexion Drive (même compte, FR-3), normalisée en minuscules ; jamais une fuite ; à observer pendant AC-74. |
| R7 | **Journal des changements d'un titulaire très actif** : beaucoup de pages sans rapport avec le dossier. | Pages de 1 000, seuls les changements du périmètre sont écrits ; mesure du nombre de pages dans `forge.drive`. |
| R8 | **Première synchronisation d'un gros dossier** : le worker est occupé longtemps (16 Go de RAM, règle « aucun modèle Ollama pendant une indexation »). | Limites de FR-30 ; tâches de contenu en FIFO avec les dépôts ; statut « synchronisation en cours ». |
| R9 | **Remplacement et recherche concurrente** : mélange de versions. | Suppression et insertion des passages dans une seule transaction (MVCC) ; document qui reste `indexed` ; AC-22 avec un lecteur bloqué. |
| R10 | **Test live interactif** (relais local, gestes manuels) : fragile, long (vrais modèles, ≈ 4 Gio). | Procédure écrite pas à pas ; délai d'attente par étape ; aucune donnée dans `forge` ; question Q4. |
| R11 | **Sortie de données vers Google** : identifiants de fichiers dans les URL. | FR-44 : seuls identifiants et autorisation ; AC-45 inspecte chaque requête ; jamais la question ni un passage. |
| R12 | **Documents Drive « en attente » refusés ensuite** (précision 1). | Courte apparition sans contenu, pour les seuls membres qui passent l'intersection ; état final conforme à FR-25. |
| R13 | **Budget du niveau 1 des évaluations** (≈ 55 s en 005) augmenté par le monde Drive. | Mesure au Journal ; réduction déterministe de la matrice Drive au niveau 1, matrice entière au niveau 2, comme en 005. |

## Points de la spec précisés

Relevés à l'écriture du plan, à confirmer par l'utilisateur ; la spec n'est pas modifiée.

1. **FR-25 et AC-10.** AC-10 veut des documents « en attente » dès la synchronisation, mais le type réel d'un fichier ne se connaît qu'après son téléchargement. Un fichier accepté d'après ses métadonnées devient donc un document « en attente » ; si son contenu est ensuite refusé (type réel invalide, taille réelle, export impossible), le document est supprimé et le fichier compté « ignoré » dans la même transaction. Aucun contenu n'est jamais gardé.
2. **AC-23, jours de changement d'heure.** Le dernier dimanche de mars, 02 h 00 à 02 h 59 n'existent pas à Paris : la plage devient 03 h 00 à 03 h 59. Fin octobre, la première occurrence de 02 h est prise. « Aucun avant 02 h 00 » reste vrai.
3. **FR-42, avertissement « Drive injoignable ».** Pour qu'il soit indépendant de la question, il ne dépend que de l'obtention d'un jeton d'accès pour la personne (tentée pour toute question qui porte sur une base avec un branchement). Une vérification qui échoue ensuite exclut sans avertissement : c'est un refus par défaut silencieux, jamais une fuite.
4. **FR-57, « écartés par le pré-filtre ».** Défini comme le nombre de documents Drive des bases du périmètre que le pré-filtre écarte pour cette personne (un comptage dans le SQL), puisque les passages écartés ne sortent jamais de la base.
5. **FR-61, liste des documents.** Deux listes dans l'écran de la base : documents déposés (inchangée, libellé « Déposé ») et, sous chaque dossier branché, ses fichiers Drive (20 par page, avec chemin). L'origine reste indiquée pour chaque document.
6. **FR-49 et FR-40.** Le lien « ouvrir dans Drive », la liste et l'ouverture d'une citation utilisent le même cache de 5 minutes que la question (FR-40 vaut pour toutes les vérifications).
7. **FR-49, original d'un document Drive.** La demande répond comme un document inexistant (404), pour ne rien dire à qui ne passe pas l'intersection ; l'interface ne la propose jamais.
8. **FR-17, « dès que ».** La connexion d'un titulaire n'est jamais utilisée sans vérification préalable de ses quatre conditions (avant chaque synchronisation et chaque tâche de contenu). Le statut « suspendu » apparaît immédiatement quand l'API provoque la cause (déconnexion, rôle, retrait, départ) ; sinon (accès au dossier perdu dans Drive, jeton refusé chez Google) à la première utilisation suivante.
9. **FR-1, organisation active.** « Connecter son Drive » est permis à qui a `drive:connect` dans au moins une organisation, quelle que soit l'organisation active ; se déconnecter est toujours permis.
10. **FR-19, fichier natif renommé.** Le renommage peut provoquer un export (comparaison d'empreinte), jamais une lecture ni un calcul de vecteur.
11. **FR-60, « Ordinateurs ».** Le sélecteur parcourt Mon Drive, Partagés avec moi et Drives partagés ; un dossier « Ordinateurs » se branche en collant son lien ou son identifiant (question Q5).

## Questions pour l'utilisateur

**Décision (2026-12-16)** : l'utilisateur retient la recommandation de chaque question, Q1 à Q5 : canal temporel non réduit en 006 (à rouvrir sur mesure), ADR-0007 « proposé » jusqu'à AC-74, AC-74 étendu à une feuille de calcul de deux feuilles et une présentation natives, test live guidé (relais `localhost:8765`, `forge_test`, `live` + `models`), dossiers « Ordinateurs » branchés par lien ou identifiant collé.

| # | Question | Options | Recommandation (retenue) |
|---|---|---|---|
| Q1 | **Canal temporel** (spec, Risques : « le plan DOIT dire s'il le réduit ») | (a) ne pas le réduire en 006 ; (b) durée plancher : toute recherche sur une base avec branchement attend au moins la durée du budget de vérification (≈ 3 s) avant de rendre ses passages | (a) : le signal est faible (il ne porte que sur des fichiers qui passent le pré-filtre), et (b) ajoute 3 s à chaque question pour tout le monde. À rouvrir si la mesure du journal d'usage montre un écart exploitable. |
| Q2 | **Statut de l'ADR-0007** | proposé (à accepter à la revue de la 006, comme l'ADR-0005) ou accepté avec ce plan (comme l'ADR-0006) | proposé jusqu'à AC-74, puisque plusieurs faits Google (U1 à U10) ne seront confirmés qu'à ce moment. |
| Q3 | **Étendre AC-74** à une feuille de calcul de deux feuilles et une présentation natives | oui / non | oui : c'est la seule preuve réelle des exports XLSX et PPTX, et que l'export XLSX garde toutes les feuilles (fondement de l'écart avec D7). Coût : deux fichiers fictifs de plus dans le compte de test. |
| Q4 | **Forme du test live** | (a) relais local sur `localhost:8765`, application de test sur `forge_test`, `live` + `models` ; (b) procédure manuelle sur l'environnement de développement (`forge`), assertions par un script | (a) : aucune donnée dans `forge`, assertions automatiques ; une adresse de redirection de plus à déclarer chez Google. |
| Q5 | **Dossiers « Ordinateurs »** dans le sélecteur | (a) lien ou identifiant collé ; (b) parcours dédié | (a) : U10 n'est pas vérifié, et le parcours ajouterait une requête au comportement incertain. |

## ADR créés

- [ADR-0007 : Connecteur Drive : scope `drive.readonly` en mode test, exports OOXML, lien « ouvrir dans Drive », connexion personnelle](../../docs/adr/0007-connecteur-drive-scope-exports-lien.md), statut **proposé** (2026-12-16). Il tranche la ligne « Scope Drive » de la section 4 de l'ADR-0002 et consigne : le scope et le mode test avec G1 et G2 (sources datées), l'**écart avec D7** (feuilles de calcul en XLSX, pas en CSV ; G3 pour les exports refusés), l'**exception du lien** « ouvrir dans Drive » (Q9), la connexion Drive comme donnée **personnelle** sous RLS par utilisateur (lecture de la constitution X, sans l'amender), et le client `httpx` maison. Il ne modifie pas l'ADR-0002, accepté.
