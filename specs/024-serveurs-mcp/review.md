# Relecture de la spec 024 — Outils des serveurs MCP

**Verdict : implémentation terminée, vérifications ciblées vertes.** Le contrôle global reste différé à la fin de la série. L'essai public facultatif est préparé et reste soumis à accord.

| Critère | Vérification |
|---|---|
| AC-1 | Permissions, liste d'hôtes, disponibilité, ToolServersPanel. |
| AC-2 | Schémas, routes, création et relecture, niveau obligatoire, suppression et gestion du secret. |
| AC-3 | Catalogue, empreinte, outils inutilisables, ouverture et classement, limite 20. |
| AC-4 | Droits et routes des quatre rôles, invisible selon les permissions, disponibilité. |
| AC-5 | Réseau épinglé, DNS public, TLS, redirections et transports factices ; deux gardes réseau et parcours des routes. |
| AC-6 | Chiffrement lié à la ligne, secret seulement dans Authorization, tests de fuite et garde. |
| AC-7 | Choix au début de la Discussion, identité et appels lus, serveur figé par le backend. |
| AC-8 | Modèles relus selon le niveau du serveur et contrôlés à chaque exécution. |
| AC-9 | Assistant principal seul ; outils modifiés retirés, description échappée. |
| AC-10 | Pause, paramètres entiers, clic explicite, refus, reprise du flux et résultat annoncé. |
| AC-11 | Confirmation personnelle, échéance, droits et empreinte revérifiés, consommation unique et garde. |
| AC-12 | Limites réseau, réponse et appels, absence de nouvel essai, arrêt et avertissement de l'interface. |
| AC-13 | Réponse externe délimitée, texte seul, garde d'échappement, rendu React en texte. |
| AC-14 | Empreintes relues, outil modifié absent jusqu'à réapprobation, garde. |
| AC-15 | Isolation organisationnelle et personnelle ; droits SQL et routes ; garde RLS. |
| AC-16 | Retrait des outils, continuation et avis unique. |
| AC-17 | Audit et journaux sans paramètres, réponses, adresse entière ou secret ; garde adresse. |
| AC-18 | Navigation clavier réelle dans Chrome 1 280 et 360 px et tests des composants ; captures/ contient 12 preuves. |
| AC-19 | Essai public préparé ; non effectué. |

## Vérifications

Le navigateur a monté l'application Forge et son interface réelle avec des réponses d'API fictives. Les deux parcours ont utilisé Tab, les flèches, Espace et Entrée. L'ajout, le classement, le choix, la lecture, l'accord et le refus sont accessibles aux deux largeurs ; pas de débordement horizontal du document. Les tests backend distincts passent par les vraies routes, le faux serveur MCP, le faux résolveur et la base forge_test. Le navigateur n'était pas relié directement à cette base de test.

Les huit mutations de sécurité désignées dans les tâches ont été vues rouges et restaurées, avec les empreintes vérifiées au Journal. Les deux inventaires historiques de routes ont été complétés avec les routes MCP explicitement revues et les tests corrigés passent. Ruff, mypy, lint et typecheck passent. Les réponses et paramètres ne sont affichés que comme texte non interprété.

## Suite

La spec 014 peut commencer sur la branche suivante. Le check global et la fusion dans main restent différés jusqu'à la fin des specs prévues.
