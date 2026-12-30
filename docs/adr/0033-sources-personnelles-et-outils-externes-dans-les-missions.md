# ADR-0033 — Courriels, agenda et outils externes dans une Mission : tout paramètre est une sortie

**Statut** : accepté le 30 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)  
**Date** : 30 décembre 2026  
**Spec** : [044](../../specs/044-connecteurs-comme-capacites/spec.md)  
**Amende** : [ADR-0020](0020-outils-de-serveurs-mcp-dans-l-assistant.md) (point 7 : outils réservés à l'assistant ; point 8, D13 : jamais avec un document), [ADR-0032](0032-lecture-de-l-agenda-en-lecture-seule.md) et [ADR-0019](0019-lecture-gmail-en-lecture-seule.md) (lecture dans un workflow seulement). **Suit** : [ADR-0026](0026-missions-plan-propose-controle-puis-execute.md), points 3, 4 et 11 ; [ADR-0029](0029-web-sorties-montrees-pages-choisies-par-le-code.md), dont il reprend l'accord sur un texte exact.

## Contexte

La 024 interdit de réunir documents et outils externes : un modèle qui lit un document privé pourrait l'écrire dans un paramètre. Les étiquettes (033) et l'accord sur un texte exact (037) permettent de lever cette séparation dans les Missions, **et là seulement**.

Trois faits du code comptent :

- **F1.** Une Mission dure 30 minutes au plus et ne garde aucun texte en base (ADR-0026, point 10). Une liste de courriels à valider pendant 24 heures, comme dans un workflow, est donc impossible sans tout refaire.
- **F2.** Un courriel est servi par le même accès qu'un document (`PersonalAccess`), une page web aussi (`WebAccess`) : lire, rédiger et vérifier les citations ne changent pas.
- **F3.** Un outil classé « lecture » reçoit quand même ses paramètres : une recherche « Dupont, 1 240 € » donne l'information.

## Décision

1. **Trois capacités** entrent au registre : `mail` (chercher et lire ses courriels), `calendar` (lire son agenda), `tool` (appeler un outil externe). Les deux premières n'envoient rien et ne reçoivent rien : leurs mots, leur période et leur nombre sont dans le plan approuvé. La troisième **envoie toujours**, même en lecture (F3).
2. **Déposer n'est pas une tâche.** Le plan dit seulement qu'un dépôt est voulu ; la confirmation de la 022 vient après le résultat, une fois par dépôt. Un dépôt fait par une tâche partirait avant que la personne ait lu le texte.
3. **Une étiquette de plus**, `server_confidential`, entre « privé standard » et « privé confidentiel » : ce qu'un serveur confidentiel a répondu. Elle ne peut repartir que vers lui, avec accord. En base, elle s'écrit « privé confidentiel » : plus strict, jamais moins.
4. **Une seule règle pour un appel**, dans le code, d'après l'étiquette de tout ce qui a servi à écrire ses paramètres :

   | Étiquette | Outil de lecture | Outil d'action |
   |---|---|---|
   | Public (écrits dans le plan approuvé) | part | accord |
   | Privé standard | accord | accord |
   | Serveur confidentiel | accord si le serveur est confidentiel maintenant, sinon refus | idem |
   | Privé confidentiel | refus | refus |

5. **Un seul serveur par Mission**, contrôlé dans le plan.
6. **Les paramètres sont dans le plan**, ou écrits par le modèle pendant la Mission, d'après ce que la tâche reçoit. Dans les deux cas, Forge les vérifie contre le schéma vu par l'administrateur, et rien ne part sans passer par la règle ci-dessus.
7. **La liste de courriels, d'événements ou d'appels est montrée pendant que la Mission est ouverte**, 10 minutes au plus, comme un envoi de la 037 (F1). Sans réponse, la tâche échoue, les autres finissent, le résultat dit ce qui manque.
8. **Une révision ne peut ajouter aucune de ces trois capacités.** Elle est écrite après lecture : ce serait un modèle qui choisit d'ouvrir une boîte ou d'appeler un outil.
9. **Le serveur est vérifié à chaque tâche** par la connexion de la 024 (`external_run`) : permission, niveau, hôte, empreinte de l'outil en direct. Un outil modifié depuis le plan ne part pas.
10. **Les réponses restent en mémoire.** Seuls sont gardés les extraits cités d'un outil, avec serveur, outil et heure, et une référence chiffrée des courriels et événements cités.

## Options écartées

| Option | Raison |
|---|---|
| Donner les outils à l'agent d'une Mission, comme à l'assistant | Un modèle qui a lu un document choisirait l'appel et ses paramètres |
| Croire « lecture seule » | F3 |
| Attendre 24 h en gardant l'état chiffré | Des passages de documents en base, contre l'ADR-0026 ; et une exécution approuvée hier avec les droits d'hier |
| Traiter la réponse d'un serveur confidentiel comme « privé confidentiel » | Un deuxième appel au même serveur, d'après sa propre réponse, serait impossible |
| Plusieurs serveurs | Les données de l'un iraient à l'autre |
| Un agent par service | ADR-0026 : un seul agent, des capacités |

## Conséquences

- **Plus facile** : la 041 (envoyer un courriel) et la 045 (envois selon une règle) réutilisent la règle du point 4 et la liste du point 7.
- **Plus difficile** : la personne doit rester devant sa Mission quand elle utilise sa boîte ou un outil. Une méthode lancée puis quittée finira sans ces données.
- **À surveiller** : la relecture de sécurité à part, exigée par la spec ; un test parcourt toutes les paires entrée privée et sortie du registre, et échoue si une capacité nouvelle n'y est pas.
- **Inchangé** : l'assistant de la Discussion garde la règle de la 024, sans document.
