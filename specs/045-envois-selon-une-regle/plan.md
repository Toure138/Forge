---
spec: "045"
status: ready
created: 2026-12-30
updated: 2026-12-31
---

# Plan 045 — Envois automatiques selon une règle approuvée d'avance

Décision d'architecture : [ADR-0035](../../docs/adr/0035-envois-selon-une-regle-approuvee.md), accepté le 31 décembre 2026. Réécrit ce jour-là : le premier plan gardait un lot « deux fois confirmé » dont le texte n'existe plus, et laissait un modèle écrire le calcul du tableau.

## Approche

Une règle garde, chiffré, tout ce qui décide d'un envoi : le texte, le genre de chaque emplacement, le calcul, ses fichiers. Au lancement suivant de la méthode, Forge refait ce calcul sans modèle, remplit le texte et juge chaque message. Les messages conformes forment un lot déjà confirmé, que l'écran envoie un par un avec le code de la 041. Le reste forme le lot ordinaire de la 041.

## Points clés

- **P1 — Tables** (migration 0040).
  - `email_rules` : la personne, la méthode (`ON DELETE CASCADE`), l'état (`active`, `suspended`, `ended`), un motif fermé, les bornes en `CHECK`, `connection_id`, `method_revision`, `last_counts`, `sent_total`, les dates. Une seule active par personne et par méthode.
  - `email_rule_contents` : le contenu chiffré par `EmailSeal`, avec son propre libellé. Séparé, parce qu'un administrateur lit la première table et jamais celle-ci.
  - `email_batches.rule_id`, sans clé étrangère : une méthode supprimée ne doit pas transformer un lot automatique en lot ordinaire. Un lot ordinaire au plus par Mission, et un lot de règle au plus.
  - `email_sendings` : `rule_id` (nombre du jour) et `recipient`, empreinte de la méthode et de l'adresse, gardée 30 jours.
  - `organizations.mail_rules`, faux par défaut.
- **P2 — Ce qu'un lot retient.** `Batch.basis`, dans le contenu chiffré d'un lot qui attend, pour une Mission issue d'une méthode : le texte à emplacements, les lignes, le calcul entier (`Calculation.asked`), ses fichiers, les phrases qui le décrivent. Trop gros : le lot est gardé sans.
- **P3 — Juger** (`app/outgoing/rule.py`, pur). `judged` : pour chaque message, une ligne du tableau doit redonner exactement l'objet, le texte et l'adresse, chaque valeur étant du genre choisi. Il part, il attend (`odd`, `missing`, `twice`, `forbidden`), ou il est trop tôt.

  | Genre | Accepté |
  |---|---|
  | Nom | 60 signes et 5 mots au plus, lettres, tiret, apostrophe, point ; ni chiffre ni deux-points |
  | Date | ce que Forge lit comme une date |
  | Nombre | ce que `number_of` lit en entier |
  | Référence | 40 signes, sans espace, avec un chiffre ; lettres, chiffres, `-`, `/`, `.`, `_` |

- **P4 — Essayer et activer.** `GET /email-rules/draft` donne le texte et les emplacements du lot affiché ; `POST /email-rules/trial` donne les messages et une empreinte ; `POST /email-rules` refait l'essai, exige la même empreinte et une session de moins de 10 minutes (`sessions.created_at`), puis crée la règle, active. Il n'existe pas de règle à moitié faite.
- **P5 — Lancer.** À l'approbation, la règle qui s'applique est lue : la mienne, active, même méthode (`workflows.revision`), même autorisation, même plan rempli (empreinte). Ses calculs prennent la place de ceux du modèle (`Executing.rule`). Un calcul que les colonnes n'acceptent plus revient au modèle, et rien ne part seul.
- **P6 — Ranger** (`email_rules.settle`, dans la transaction qui enregistre le résultat, règle verrouillée). Tout est relu. Tout attend si : `other_answers`, `over_limit` ; tout attend et la règle se suspend si : `numbers` (plus de 1,5 fois la moyenne des trois derniers), `table`, `method`, `authorization`.
- **P7 — Envoyer.** `email_sending` ne change pas pour un lot ordinaire. Pour un lot de règle, `_why_not` relit la règle, le réglage et le nombre du jour ; la fréquence est relue sous le verrou du jour, message par message ; les sources sont relues en direct avant le premier. Un message incertain, un refus sur dix ou l'autorisation perdue : la règle se suspend et ce qui n'est pas parti rejoint le lot ordinaire.
- **P8 — Finir.** Départ, passage en Invité, retrait de l'autorisation, méthode changée ou supprimée : dans la même transaction. La date : le worker (`app_expire_email_rule`), et le lecteur sans l'attendre. Le contenu d'une règle finie ou suspendue est effacé.
- **P9 — Écran.** Sous le résultat : « Automatiser ces envois… » sur le lot qui attend, puis le compte rendu du lot de règle, qui part seul et s'arrête d'un clic. « Mon Drive » : mes règles, « Couper tous mes envois automatiques ». Réglages : permettre, voir en nombres, tout couper.
- **P10 — Journal.** `mail.rule_activated`, `mail.rule_suspended`, `mail.rule_ended`, `organization.mail_rules_changed` ; `mail.batch_ended` dit si le lot suivait une règle. Motifs et nombres seulement.

## Contrat

| Méthode | Route | Permission |
|---|---|---|
| GET | `/email-rules` | `mail:send` |
| GET | `/email-rules/draft?mission_id=` | `mail:send` + être la personne |
| POST | `/email-rules/trial`, `/email-rules` | `mail:send` + être la personne |
| DELETE | `/email-rules/{id}` | `mail:send` + être la personne |
| POST | `/email-rules/stop-all` | `mail:send` |
| GET, PUT | `/organization/mail-rules` | `mail:manage_sending` |
| POST | `/organization/mail-rules/stop-all` | `mail:manage_sending` |
| GET, POST | `/missions/{id}/emails`, `/next`, `/stop` avec `?by_rule=true` | celles de la 041 |

## Droits de chaque rôle Postgres (migration 0040)

| Rôle | `email_rules` | `email_rule_contents` | `email_batches.rule_id` |
|---|---|---|---|
| `forge_app` | lire dans l'organisation ; insérer les siennes ; modifier les siennes, et seulement **finir** celles des autres | tout, RLS organisation **et** personne | lire, insérer ; jamais modifier |
| `forge_expiry` | lire l'identité, l'état et la fin ; modifier l'état | lire la clé, supprimer, **sans lire le contenu** | rien |
| autres | rien | rien | rien |

## Conformité à la constitution

| Principe | Réponse |
|---|---|
| IV, validation humaine | L'exception de l'ADR-0035, et elle seule |
| X, XI | RLS sur les deux tables ; les droits du moment avant chaque message |
| XII | Aucun modèle entre la règle et l'envoi ; une valeur d'un mauvais genre attend |
| VII | Aucune dépendance ; l'envoi est celui de la 041 |

## Tests par critère

| AC | Test |
|---|---|
| AC-1 | `tests/api/test_email_rules.py` |
| AC-2, AC-8 | `tests/api/test_email_rule_rights.py`, `tests/db/test_isolation.py` |
| AC-3 | `tests/outgoing/test_rule.py`, `tests/api/test_email_rule_sending.py` |
| AC-4 à AC-7 | `tests/api/test_email_rule_sending.py`, `tests/db/test_email_expiry.py` |
| AC-9 | `EmailRules.test.tsx`, parcours au navigateur |

Les fichiers de `tests/api` et `tests/outgoing` rejoignent `SECURITY`.

## Risques

- **Un calcul qui contient une date** (« échéance avant le 31/12 ») garde cette date. L'écran montre les phrases du calcul avant l'activation : la personne le voit.
- **Une petite règle se suspend au premier refus** : un refus sur cinq messages dépasse un sur dix. C'est voulu.
