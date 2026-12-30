---
spec: "041"
created: 2026-12-30
---

# Plan 041 — Envoyer des courriels depuis son Gmail, avec accord

## Approche

Le plan d'une Mission dit qu'un lot est voulu (`emails`). Une fois le résultat vérifié, un seul appel au modèle écrit un objet et un texte à compléter ; du code le remplit et le contrôle. Le lot attend, chiffré, sous le résultat. La personne le lit, le corrige, clique ; l'écran demande alors les messages un par un. Décision d'architecture : [ADR-0034](../../docs/adr/0034-envoyer-des-courriels-un-lot-prepare-puis-confirme.md).

## Points clés

- **P1 — Autorisation.** But `send` partout où `calendar` existe : OAuth, jetons, table `gmail_send_connections`, routes `/drive/mail-sending-*`, « Mon Drive ». `gmail_send.py` : construit le message (`email.message`, UTF-8, texte seul) et fait l'unique appel. Issue fermée : `sent`, `refused`, `not_sent`, `uncertain`.
- **P2 — Permissions et réglage.** `mail:send` (Propriétaire, Admin, Membre), `mail:manage_sending` (Propriétaire, Admin). `organizations.mail_sending` : `off` (défaut), `domain`, `any` ; `mail_sending_domain`, exigé par `domain` ; trois limites, 30, 50 et 200 au plus. Jour : 24 heures glissantes.
- **P3 — Plan.** `Offered.emails` : permission et réglage ouverts, rien de confidentiel dans la discussion. Fermé : motif `mail_sending_disabled`. `MissionPlan.emails` (booléen). L'autorisation Google n'est pas exigée ici : elle se donne avant l'envoi, comme pour un dépôt.
- **P4 — Écrire.** Après `verify`, si le résultat a une réponse et si l'étiquette de tout ce qui l'a fait n'est pas confidentielle. `WriteEmails` : `subject`, `text`, `recipients` ou (`table`, `address_column`). Deux essais, comptés dans le coût maximal. Un échec ne fait pas échouer la Mission : le résultat dit pourquoi il n'y a pas de lot.
- **P5 — Remplir** (`app/outgoing/batch.py`, pur : ni base, ni modèle, ni réseau). `filled(template, …)` → messages et mis de côté, ou un problème : `too_many`, `html`, `link`, `row_value`, `unknown_column`, `unknown_table`, `no_recipient`, `hidden`.
  - Adresse : forme stricte, ASCII, 254 signes. Sinon `no_address` ou `invalid_address`.
  - Origine : `person`, `table`, `document`. Sinon `unknown_address`.
  - Homonymes : le calcul retient chaque ligne de fichier qu'un rapprochement a donnée à plusieurs lignes d'un autre tableau, et duquel (`CalculationResult.ambiguous`). Une ligne du résultat est mise de côté (`ambiguous`) si une autre valeur que son adresse est aussi allée à une autre ligne du tableau des adresses, même après un filtre ou un regroupement. Un étudiant qui a trois échéances n'est pas ambigu ; un montant rapproché de deux étudiants du même nom l'est. Limite acceptée : une valeur commune à un groupe et rapprochée (la date d'une classe) met aussi ces lignes de côté : le doute exclut.
  - Texte commun : refusé en entier s'il contient une valeur que seules certaines lignes ont (`row_value`), sauf si la personne l'a écrite. Une partie d'une case (« Awa » pour « Awa Diop ») n'est pas reconnue : la personne lit chaque message.
  - Tailles : 200 et 5 000 signes pour ce que le modèle écrit ; 250 et 6 000 une fois rempli ou corrigé.
  - Case vide utilisée : le message garde « [Montant ?] », signalé, et bloque l'envoi.
  - Valeur d'une case : ni lien, ni saut de ligne, ni caractère caché ; sinon mise de côté (`unsafe_value`).
- **P6 — Signaler** (calculé à chaque lecture) : `outside`, `twice`, `missing`, `number`, `identical`, `sent_recently`, et `forbidden` si le réglage ne permet pas cette adresse. `missing` et `forbidden` bloquent.
- **P7 — Ranger.** `email_batches` : un par Mission, contenu chiffré, version, états par message, message en cours et son heure. `email_sendings` : personne, heure, empreinte.
- **P8 — Corriger, retirer** : exigent la version affichée, la font avancer.
- **P9 — Confirmer** : version, pas expiré, rien de bloquant, limites du jour, étiquette et niveaux du moment, accès aux sources (comme un dépôt 044), autorisation Google. Passage unique `draft` → `sending`.
- **P10 — Le suivant.** (1) Transaction : verrou du lot, puis de la personne et de l'organisation ; droits, réglage, niveaux, autorisation et limites relus ; message réservé, ligne `email_sendings` ; validation. (2) Appel, sans connexion à la base. (3) Transaction : état écrit. Dernier message, arrêt ou doute : contenu effacé, entrée au journal. Un message réservé depuis plus de 60 secondes sans état devient `uncertain`, et le lot s'arrête.
- **P11 — Expirer.** `app_expire_email_batch(now)`, propriété de `forge_expiry`, appelée par le worker : lots non confirmés après 24 heures, lots en cours sans activité depuis 10 minutes, empreintes de plus de 7 jours. Le lecteur applique la même règle sans attendre le worker.
- **P12 — Écran.** Carte sous le résultat, et dans l'historique : nombre, adresse d'envoi, liste des messages (le premier ouvert), signalements, corriger, retirer, « Copie à moi », « Envoyer N messages », puis l'état de chacun, « Arrêter », « Continuer ».
- **P13 — Journal.** `mail.batch_ended` : préparés, mis de côté, retirés, envoyés, refusés, incertains, non envoyés, raison. `organization.mail_sending_changed` : mode et limites, jamais le domaine.
- **P14 — Méthode.** Le souhait voyage avec le plan. Sans permission ou réglage au lancement : capacité manquante.

## Contrat

| Méthode | Route | Permission |
|---|---|---|
| GET, DELETE | `/drive/mail-sending-connection` | `drive:manage_own` |
| POST, GET | `/drive/mail-sending-authorizations`, `/mail-sending-authorize` | `mail:send`, `drive:manage_own` |
| GET, PUT | `/organization/mail-sending` | `mail:manage_sending` |
| GET | `/missions/{id}/emails` | `agents:use` + être la personne |
| PUT, DELETE | `/missions/{id}/emails/messages/{n}` | `mail:send` + être la personne |
| POST | `/missions/{id}/emails/send`, `/next` | `mail:send` + être la personne |
| POST | `/missions/{id}/emails/stop` | `agents:use` + être la personne |

Précisé à l'implémentation :

- `final.no_emails` dit pourquoi une Mission qui devait préparer des courriels n'en a aucun. Sinon, l'écran lit `GET /missions/{id}/emails`, en direct comme dans l'historique (404 : rien à montrer).
- `/next` pendant un envoi en cours : 409 `emails_busy`. Un envoi réservé depuis 60 secondes sans nouvelle : « incertain », et le lot s'arrête.
- Un message refusé ou qui n'est pas parti ne compte pas dans la journée. Un message incertain compte.
- Supprimer la discussion d'un lot en cours l'arrête et garde ses nombres au journal.
- Qui devient Invité au milieu d'un lot n'envoie plus rien (403) ; le worker clôt le lot dix minutes plus tard.
- **Limite connue** : si la personne quitte l'organisation au milieu d'un lot, plus rien ne part, mais son lot disparaît avec sa discussion, sans ligne au journal.

## Droits de chaque rôle Postgres (migration 0038)

| Rôle | `gmail_send_connections` | `email_batches` | `email_sendings` | `organizations` |
|---|---|---|---|---|
| `forge_app` | tout, RLS personnel | lire, insérer, modifier l'état et le contenu ; RLS organisation **et** personne ; pas de suppression | lire dans l'organisation (compte du jour) ; insérer et supprimer les siennes | modifier les colonnes nouvelles |
| `forge_expiry` | rien | lire l'état, modifier l'état et effacer le contenu, **sans pouvoir le lire** | lire l'heure, supprimer | rien |
| `forge_support` | rien | rien | rien | lire `mail_sending` (fiche) |
| autres | rien | rien | rien | rien |

`email_batches` part avec sa Mission, donc avec la discussion et l'organisation. `email_sendings` part avec l'organisation.

## Tests par critère

| AC | Test |
|---|---|
| 1 | `tests/api/test_mail_sending_connection.py` |
| 2, 3 | `tests/outgoing/test_batch.py`, `tests/agents/test_mission_emails.py` |
| 4, 5, 9, 11 | `tests/api/test_email_batches.py` |
| 6, 7, 8 | `tests/api/test_email_sending.py`, `tests/services/test_gmail_send.py` |
| 10 | `tests/api/test_mail_sending_setting.py` |
| 12 | `tests/api/test_email_logs.py`, `tests/db/test_isolation.py`, `tests/db/test_email_expiry.py` |
| 13 | tests de l'interface, parcours au navigateur |

Tous ceux de `tests/api`, `tests/outgoing` et `tests/services` ci-dessus rejoignent `SECURITY`.

## Conformité à la constitution

- **IV** : aucun envoi sans le clic d'une personne sur un contenu affiché et numéroté. **V** : un seul appel, par `ask`.
- **X, XI** : RLS sur chaque table, droits relus avant chaque message. **XII** : un document ne donne qu'une adresse montrée, avec son origine ; il ne confirme rien.
- **VII** : aucune dépendance nouvelle.

## Risques

- Un modèle qui n'écrit pas de `{Colonne}` : refusé, un deuxième essai avec nos mots, puis pas de lot.
- Un domaine nu dans un texte (« exemple.com ») est rendu cliquable par Gmail : traité comme un lien.
- Gmail réécrit l'expéditeur : Forge n'écrit pas d'en-tête `From`.

## Décisions prises en écrivant le plan (2026-12-30)

| N° | Décision | Raison | Écarté |
|---|---|---|---|
| Q6 | Le lot est voulu par le plan et préparé après le résultat | ADR-0034, point 2 | Une tâche du plan |
| Q7 | Un lot de plusieurs messages différents exige un tableau calculé | Seul moyen de lier adresse et montant sans modèle | Trente textes écrits par le modèle |
| Q8 | « Par jour » : 24 heures glissantes | Pas de double quota autour de minuit | Jour civil |
| Q9 | Sans domaine réglé, « hors du domaine » se juge d'après l'adresse d'envoi | Un signal utile sans réglage | Ne rien signaler |
