---
spec: "044"
created: 2026-12-30
---

# Plan 044 — Courriels, agenda, Google Docs et outils externes dans une Mission

## Approche

Une Mission sait déjà lire autre chose qu'un document : une page web, servie comme un document par `WebAccess`, avec une base réservée. Un courriel, un événement et la réponse d'un outil prennent le même chemin. Lire, rédiger, vérifier les citations ne changent pas. Ce qui est nouveau tient dans une session par exécution (`Outside`), trois tâches, une règle de sortie et une carte d'accord. Décision d'architecture : [ADR-0033](../../docs/adr/0033-sources-personnelles-et-outils-externes-dans-les-missions.md).

## Points clés

- **P1 — Registre.** `mail` et `calendar` donnent `items`, `tool` donne `replies`. « Lire » et « Rédiger » acceptent les deux ; « Lire un tableau » accepte `replies`. Permissions : `mail:connect`, `calendar:connect`, `agents:use`. `tool` envoie dehors ; les deux autres non.
- **P2 — Étiquettes.** `server_confidential` entre `private_standard` et `private_confidential`. `may_call(label, kind, confidential_server)` rend « part », « accord » ou « refus » (ADR, point 4). `missions.label` garde trois valeurs : la nouvelle s'écrit `private_confidential`.
- **P3 — Plan.** Réglages de tâche, tous montrés :

  | Capacité | Réglages |
  |---|---|
  | `mail` | `words` (peut être vide), `recent_days` (7, 30, 90), `max_documents` (1 à 20) |
  | `calendar` | `words`, `period` (liste fermée de la 029), `max_documents` (1 à 20) |
  | `tool` | `tool` : serveur, hôte, nom, genre, empreinte, `calls` (0 à 20 jeux de paramètres, JSON canonique) ; `max_documents` : nombre d'appels au plus |

  Sans `calls`, la tâche doit recevoir quelque chose, et un modèle les écrira ; avec, elle ne reçoit rien. Problèmes nouveaux : `several_servers`, `unknown_tool`, `wrong_call`. `deposit` sur le plan, comme `slides`.
- **P4 — Ce qui est proposé.** `Offered` (`services/mission_services.py`) : lu au moment de préparer. Une capacité absente n'est pas décrite au modèle, donc un plan qui la nomme est refusé. Son motif habituel est montré à la personne avec le plan (`closed`), jamais un détail d'administration. Rien n'est proposé si « Forge » tient du confidentiel (Q8). Là où aucun service n'a jamais été ouvert, le modèle n'en entend pas parler : le plan dit simplement ce qu'il ne peut pas faire. Outils : noms, descriptions et schémas délimités, 14 000 octets au plus en tout ; ceux qui dépassent ne sont pas proposés.
- **P5 — Offre.** L'empreinte compte aussi le niveau des courriels et de l'agenda, le niveau, l'hôte et l'identifiant du serveur, l'empreinte et le genre de l'outil. Une condition perdue : plus d'offre, avec le motif. Le modèle doit être autorisé au confidentiel si une source l'est ; relu avant chaque appel payant.
- **P6 — Session.** `Outside` (`services/outside.py`) tient les éléments gardés et les réponses ; `OutsideAccess` les sert avec les bases réservées `MAIL_BASE`, `CALENDAR_BASE`, `TOOL_BASE`. Droits relus à chaque lecture par `PersonalAccess`, avec le texte gardé en mémoire de la 023.
- **P7 — Courriels et agenda.** Chercher, montrer la liste, garder ce qui est coché, seulement alors lire. Rien trouvé : pas de question. Refus ou silence : la tâche échoue, cause `no_service`.
- **P8 — Appel.** Préparer les paramètres (plan ou modèle, deux essais) → contrôle du schéma et des limites → règle de P2 → accord groupé si besoin → `external_run`, qui relit tout en direct → appels l'un après l'autre. Un appel en erreur donne une réponse « en erreur », pas de nouvel essai. Une réponse coupée est « lue en partie ».
- **P9 — Accord.** `MissionSending` gagne `mail`, `calendar`, `calls` ; `AnswerSending.kept` : positions cochées. Même colonne `sending`, même durée. Les textes passent par le flux seulement.
- **P10 — Tableau.** Reconnu : une réponse qui est, en entier, une liste JSON de 1 à 5 000 objets plats, avec 1 à 100 clés. Elle est servie comme CSV au calcul. Tout le reste est du texte.
- **P11 — Résultat.** `MissionFinal.outside` : courriels et événements (référence chiffrée, sans titre gardé), outils (serveur, outil, heure, extrait cité). Colonne `missions.outside`. Un courriel cité se rouvre chez Google par `GET /missions/{id}/sources/{n}`.
- **P12 — Dépôt.** `GET` et `POST /conversations/{id}/messages/{id}/exports`, à côté de ceux du fichier (036). Le résultat est relu en base : pas de sceau. Refus si l'étiquette gardée est confidentielle, si une base, une source ou le serveur l'est maintenant, ou si un droit manque. `result_exports.mission_id`.
- **P13 — Fin.** Cause `no_service`, erreur `mission_no_service`. Journal d'usage : nombre d'éléments, d'appels, d'accords, de refus.
- **P14 — Méthode.** Les réglages voyagent avec le plan. Serveur retiré, outil changé, réglage coupé : capacité manquante, comme aujourd'hui. Boîte et agenda : toujours ceux de la personne qui lance. Les mots cherchés et les textes d'un appel se modifient et peuvent contenir une variable ; ni l'outil, ni les noms de ses paramètres. Le brouillon part du plan approuvé, jamais d'un plan révisé, dont les consignes peuvent devoir quelque chose à un courriel. Une Mission à l'étiquette confidentielle donne une méthode confidentielle.

## Droits de chaque rôle Postgres (migration 0037)

| Rôle | `missions.outside` | `result_exports.mission_id` |
|---|---|---|
| `forge_app` | lire, modifier | lire, écrire à l'insertion |
| `forge_worker`, `forge_expiry`, `forge_support`, autres | inchangé : rien | rien |

`run_id` devient facultatif ; une contrainte exige exactement l'un des deux. Clé étrangère composée `(organization_id, mission_id)`, effacée avec la Mission.

## Tests par critère

| AC | Test |
|---|---|
| 1 | `test_mission_services.py` (chaque condition, au plan et pendant l'exécution) |
| 2 | `test_mission_mail.py`, `test_mission_personal.py` |
| 3 | `test_mission_exits.py` : toutes les paires entrée × sortie du registre ; `test_mission_tools.py` |
| 4 | `test_mission_tools.py`, `test_mission_agreements.py` |
| 5 | `test_mission_exports.py` |
| 6 | `test_mission_services_injection.py` |
| 7 | `test_mission_tools.py`, `test_mission_replies.py` |
| 8 | `test_method_services.py` |
| 9 | `test_mission_services_logs.py`, `test_isolation.py` |
| 10 | tests de l'interface, parcours au navigateur |

Rejoignent `SECURITY` : services, sorties, injection, journaux, dépôt, sources.

## Conformité à la constitution

- **IV, XII** : chaque sortie est montrée exacte, puis approuvée ; le modèle n'en décide aucune.
- **X** : aucun texte en base ni dans un journal, hors ce que cite le résultat.
- **XI** : boîte, agenda et droits de la personne courante, relus à chaque étape.

## Risques

- La personne quitte la page pendant une question : la tâche finit sans, et le résultat le dit.
- Un schéma d'outil plus riche que le contrôle léger de Forge : le serveur refusera, la réponse sera « en erreur ».
- Longueur du prompt de préparation : borné, et l'offre de départ (72 000 octets) reste vérifiée.
