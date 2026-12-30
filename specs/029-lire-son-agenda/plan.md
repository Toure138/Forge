---
spec: "029"
created: 2026-12-30
---

# Plan 029 — Lire l'agenda

## Approche

La 023 a tout préparé pour une source personnelle. L'agenda en devient la deuxième : même autorisation, même arrêt pour valider, même lecture. Ce qui est propre à l'agenda tient dans trois modules : l'appel à Google, le texte d'un événement, l'accès. Décision d'architecture : [ADR-0032](../../docs/adr/0032-lecture-de-l-agenda-en-lecture-seule.md).

## Points clés

- **P1 — Autorisation.** But `calendar` : `drive_authorization_requests`, `oauth.py`, `PersonalGrantStore`, table `calendar_connections` (personnelle, RLS forcé, rien pour les autres rôles). Routes `calendar-connection` (GET, DELETE), `calendar-authorizations`, `calendar-authorize` ; retour `?calendar=`.
- **P2 — Réglage.** `organizations.calendar_access`, `PUT /organization/calendar-access`, audit `organization.calendar_access_changed`, fiche de support. Permissions `calendar:connect` (Propriétaire, Admin, Membre) et `calendar:manage` (Propriétaire, Admin).
- **P3 — Bloc Chercher.** `mode: "calendar"`, `period` obligatoire : `today_tomorrow`, `next_7`, `next_30`, `last_7`, `last_30`, `last_90`. Règles `calendar_alone` et `calendar_approval`.
- **P4 — Période.** Dans le fuseau `Z` de l'agenda, au moment du lancement :

  | Période | Début | Fin |
  |---|---|---|
  | Aujourd'hui et demain | aujourd'hui 0 h | après-demain 0 h |
  | N prochains jours | maintenant | 0 h, N + 1 jours après aujourd'hui |
  | N derniers jours | 0 h, il y a N jours | maintenant |

  Les bornes sont calculées en jours du calendrier, donc justes au changement d'heure. Deux appels : un premier, d'un événement, pour le fuseau, puis la liste.
- **P5 — Liste.** Pages de 100, 20 au plus (2 000 événements), 20 s au plus. Écartés : annulé, refusé par la personne, anniversaire, lieu de travail. À venir : les premiers, on s'arrête dès que le nombre est atteint. Passé : les plus récents, remis dans l'ordre des dates.
- **P6 — Référence.** Identifiant Google et empreinte de l'heure (`sha256`, 16 caractères), chiffrés ensemble par `SourceRefs` (celui des courriels, avec un libellé de clé propre). Au moment de lire, une autre empreinte : « non lu ».
- **P7 — Texte.** Un premier passage (titre, début, fin, lieu, organisateur), puis les participants et leur réponse, puis la description sans HTML. 20 000 caractères au plus en tout. Le numéro d'un passage dépend de son texte.
- **P8 — Réemploi du nom.** Dans l'exécution, un événement voyage dans les structures de la 023 (`FoundEmail`, `MailCitation`, colonnes `emails_found` et `emails_kept`) ; `workflow_runs.source` dit lequel des deux. Renommer obligerait à réécrire des exécutions en attente, trois fonctions de la base et le journal, sans rien changer pour personne. Le contrat de l'API, lui, dit « événement ».
- **P9 — Heures montrées.** Le serveur envoie date et heure **telles que l'agenda les montre** (`start_date`, `start_time`…) : le navigateur ne les convertit pas.
- **P10 — Fins.** `calendar_disabled`, `calendar_not_authorized`, `calendar_unreachable`, comme pour les courriels.

## Droits de chaque rôle Postgres (migration 0036)

| Rôle | `calendar_connections` | `organizations.calendar_access` | `workflow_runs` |
|---|---|---|---|
| `forge_app` | lire, ajouter, modifier, supprimer, sur la personne courante | modifier | inchangé |
| `forge_support` | rien | lire | rien |
| `forge_worker`, `forge_expiry`, autres | rien | rien de plus | inchangé |

Contraintes refaites : `purpose`, `source`, `ended_reason`, `emails`.

## Tests par critère

| AC | Test |
|---|---|
| 1 | `test_calendar_connection.py` |
| 2 | `test_calendar_client.py` |
| 3 | `test_workflow_rules` de l'agenda dans `test_calendar_runs.py` ; `WorkflowEditor.test.tsx` |
| 4, 6, 9 | `test_calendar_runs.py`, `test_calendar_rights.py` |
| 5 | `test_event_text.py`, `test_calendar_runs.py` |
| 7 | `test_calendar_injection.py` |
| 8 | `test_calendar_rights.py`, `test_isolation.py` |
| 10 | `test_calendar_logs.py` ; tests de l'interface |

Rejoignent `SECURITY` : connexion, droits, injection, journaux, texte.

## Conformité à la constitution

- **X, XI** : l'agenda est toujours celui de la personne courante ; permission et réglage relus avant chaque appel payant.
- **XII** : tout texte d'un événement est délimité comme un document ; l'agent `workflow` n'a aucun outil ; aucun lien n'est suivi.
- **Dépendances** : aucune (`tzdata` est déjà là).

## Risques

- Sans essai réel : le décalage horaire des réponses de `events.get`, et la forme de quelques identifiants importés. Un identifiant inattendu est ignoré, jamais envoyé.
- Au-delà de 2 000 événements sur une période passée, les plus récents pourraient manquer. Jugé irréel sur 90 jours.
