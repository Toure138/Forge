# Plan technique : spec 031 — Accès de support de l'opérateur

> Écrit le 2026-12-29. ADR : [ADR-0028](../../docs/adr/0028-acces-de-support-par-une-fiche.md). Suit la 030 (`438693c`, migration 0026). Branche `feat/031-acces-de-support`, migration `0027`.

## Résumé de l'approche

Une demande est une ligne de `support_requests`. Elle est écrite par une fonction de Postgres, qui trouve l'organisation par son code et rend la même chose si le code n'existe pas. Un Propriétaire l'accepte par les routes ordinaires de l'organisation. La fiche est lue par une autre fonction, possédée par `forge_support` : elle vérifie l'accord, inscrit la consultation, puis rend une des six parties.

## Conformité constitution

| Principe | Respecté ? | Note |
|---|---|---|
| I à III | ✅ | Spec 031, un test par critère, aucun modèle appelé |
| VI. Contrat API | ✅ | Schémas fermés (`extra="forbid"`) et `api.ts` ensemble |
| VII. Simplicité | ✅ | Aucune dépendance ; deux tables, un rôle, quatre fonctions |
| VIII. Observabilité | ✅ | Journal de l'organisation ; `support_code_unknown` dans le journal technique, sans le code |
| X. Isolation | ✅ | `forge_support` : politiques limitées aux accès ouverts de la personne ; test de fuite avec Globex |
| XI. Permissions | ✅ | `support:manage` (Propriétaire), `support:read` (Propriétaire, Admin), `support:operate` (réglage) |
| XII. Documents = données | ✅ | Aucun contenu ; motif affiché en texte |

## Choix

### P1. Les données (migration 0027)

- `support_codes` : `organization_id` (clé), `code` unique, `created_at`. Créé à la première ouverture par un Propriétaire : 26 caractères tirés par `secrets` (130 bits), sans lettre qu'on confond avec un chiffre. Il est gardé lisible, car les Propriétaires doivent le relire ; seul, il ne permet que de demander.
- `support_requests` : `id`, `organization_id` **vide si le code n'a mené à rien**, `operator_user_id`, `operator_email`, `code_hash`, `reason` (10 à 300), `hours` (1, 24, 72), `status` (`pending`, `open`, `refused`, `ended`), `created_at`, `expires_at`, `decided_at`, `decided_by`, `ended_at`, `ended_by`, `end_reason` (`stopped`, `expired`, `unanswered`, `became_member`, `organization_suspended`, `operator_removed`).
- Index unique partiel : une seule demande `pending` ou `open` par opérateur et par organisation. Index partiel des échecs du journal, pour la fiche.
- Les deux tables sont des racines de l'effacement (030) : `app_erase_organization` est redéfinie avec elles.

### P2. Les droits

| Rôle | Droits |
|---|---|
| `forge_app` | `support_codes` : lire, créer, changer `code` et `created_at` ; `support_requests` : lire, changer l'état et les dates, jamais créer ni changer un motif ou une durée ; politiques « organisation » |
| `forge_support` (**nouveau**) | ses deux tables en entier ; colonnes de la fiche seulement sur `organizations`, `memberships`, `knowledge_bases`, `documents`, `drive_mounts`, `person_spending`, `audit_events` ; `INSERT` dans `audit_events`, actions `support.*` seulement |
| `forge_worker` | exécuter `app_end_support_accesses` |
| `forge_eraser` | lire les clés et supprimer, comme les autres racines |

### P3. Les fonctions, possédées par `forge_support`

1. `app_request_support(p_id, p_code, p_code_hash, p_email, p_reason, p_hours, p_now)` → `sent`, `unknown`, `too_many` ou `already_open`. Compte les dix demandes par heure. `already_open` vaut pour le **même code saisi**, juste ou faux. Code inconnu, organisation suspendue, opérateur membre, ou autre demande déjà ouverte chez elle : ligne sans organisation, `unknown`, que la route ne distingue pas de `sent`.
2. `app_my_support_requests(p_now)` : celles de la personne, sans nom d'organisation.
3. `app_read_support_sheet(p_request, p_part, p_now)` → `missing`, `ended` ou `read` et un `jsonb`.
4. `app_end_support_accesses(p_now, p_operators)` : termine ce qui est échu, ou dont l'opérateur n'est plus désigné, et inscrit la fin. Appelée par le worker avec les tâches de la 030, et par 1 pour les dates seules.

### P4. Le serveur

- `SUPPORT_OPERATORS` : adresses séparées par des virgules, vide par défaut.
- `authz.require_operator()` : session valide et adresse dans le réglage, sinon 404 `not_found`.
- `services/support.py` : code, liste, accepter, refuser, arrêter ; `end_for_member` appelée à l'acceptation d'une invitation ; `end_all` par la programmation de la suppression (030).
- Un accès dont l'opérateur n'est plus désigné n'est plus montré comme ouvert, même avant le passage du worker.

## Contrat API

| Méthode | Chemin | Permission | Réponse | Erreurs |
|---|---|---|---|---|
| GET | `/auth/session` | — | `+ support_operator: bool` | — |
| GET | `/organization` | — | `+ support_available: bool` (réglage non vide **et** `support:read`) | — |
| GET | `/organization/support` | `support:read` | `{open: [{id, expires_at}]}` | — |
| GET | `/organization/support/requests` | `support:manage` | `{code, requests: [...]}`, 50 au plus | — |
| PUT | `/organization/support/code` | `support:manage` | `{code}` | — |
| POST | `/organization/support/requests/{id}/accept`, `/refuse`, `/stop` | `support:manage` | 204 | 404 ; 409 `support_request_closed` |
| GET | `/support/requests` | `support:operate` | mes demandes | 404 |
| POST | `/support/requests` | `support:operate` | `{code, reason, hours}` → 202 | 409 `support_request_open` ; 429 `too_many_support_requests` |
| GET | `/support/requests/{id}/sheet/{part}` | `support:operate` | une partie | 404 ; 410 `support_access_ended` |

Sans opérateur désigné, les routes `/organization/support*` répondent 404.

## Frontend

- `features/support/` : `SupportPanel` (opérateur : demande, liste, fiche), `SupportSettings` (Propriétaire, dans les réglages), `SupportBanner` (au-dessus de tous les écrans de l'organisation, relu chaque minute et au retour sur la page).
- L'opérateur ouvre « Support » à côté de « Déconnexion », avec ou sans organisation.

## Écarts à la spec, à y écrire

- **Durée d'un échec** (FR-9) : elle n'est enregistrée nulle part. Retirée de la fiche plutôt que d'ajouter une mesure (H2).

## Tests

AC-1 à AC-6, AC-9 : `api/test_support_access.py` ; AC-7, AC-8 : `api/test_support_sheet.py` ; fuite et droits : `db/test_support_functions.py` ; AC-10 : `api/test_support_logs.py` ; AC-11 : avec les tests de la 030 ; AC-12, AC-13 : composants et parcours.

## Risques

- **Une colonne de trop dans la fiche** : schéma fermé, et textes témoins dans chaque champ libre.
- **Relecture du bandeau** : une requête par minute et par administrateur, seulement si le réglage n'est pas vide.
