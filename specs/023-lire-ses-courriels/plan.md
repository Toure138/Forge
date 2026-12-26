# Plan technique : spec 023 — Lire les courriels Gmail de la personne qui lance un workflow, en lecture seule

> Écrit le 2026-12-26 par l'agent, recommandations acceptées d'avance par l'utilisateur. ADR : [ADR-0019](../../docs/adr/0019-lecture-gmail-en-lecture-seule.md). Part de la 022 terminée (branche `feat/022-envoyer-vers-google`).

## Résumé de l'approche

Une autorisation Google à part (`gmail.readonly`), sur le modèle de l'autorisation d'envoi de la 022 : même client OAuth, demande qui porte son but (`mail`), table personnelle, jeton chiffré avec son but. Le bloc Chercher gagne le mode `mail` : Forge écrit seul la requête Gmail et rend la liste (expéditeur, objet, date), sans modèle. Après Faire valider, un `MailAccess` qui a la forme de `DocumentAccess` relit chaque courriel gardé et le rend en passages délimités : Lire, Rédiger et la vérification des sources de la 018 marchent sans changement. Rien du contenu n'est gardé ; les identifiants Gmail ne sont stockés que chiffrés. Un réglage d'organisation à trois valeurs (« coupée » par défaut) est relu avant chaque appel au modèle.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I. Spec d'abord | ✅ | Spec 023, décisions Q1 à Q13 |
| II. TDD | ✅ | Un test par AC ; tests de sécurité complets, gardes vues rouges |
| III. Pas de vrai LLM en test | ✅ | Modèles factices, faux Google et faux Gmail ; AC-19 seul en `live`, jamais lancé sans accord |
| IV. Agents déterministes | ✅ | Graphe fixe de la 018, sans outil ; recherche Gmail sans modèle, réglages fixés avant le lancement |
| V. Un seul chemin vers le modèle | ✅ | Inchangé : `MeteredModel` du workflow |
| VI. Contrat API | ✅ | `schemas/workflows.py`, `schemas/mail.py`, `api.ts` dans la même tâche |
| VII. Simplicité | ✅ | Aucune dépendance ; service de la 022 rendu générique au lieu d'être copié ; mêmes blocs de lecture et d'écriture |
| VIII. Observabilité | ✅ | Journal d'usage avec la source et les nombres ; audit du réglage ; aucun contenu |
| IX. Sécurité | ✅ | `gmail.readonly`, jetons chiffrés, identifiants Gmail chiffrés, hôtes Google seuls, rien chargé depuis un courriel |
| X. Isolation | ✅ | `gmail_connections` personnelle sous RLS forcé ; exécution d'autrui = inexistante |
| XI. Aucune élévation | ✅ | Seule l'autorisation de la personne qui lance est utilisée ; Invité exclu ; réglage réservé à Propriétaire et Admin |
| XII. Documents = données | ✅ | En-têtes et texte du courriel dans des `<passage>` échappés ; aucune image distante ; liens en texte |

## Choix

### P1. L'autorisation de lecture des courriels

- `drive_authorization_requests.purpose` accepte `mail` (CHECK). `app/drive/oauth.py` : `GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"`, `CONSENT_SCOPES["mail"] = "openid email " + GMAIL_READONLY_SCOPE`, `REQUIRED_SCOPES["mail"] = GMAIL_READONLY_SCOPE`. Même `sub` exigé (FR-2) ; portée absente : `partial`, jeton révoqué (FR-2).
- `app/drive/tokens.py` : `TokenCipher` avec le but `mail` (`{"u", "p": "mail", "t"}`) ; un chiffré de `read` ou d'`export` est refusé ici, et inversement.
- `gmail_connections` : copie de `drive_export_connections` (par personne, sans `organization_id`, RLS forcé `user_id = app_current_user()`, statuts `connected` et `reconnect_required`).
- **Réutilisation** : le code de `app/services/drive_export_connections.py` passe dans `app/services/google_grants.py`, paramétré par le but (`export` ou `mail`) et sa table. `drive_export_connections.py` garde ses noms publics (la 022 ne change pas) ; `mail_connections.py` est la seconde instance. Construite au démarrage (`app.state.mail`, `MailGrantsDep`).
- `/drive/callback` aiguille `mail` vers `/?mail=<résultat>` (même liste fermée). Pour `mail`, `holds_somewhere("mail:connect")` est relu au retour, comme `drive:connect` pour la 006.
- Disponible si et seulement si Drive l'est (`settings.drive_available()` : client OAuth, adresse de retour, clé de chiffrement) ; sinon `available: false` (FR-7).
- Rien au journal d'audit de l'organisation (FR-6). Journal de sécurité de la plateforme : les événements de la 006 (`drive_wrong_account`, `drive_callback_rejected`, `drive_revocation_failed`) plus `mail_connect_denied` (refus de `require_somewhere`, AC-11).

### P2. Le réglage de l'organisation

`organizations.mail_access text NOT NULL DEFAULT 'off'`, CHECK `off`, `standard`, `confidential` (Q7). `PUT /api/organization/mail-access` (`mail:manage`), audit `organization.mail_access_changed`, détails `before` et `after`. `ActiveOrganization` gagne `mail_access`, lu avec l'appartenance (`OrgContext`), comme `result_export_enabled`.

Niveau d'une exécution sur les courriels : `standard` → `confidential=False`, `confidential` → `confidential=True` dans `decide()` et `usable_models`, comme pour une base de ce niveau (D11).

### P3. La source « dans mes courriels »

- `SearchStep.mode` gagne `"mail"`. En mode `mail` : `text` (mots, facultatif, 300 signes), `question_indexes` (réponses courtes ajoutées, H3 de la 018), `recent_days` (7, 30 ou 90) **donné explicitement** (`"recent_days" in model_fields_set`, sinon 422 : FR-9, AC-4), `max_documents` (1 à 20, inchangé).
- `WorkflowInput.knowledge_base_ids` : 0 à 10 ; validateur : mode `mail` ⇔ aucune base.
- `broken_rule` gagne deux règles, dans cet ordre après celles de la 018 : `mail_alone` (un Chercher en mode `mail` avec des bases, désigné à l'étape Chercher) et `mail_approval` (en mode `mail`, l'étape après Chercher est Faire valider et la suivante Lire ; désigné à l'étape fautive, message de FR-11).
- `Proposal` (021) refuse le mode `mail` (validateur) : une proposition qui le contient est une sortie invalide, comme une règle cassée (hors périmètre de la spec).
- `workflow_runs.source` (`bases` ou `mail`), écrit au lancement ; CHECK `(source = 'bases') = (cardinality(knowledge_base_ids) >= 1)`.

### P4. Le client Gmail

`app/drive/gmail.py`, sur `GoogleOnlyTransport` (`GOOGLE_HOSTS` gagne `gmail.googleapis.com`), base `https://gmail.googleapis.com/gmail/v1/users/me/messages` :

- `search(token, words, since, limit)` : `GET messages?q=…&maxResults=limit` (`includeSpamTrash` absent, donc faux). `q` = `after:<secondes epoch> -in:draft` puis chaque mot entre guillemets. **Mots** : `re.findall(r"\w+", texte)` sur le texte du créateur et les réponses choisies, en minuscules (ni `OR` ni `AND` en majuscules), 20 mots au plus de 50 signes au plus. Puis, pour chaque identifiant (motif `^[A-Za-z0-9_-]{1,64}$`, sinon écarté), `GET messages/{id}?format=metadata&metadataHeaders=From&metadataHeaders=Subject&metadataHeaders=Date`, 5 à la fois. Défense en plus : un courriel portant `DRAFT`, `SPAM` ou `TRASH` dans `labelIds` est écarté. Tri par `internalDate` décroissant, coupé à `limit`. La date montrée est `internalDate` (fixée par Google), jamais l'en-tête `Date` (écrit par l'expéditeur).
- `message(token, gmail_id)` : `GET messages/{id}?format=full`, réponse lue en flux et refusée au-delà de 5 Mo (courriel « non lu »).
- Délai : 7 s par essai, deux essais au plus pour Chercher (15 s en tout, durée de la spec). Issues fermées : `found`, `gone` (404), `refused` (401 après renouvellement, 403 : autorisation « à renouveler »), `unreachable` (réseau, 429, 5xx, délai).
- Jamais : `modify`, `trash`, `untrash`, `delete`, `send`, `import`, `insert`, `batchModify`, `batchDelete`, `drafts`, `threads`, `attachments`, `watch`, `history`, `labels`. Le faux Gmail le vérifie (AC-7).

### P5. Le texte d'un courriel

`app/drive/mail_text.py` (pur, sans réseau) :

- Parcours de `payload` et de ses `parts` : la première partie `text/plain` sans nom de fichier ; sinon la première `text/html`, réduite à son texte par `html.parser.HTMLParser` (bibliothèque standard ; `script`, `style`, `head` ignorés ; retour à la ligne aux blocs ; texte caché gardé, comme une donnée). Une partie avec `filename` ou `body.attachmentId` est ignorée, jamais demandée. Jeu de caractères de l'en-tête `Content-Type`, sinon UTF-8 avec remplacement.
- Un **passage d'en-têtes** d'abord : « De : … / À : … / Cc : … / Date : … / Objet : … » (expéditeur, destinataires et objet bornés à 500 signes chacun ; date = `internalDate`). Puis le texte, en passages de 2 000 signes au plus, coupés aux fins de paragraphe.
- **60 000 caractères en tout**, en-têtes compris ; au-delà, `complete=False` : le courriel est « lu en partie » (FR-15).
- Rend un `DocumentText` (nom = objet, ou « (sans objet) ») dont chaque `Passage` a `document_id = email_id`, `knowledge_base_id = MAILBOX` (UUID nul, propre aux courriels, jamais montré), `chunk_id = uuid5(email_id, "<rang>")`, `location_kind = "none"` : le même courriel donne toujours les mêmes passages.

### P6. Les identifiants

`app/core/mail_refs.py`, clé dérivée par HKDF-SHA256 de `DRIVE_TOKEN_ENCRYPTION_KEY` (comme `SealKey` de la 022), deux libellés :

- `email_id(run_id, gmail_id) -> UUID` : 16 premiers octets d'un HMAC (`info=b"forge/mail-id/v1"`), en forme d'UUID. Opaque, propre à l'exécution ; c'est ce que voit le navigateur (liste, sources) et ce que renvoie l'accord (`document_ids`).
- `seal_ref(...)` et `open_ref(...)` : Fernet (`info=b"forge/mail-ref/v1"`) de `{"u": user_id, "r": run_id, "m": gmail_id}` ; une autre personne ou une autre exécution : refusé.
- Gardés : dans `workflow_runs.pending` pendant l'attente (`FoundEmail(email_id, ref)`), effacés avec lui ; dans `workflow_runs.citations` d'un résultat sur les courriels (`{"chunk_id", "email_id", "ref"}`) pour rouvrir une source. Jamais un identifiant Gmail en clair dans la base, un journal ou une réponse (FR-27, FR-28).

### P7. L'accès aux courriels et le graphe

- `app/agents/blocks/access.py` : un `Protocol` `SourceAccess` (`read`, `still_citable`, `passages`, `list_documents(ids)`), que `DocumentAccess` satisfait déjà. Les blocs `read`, `write` et `verify` sont typés avec lui ; leur code ne change pas.
- `app/services/mail_access.py` : `MailAccess(principal, run_id, emails, grants, gmail, keys, clock)`, une instance par segment. `read(email_id, max_characters)` : `open_ref`, puis `message` (deux essais), puis `mail_text` ; `None` si le courriel n'existe plus ou échoue deux fois (FR-17). Les passages lus restent en mémoire du segment : `still_citable` et `passages` les rendent ; ceux d'un courriel non lu dans ce segment sont relus chez Google. `list_documents(ids)` relit les métadonnées. Un refus de Google passe l'autorisation « à renouveler » et lève `MailUnavailable("mail_not_authorized")`.
- `app/agents/workflow/mail.py` : `find_mail(access, meter, step, answers, now)` (`meter.check()` d'abord, gratuit) → `FoundEmails(emails: tuple[FoundEmail, ...])`, `FoundEmail(email_id, ref, characters)`, `characters = 60 000` (borne de P5 : le coût maximal ne dépend d'aucun courriel). Vide : `Finished` sans texte (FR-14).
- `graph.py` : `_search` choisit `find_mail` en mode `mail` (`_twice`, comme la 018) ; `_read` accepte `FoundEmails` (aucun vecteur de rapprochement : chaque courriel est lu depuis son début) ; aucun courriel lu → `NothingRead`. `Held` gagne `emails: tuple[FoundEmail, ...]` : les courriels gardés suivent un texte en attente, pour qu'un segment après une validation du texte relise ses sources. `_OVER` gagne `MailUnavailable`.
- `WorkflowContext.access` : `DocumentAccess` ou `MailAccess`, choisi par `workflow_streams.access_of` selon `run.source`.

### P8. Les droits pendant l'exécution

`workflow_may_go_on` (`routes/agents.py`) pour une exécution `mail`, avant chaque appel au modèle et à l'accord : `workflows:use` (sinon `AccessLost`), `mail_access` de l'organisation (`off` → `MailUnavailable("mail_disabled")`), le modèle permis pour le niveau du réglage (sinon `False`, donc `ModelNotPermitted`, sans en choisir un autre), l'autorisation de la personne qui lance (absente ou à renouveler → `MailUnavailable("mail_not_authorized")`). Toujours l'autorisation de `ctx.principal`, jamais celle du propriétaire du workflow.

Fins nouvelles (`WORKFLOW_ENDED_REASON_VALUES`, `WorkflowErrorCode`) : `mail_disabled`, `mail_not_authorized`, `mail_unreachable` (Chercher en panne après deux essais, FR-29). Elles comptent comme `denied` au journal, sauf `mail_unreachable` (`error`). Le reste du budget est rendu par les fins de la 018.

### P9. Lancement et validation

- `_offer` : pour un workflow `mail`, aucune base ; niveau du réglage ; refus avant tout : `off` → 403 `mail_disabled`. L'empreinte (`fingerprint`) ajoute `"mail_level"`. `LaunchPreview` : `knowledge_bases` et `total_knowledge_bases` peuvent valoir 0 (validateur : seulement pour `mail`), `reads_without_approval` faux, et `mail: MailLaunch | None` = `days`, `words` (texte du créateur), `question_indexes`, `max_emails`, `level`, `authorization` (`none`, `active`, `reconnect_required`). Montré à toute personne qui lance, workflow reçu compris (Q9).
- Lancement : autorisation absente → 409 `mail_not_authorized`, à renouveler → 409 `mail_reconnect_required`, sans rien écrire ni mettre de côté.
- Attente : `workflow_runs.emails_found` écrit avec `wait`. `WorkflowApproval.kind` gagne `"emails"` et `emails: list[ApprovalEmail]` (`email_id`, `sender`, `subject`, `date`), relus chez Google à chaque affichage (FR-13) ; un courriel disparu est absent, sans un mot.
- Accord : `ApprovalRequest.document_ids` porte les `email_id` gardés (`_kept` accepte `FoundEmails`) ; `emails_kept` écrit avec l'accord.

### P10. Résultat et sources

- `WorkflowFinal` gagne `source: "bases" | "mail"` et `email_sources: list[EmailSource]` (`n`, `email_id`, `sender`, `subject`, `date`) ; pour `mail`, `citations` est vide (validateur). `readings` nomme chaque courriel par son objet. Le sceau de la 022 couvre ces champs.
- `GET /api/workflow-runs/{run_id}/email-sources/{n}` (`workflows:use`) → `EmailSourceView` (`status: "available" | "unavailable"`, `source: EmailPassage | None` avec `sender`, `subject`, `date`, `text` du passage). Le courriel est relu chez Google avec l'autorisation de la personne (FR-18) ; disparu, illisible ou autorisation retirée : `unavailable`. Aucun lien vers Gmail. Exécution d'autrui : 404 `not_found`.

### P11. Envoi vers Google (022)

`services/result_exports.py`, pour une exécution `mail`, aux étapes 6 et 7 de la 022 : `mail_access` doit valoir `standard` **et** un jeton d'accès doit s'obtenir pour l'autorisation de lecture de la personne (aucune lecture de courriel) ; sinon 409 `result_access_lost` (message général de la 022, FR-12), sans appel de création. Section « Sources » : « objet — expéditeur, date » tirés de `email_sources` du résultat scellé (écrit par Forge, non modifiable). `ResultExportCheck` donne la même raison.

### P12. Journaux

- `workflow.run` (journal d'usage) gagne `source` et, pour `mail`, `emails_found`, `emails_kept`, `emails_read`, `emails_partial`, `emails_unread`. `EndedRun` porte ces champs ; les trois fonctions `SECURITY DEFINER` de fin, dans leur version de 0016 (`app_expire_workflow_run`, `app_end_workflow_runs`, `app_end_member_workflow_runs`), rendent `source`, `emails_found`, `emails_kept`.
- `organization.mail_access_changed` (audit, `before`, `after`).
- Jamais : objet, expéditeur, adresse, texte, mots cherchés, identifiant Gmail, `ref`, jeton. Les mots cherchés sont dans `workflows.steps`, comme le texte à chercher de la 018 ; ils n'entrent dans aucun journal.

### P13. L'interface

- `WorkflowEditor` : dans Chercher, « Où chercher » : « Dans des bases » ou « Dans mes courriels » (proposé seulement si `mail_access` n'est pas `off` et la lecture disponible). En mode courriels : période sans valeur par défaut, mots, réponses ajoutées, nombre (1 à 20) ; la section des bases disparaît ; règles `mail_alone` et `mail_approval` contrôlées aussi dans `workflowDraft.ts`.
- `useGoogleAuthorization(kind)` : le hook `useExportAuthorization` de la 022, rendu générique (`export` ou `mail`), fenêtre à part, interrogation toutes les 2 s pendant 5 min. `App` ferme aussi la fenêtre au retour `?mail=`.
- `WorkflowLaunch` : un encadré « Vos courriels » (période, mots, réponses ajoutées, nombre, « vous verrez la liste avant toute lecture », modèle et fournisseur qui recevront le texte des courriels gardés) ; sans autorisation : ce que Forge fera et ne fera jamais (FR-1), bouton « Autoriser la lecture de mes courriels » ; les réponses saisies sont gardées.
- `ApprovalStep` : liste « expéditeur, objet, date » à cocher, annoncée au lecteur d'écran.
- `WorkflowResult` : `EmailSources` (liste et passage ouvert, relu à chaque ouverture, « plus disponible » sinon) ; « Aucun courriel ne correspond » pour un résultat vide.
- `MyDrivePanel` : ligne « Lecture de vos courriels » (Autoriser, Retirer avec confirmation). Réglages de l'organisation : trois choix (« Coupée », « Permise », « Permise, avec les modèles du confidentiel »).
- Aucun mot technique à l'écran ; tout en texte React.

## Conception de l'agent

- Type : le graphe LangGraph fixe de la 018 (`StateGraph`, un nœud `step`), sans outil, inchangé dans sa forme.
- Ce qui change : `_search` en mode `mail` (`find_mail`, sans modèle), `_read` accepte `FoundEmails`, `Held.emails`, `_OVER` gagne `MailUnavailable`.
- Prompts : aucun nouveau texte de consigne ; un courriel arrive en passages `<passage …>` échappés (en-têtes compris), comme un document. Le prompt de lecture des workflows dit déjà que tout passage est une donnée.
- Human-in-the-loop : la validation obligatoire de la liste (FR-11), par la règle `mail_approval`.

## Contrat API

| Méthode | Chemin | Requête | Réponse | Erreurs |
|---|---|---|---|---|
| GET | `/api/drive/mail-connection` | — | `MailConnection` | — |
| DELETE | `/api/drive/mail-connection` | — | 204 | 503 `drive_unreachable` (retirée chez nous quand même) |
| POST | `/api/drive/mail-authorizations` | — | 204 + cookie | 403 (`mail:connect` nulle part), 503 `drive_unavailable` |
| GET | `/api/drive/mail-authorize` | — | 302 Google | 400 |
| PUT | `/api/organization/mail-access` | `MailAccessSetting` (`mode`) | 200 `ActiveOrganization` | 403 |
| GET | `/api/workflow-runs/{run_id}/email-sources/{n}` | — | `EmailSourceView` | 404 |
| POST, PUT | `/api/workflows`, `/api/workflows/{id}` | `WorkflowInput` (mode `mail`, 0 base) | inchangé | 422 `invalid_workflow` (`mail_alone`, `mail_approval`) |
| GET | `/api/workflows/{id}/launch` | — | `LaunchPreview` (`mail`) | 403 `mail_disabled` |
| POST | `/api/workflows/{id}/runs` | inchangé | SSE | 403 `mail_disabled`, 409 `mail_not_authorized`, `mail_reconnect_required` |
| POST | `/api/workflow-runs/{run_id}/approve` | `document_ids` = `email_id` | SSE | 409 `mail_disabled`, `mail_not_authorized` (l'exécution s'arrête) |

- `MailConnection` : `status: "none" | "active" | "reconnect_required"`, `google_email`, `can_connect: bool`, `available: bool`.
- `MailAccessSetting` : `mode: "off" | "standard" | "confidential"` ; `ActiveOrganization.mail_access` idem.
- `SearchStep.mode` : `"topic" | "recent" | "mail"` ; `WorkflowRule` gagne `mail_alone`, `mail_approval`.
- `LaunchPreview.mail: MailLaunch | None` ; `WorkflowApproval.kind: "documents" | "text" | "emails"`, `emails: list[ApprovalEmail]`.
- `WorkflowFinal.source`, `WorkflowFinal.email_sources: list[EmailSource]` ; `EmailSourceView`.
- SSE `error` : `code` gagne `mail_disabled`, `mail_not_authorized`, `mail_unreachable`. `WorkflowEndedReason` idem.
- Audit : `organization.mail_access_changed` ; détails de `workflow.run` (P12).

## Applicabilité vérifiée

- **Rôles Postgres** :
  - `gmail_connections` : `forge_app` `SELECT, INSERT, UPDATE, DELETE`, RLS forcé personnel (comme `drive_export_connections`, 0018) ; `forge_worker` et `forge_expiry` : rien.
  - `organizations.mail_access` : `forge_app` a déjà `UPDATE` sur toute la table depuis 0002 (vérifié par la 022 pour `result_export_enabled`) ; rien à accorder.
  - `workflow_runs` : `forge_app` a `INSERT` sur toute la table (0013), donc `source` s'écrit au lancement ; `UPDATE (emails_found, emails_kept)` à ajouter. `forge_expiry` : `SELECT (source, emails_found, emails_kept)` à ajouter, pour les fonctions `SECURITY DEFINER` qui lui appartiennent.
  - `drive_authorization_requests` : CHECK `purpose` élargi ; droits inchangés.
- **Fonctions `SECURITY DEFINER`** : leur `RETURNS TABLE` change, donc `DROP FUNCTION` puis `CREATE` (pas `CREATE OR REPLACE`), `REVOKE EXECUTE … FROM PUBLIC` et `GRANT` au même rôle **avant** le transfert de propriété, `search_path` figé, comme 0016. La descente remet les versions de 0016.
- **Listes fermées** : `purpose` (`read`, `export`, `mail`), `mail_access`, `source`, `ended_reason` (CHECK de `workflow_runs` étendu), `status` de `gmail_connections`. `action` d'audit : pas de contrainte en base ; `target_type` reste `organization` et `workflow`. CHECK `knowledge_bases` de `workflow_runs` : `cardinality BETWEEN 0 AND 10` et règle de P3.
- **Statuts** : ceux d'une exécution ne changent pas (`empty` pour « aucun courriel », `failed` pour une fin de P8). Autorisation : `connected` en base, `active` dans l'API (comme la 022).
- **Permissions** : `mail:connect` (Propriétaire, Admin, Membre ; `require_somewhere`, entrée `SOMEWHERE_DENIAL_EVENTS` → `mail_connect_denied`) ; `mail:manage` (Propriétaire, Admin). Voir et retirer sa propre autorisation : `drive:manage_own`. Chercher dans ses courriels : `workflows:use` plus le réglage. Les inventaires (`test_permission_matrix`, `test_route_protection`, `test_surface`, `test_db_roles`, `route_requests.py`) changent en conséquence, et seulement eux.
- **Migration** : `0019_mail_reading`.

## Données et persistance

| Objet | Contenu | Jamais |
|---|---|---|
| `drive_authorization_requests.purpose` | `read`, `export` ou `mail` | — |
| `gmail_connections` | personne, `sub`, adresse Google, jeton chiffré (but `mail`), statut, dates | jeton en clair |
| `organizations.mail_access` | `off`, `standard`, `confidential` | — |
| `workflow_runs.source` | `bases` ou `mail` | — |
| `workflow_runs.emails_found`, `emails_kept` | nombres (nuls pour `bases`) | — |
| `workflow_runs.pending` (attente) | `email_id`, `ref` chiffrée | identifiant Gmail en clair, objet, expéditeur, texte |
| `workflow_runs.citations` (fin) | `chunk_id`, `email_id`, `ref` chiffrée | idem |

## Fichiers impactés

| Fichier | Action | Raison |
|---|---|---|
| `backend/migrations/versions/0019_mail_reading.py`, `app/db/tables.py` | créer, modifier | P1, P2, P3, P12 |
| `app/core/authz.py`, `app/core/security_log.py` | modifier | permissions, `mail_connect_denied` |
| `app/schemas/workflows.py`, `schemas/mail.py`, `schemas/organizations.py`, `schemas/workflow_proposals.py`, `schemas/audit.py`, `schemas/drive.py` | modifier, créer | contrat |
| `app/drive/oauth.py`, `drive/tokens.py`, `drive/transport.py`, `drive/gmail.py`, `drive/mail_text.py` | modifier, créer | P1, P4, P5 |
| `app/core/mail_refs.py` | créer | P6 |
| `app/services/google_grants.py`, `services/drive_export_connections.py`, `services/mail_connections.py` | créer, modifier | P1 |
| `app/services/mail_access.py`, `app/agents/blocks/access.py`, `agents/blocks/{read,write}.py` (types) | créer, modifier | P7 |
| `app/agents/workflow/{mail,graph,context}.py` | créer, modifier | P7 |
| `app/services/workflow_runs.py`, `services/workflows.py`, `services/person_runs.py`, `ingestion/workflow_expiry.py` | modifier | P3, P8, P9, P12 |
| `app/api/routes/{drive,organizations,workflows,workflow_runs,agents}.py`, `api/workflow_streams.py` | modifier | routes, P8 à P10 |
| `app/services/result_exports.py` | modifier | P11 |
| `frontend/src/lib/{api,errors}.ts`, `features/audit/auditFormat.ts` | modifier | contrat |
| `frontend/src/features/workflows/{WorkflowEditor,workflowDraft,WorkflowLaunch,ApprovalStep,WorkflowResult,EmailSources,useGoogleAuthorization}.tsx/ts`, `App.tsx` | modifier, créer | P13 |
| `frontend/src/features/drive/MyDrivePanel.tsx`, `features/organizations/OrganizationSettings.tsx` | modifier | P13 |
| `docs/architecture.md`, `docs/conventions.md`, `docs/adr/0002-…`, `docs/adr/0013-…`, `docs/backend/drive.md`, `docs/backend/regles.md`, `docs/commandes.md`, `backend/CLAUDE.md` | modifier | doc |

## Stratégie de test

Faux Gmail : `tests/fakes/gmail.py`, servi par le transport du faux Google ; il enregistre chaque requête (méthode, chemin, `q`, `format`, jeton) et sert une boîte fictive par compte (reçus, envoyés, brouillons, spam, corbeille ; texte, HTML, pièces jointes).

| Critère | Test | Type |
|---|---|---|
| AC-1 | `tests/api/test_mail_connection.py::test_authorization_flow` (portée seule, autre compte révoqué, accord partiel) ; `WorkflowLaunch.test.tsx` « courriels : inviter, puis reprendre avec les réponses » | API, UI |
| AC-2 | `test_mail_connection.py::test_three_authorizations_independent` ; `tests/api/test_mail_runs.py::test_withdrawn_stops_at_approval` ; `::test_refused_token_to_renew` | API |
| AC-3 | `test_mail_connection.py::test_unavailable_without_configuration` ; `tests/api/test_mail_rights.py::test_authorization_invisible_and_unusable` (S) ; `tests/db/test_isolation.py` (`gmail_connections`) | API, DB |
| AC-4 | `tests/test_workflow_schemas.py::test_mail_search_rules` ; `tests/services/test_gmail_query.py` (S) ; `WorkflowEditor.test.tsx` « courriels : règles » | unit, UI |
| AC-5 | `test_mail_runs.py::test_list_then_only_kept_emails_read` ; `tests/services/test_gmail_client.py::test_search_filters_and_order` | API, unit |
| AC-6 | `tests/agents/test_workflow_mail.py::test_nothing_found` | agent |
| AC-7 | `tests/test_mail_text.py` (S) ; `tests/api/test_mail_google_calls.py::test_only_reads` (S) | unit, API |
| AC-8 | `test_workflow_mail.py::test_deleted_email_unread` ; `tests/api/test_mail_sources.py` | agent, API |
| AC-9 | `tests/agents/test_mail_injection.py` (S) | agent |
| AC-10 | `test_mail_rights.py::test_shared_workflow_uses_launcher_authorization`, `::test_others_see_nothing` (S) | API |
| AC-11 | `test_mail_rights.py::test_guest_cannot_authorize` (S) ; `test_permission_matrix.py` | API |
| AC-12 | `tests/api/test_mail_setting.py` (S) ; `test_mail_runs.py::test_cut_while_waiting` | API |
| AC-13 | `tests/api/test_mail_launch.py::test_confidential_level` ; `test_mail_runs.py::test_level_raised_while_waiting` | API |
| AC-14 | `tests/api/test_result_export_mail.py` (S) | API |
| AC-15 | `tests/api/test_mail_logs.py` (S) | API |
| AC-16 | `test_workflow_mail.py::test_cost_within_maximum` | agent |
| AC-17 | `test_workflow_mail.py::test_search_outage_two_attempts` ; `test_mail_runs.py::test_authorization_refused_while_reading` | agent, API |
| AC-18 | `ApprovalStep.test.tsx` et `EmailSources.test.tsx` (annonces) ; parcours au navigateur, 1 280 et 360 px, clavier seul | UI |
| AC-19 | `tests/live/test_mail_live.py` (`RUN_LIVE=1`, `RUN_MAIL_TRIAL=1`), écrit, jamais lancé sans accord | live, accord |

Gardes vues rouges (sécurité seulement) : autorisation du propriétaire du workflow utilisée au lieu de celle de la personne qui lance ; mot passé tel quel dans `q` ; pièce jointe demandée ; réglage non relu à l'accord ; identifiant Gmail en clair dans `pending` ; objet ajouté aux détails du journal.

## Dépendances nouvelles

Aucune. `html.parser`, `email`, `base64`, `hmac`, `uuid` : bibliothèque standard ; `cryptography` et `httpx` : déjà là.

## Risques et mitigations

| Risque | Mitigation |
|---|---|
| Même client OAuth pour Drive (006), l'envoi (022) et Gmail : Google retire en général tout l'accord d'un client d'un coup ; retirer une autorisation pourrait couper les deux autres (revue de la 022, I1) | Jamais `include_granted_scopes` ; l'autorisation coupée passe « à renouveler » à son prochain renouvellement et la personne la redonne ; vérifié avec un faux Google qui révoque tout ; à confirmer par l'essai réel, avec accord |
| **H1 vérifiée le 2026-12-26** : `gmail.readonly` est « restreinte » ; hors des testeurs, vérification de Google et évaluation CASA (niveau 2 ou 3, plusieurs semaines) ; en mode test, 100 utilisateurs au plus et autorisations qui expirent 7 jours après le consentement | Pilote en mode test ; « à renouveler » au premier refus, proposé à l'écran ; ouverture traitée avec le déploiement (010) |
| L'API Gmail n'est pas activée dans le projet Google, ni la permission déclarée | Action de l'utilisateur (H3), jamais de l'agent ; tout est prouvé avec le faux Gmail ; l'essai réel AC-19 est écrit, non lancé, et ne conditionne pas la clôture (Q13) |
| Faits Gmail non essayés : ordre de `messages.list`, `after:` en secondes, mots entre guillemets, état « lu » inchangé par `format=full` (H5, H6) | Tri local par `internalDate` ; filtres des libellés en plus de `q` ; vérifiés par AC-19 avec accord |
| Injection par un courriel (objet, texte, HTML caché) | Passages échappés, aucun outil, réglages fixés avant le lancement, liste validée, aucune image distante ; tests (S) AC-9 |
| Données de tiers envoyées à un fournisseur (H4) | Réglage « coupée » par défaut, niveau choisi par l'administrateur, fournisseur affiché avant le lancement ; usage limité à revoir avant toute ouverture |
| Courriel énorme ou piégé (taille, encodage) | Réponse bornée à 5 Mo, texte à 60 000 caractères, jeu de caractères inconnu remplacé ; « non lu » sinon |
| Recréer trois fonctions `SECURITY DEFINER` | Même méthode que 0016 ; `test_migrations.py` monte et descend ; `test_db_roles.py` vérifie leurs droits |
| Refactorisation du service de la 022 | Ses tests (`test_drive_export_connection.py`, `test_drive_export_connections.py`) tournent sans changement dans la même tâche |

## Questions

Aucune : les décisions de la spec (Q1 à Q13) suffisent. Écarts de la spec corrigés avec ce plan : FR-27 et AC-15 précisent que les identifiants gardés pendant l'attente, et les références des sources, sont **chiffrés** (sinon AC-15, « aucun identifiant de courriel dans la base », contredisait FR-27).

## ADR créés

- [ADR-0019](../../docs/adr/0019-lecture-gmail-en-lecture-seule.md) : `gmail.readonly`, autorisation à part, requête écrite par Forge, identifiants chiffrés ; amende l'ADR-0013 (point 2).
