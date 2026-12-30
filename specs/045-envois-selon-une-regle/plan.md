---
spec: "045"
status: draft
created: 2026-12-30
---

# Plan 045 — Envois automatiques selon une règle approuvée d'avance

> **En attente.** Ce plan ne s'applique qu'après l'accord explicite de l'utilisateur sur l'[ADR-0035](../../docs/adr/0035-envois-selon-une-regle-approuvee.md), qui amende la constitution. La spec reste en `draft`, et aucun code n'est écrit.

## Approche

### P1. La règle

Table `email_rules` (prochaine migration libre), RLS forcé « organisation ET personne » :

| Colonne | Contenu |
|---|---|
| `workflow_id` | la méthode, clé composée, `ON DELETE CASCADE` ; une règle active au plus par personne et par méthode |
| `content` | chiffré par `EmailSeal`, avec un libellé propre : objet, texte, genre de chaque emplacement, colonne d'adresses ou liste écrite, forme du tableau |
| `method_digest` | empreinte du plan figé : une méthode changée suspend la règle (FR-7) |
| `connection_id` | l'autorisation `gmail.send` du moment : une autre suspend la règle |
| `per_sending`, `per_day`, `every_days`, `ends_at` | les bornes de FR-2, aussi en `CHECK` |
| `status`, `reason` | `draft`, `active`, `suspended`, `ended`, et un motif fermé |
| `last_counts` | les nombres des trois derniers envois |

`organizations.mail_rules`, booléen, faux par défaut.

### P2. Créer et essayer

- Possible après deux lots `finished` de la même méthode, sans refus ni incertain, comptés dans `email_batches` (FR-1). Il faut une colonne `email_batches.method_id`, puisque la conversation peut être effacée ; le lot ne garde rien d'autre.
- Le texte de départ est celui du dernier lot confirmé. La personne le corrige ; chaque emplacement reçoit un genre : nom, date, nombre, référence.
- L'essai lance la méthode comme une Mission ordinaire. Il montre les messages que la règle ferait partir, marqués « essai ». Rien n'appelle Gmail.
- « Activer » demande une session ouverte depuis moins de 10 minutes (`sessions.created_at`), et porte l'empreinte de ce que montre l'écran.

### P3. Envoyer

- Une Mission lancée depuis cette méthode, par la même personne, n'appelle **aucun modèle** pour le texte : `outgoing/batch.filled` reçoit le texte fixe de la règle.
- `outgoing/rule.py`, pur, compare chaque message à la règle : genre et longueur des emplacements, origine de l'adresse, dernier envoi à cette adresse, nombre. Il rend deux lots.
- Le lot conforme naît `sending`, avec `rule_id` ; le reste naît `draft`. L'unicité d'un lot par mission devient « par mission et par sorte ».
- `email_sending.send_next` ne change pas. `_why_not` relit en plus la règle : active, non finie, permise par l'organisation. Couper agit donc avant le message suivant (FR-10).
- La fréquence par destinataire demande une seconde empreinte dans `email_sendings`, celle de l'adresse seule, gardée 7 jours.

### P4. Se suspendre

Avant le premier message : plus de 1,5 fois la moyenne des trois derniers envois, forme du tableau, méthode, texte ou autorisation changés → tout devient un lot ordinaire. Pendant : un message incertain, ou plus d'un refus sur dix. La personne le lit dans le compte rendu et sur la règle.

### P5. Voir, couper, administrer

- `GET /email-rules`, `POST /email-rules`, `POST /email-rules/{id}/activate`, `DELETE /email-rules/{id}`, `POST /email-rules/stop-all`.
- `GET /organization/mail-rules`, `PUT` du réglage, `POST /organization/mail-rules/stop-all`. Un administrateur voit l'auteur, l'état, la fin et des nombres, par une fonction `SECURITY DEFINER` qui ne lit pas `content`.
- Départ, passage en Invité, retrait de l'autorisation, méthode supprimée : la règle finit dans la même transaction, et `_why_not` la refuserait de toute façon.

## Conformité à la constitution

| Principe | Réponse |
|---|---|
| IV, validation humaine | **Exige l'amendement de l'ADR-0035** |
| X, XI | Règle personnelle, RLS sur la personne ; ses droits du moment avant chaque message |
| XII | Aucun modèle entre la règle et l'envoi ; une valeur d'un mauvais genre attend |

## Tests par critère

| AC | Test |
|---|---|
| AC-1 | `tests/api/test_email_rules.py` |
| AC-2, AC-8 | `tests/api/test_email_rule_rights.py`, `tests/db/test_isolation.py` |
| AC-3 | `tests/outgoing/test_rule.py` |
| AC-4 à AC-7 | `tests/api/test_email_rule_sending.py` |
| AC-9 | `EmailRules.test.tsx`, parcours au navigateur |

## Volume

22 tâches estimées, découpées seulement après l'accord. Aucune dépendance nouvelle.
