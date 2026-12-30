# ADR-0029 — Recherche web : Forge envoie lui-même, montre le texte exact, et choisit les pages par le code

**Statut** : accepté le 30 décembre 2026, par l'accord donné d'avance par l'utilisateur  
**Date** : 30 décembre 2026  
**Spec** : [037](../../specs/037-recherche-web/spec.md)  
**Complète** : [ADR-0026](0026-missions-plan-propose-controle-puis-execute.md) (point 4 : une donnée privée ne sort qu'après accord sur le texte exact)

## Contexte

C'est la première fois que Forge joint des adresses qu'aucun administrateur n'a choisies. Deux dangers : une recherche ou une adresse peut transporter un texte privé, et une page peut contenir des ordres pour le modèle.

## Décision

1. **Forge envoie lui-même.** Un moteur à part, Brave Search, appelé par le code. La recherche intégrée d'un fournisseur de modèle ne permet ni de montrer, ni d'arrêter le texte exact.
2. **Le modèle n'écrit jamais une adresse.** Il écrit des mots. Le code ouvre les pages dans l'ordre du moteur, ou les adresses que la personne a écrites, que le modèle désigne par un numéro. La session web garde la liste des adresses connues et refuse toute autre, avant le réseau.
3. **Ce qui part est montré.** Les recherches du plan sont approuvées avec lui et partent avant toute lecture de document. Celles d'une révision suivent l'étiquette la plus stricte de tout ce qui a été lu : public, elles partent ; privé standard, la Mission attend l'accord sur le texte exact ; confidentiel, refus sans question.
4. **L'accord ne quitte pas l'exécution.** Il vaut une fois, 10 minutes au plus, tant que la personne regarde. La base ne reçoit que la décision et les mots corrigés, effacés aussitôt lus.
5. **Une page est jointe comme un serveur MCP de la 024** : HTTPS, adresse publique vérifiée puis épinglée, ni cookie, ni identité, ni page d'origine ; `robots.txt` respecté ; redirection seulement dans le même site.
6. **Les pages vivent en mémoire.** Elles servent aux tâches « Lire » et « Rédiger » par la même interface que les documents, avec une base réservée au web et l'étiquette « public ». Seul l'extrait cité est gardé, avec la Mission de son auteur.

## Options écartées

| Option | Raison |
|---|---|
| Recherche fournie par le modèle (Google, Anthropic) | Forge ne voit ni ne contrôle ce qui part |
| Tavily | Peut transmettre les recherches à d'autres index |
| Google Custom Search | S'arrête le 1er janvier 2027 |
| Un navigateur sans écran | Exécute les scripts des pages ; bien plus de risques, pour peu de pages en plus |
| Laisser le modèle choisir parmi les pages trouvées | Un choix après lecture d'un document privé est une sortie |

## Conséquences

- **Plus facile** : prouver ce qui est parti ; une seule classe parle au web.
- **Plus difficile** : une page rendue par un script est vide pour Forge ; elle est passée.
- **À surveiller** : Brave garde les recherches 90 jours, sauf contrat Entreprise. L'écran de réglage le dit.
- **Limite connue** : le texte caché par une feuille de style ou par une couleur n'est pas reconnu. Il n'obtient rien de plus qu'un texte visible : aucune page ne peut agir.
