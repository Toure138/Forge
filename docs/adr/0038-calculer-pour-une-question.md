# ADR-0038 : une question sur un tableau joint déclenche un calcul de Forge

- **Statut** : accepté (2026-12-31, spec 048)
- **Complète** : [ADR-0026](0026-missions-plan-propose-controle-puis-execute.md), [ADR-0037](0037-lire-un-fichier-joint-sans-l-indexer.md)

## Contexte

L'agent `rag` n'a aucun outil. Un total demandé sur un fichier joint était donc additionné par le modèle, qui peut se tromper. Le calcul exact de la 035 n'existait que dans une mission.

## Décision

- Quand un tableau est joint, un nœud `calculate` précède la réponse. Le modèle y remplit une **fiche** (`Recipe`, opérations fermées) à partir des colonnes et de 5 lignes. Forge la contrôle, puis calcule. Une fiche vide veut dire qu'il n'y a rien à calculer.
- La fiche passe par le format « outil » du fournisseur, mais elle est **lue, jamais exécutée**, comme le plan d'une mission. Le nœud `generate`, qui lit les documents en entier, ne reçoit toujours aucun outil.
- Les nombres du texte sont comparés au calcul. Un écart est signalé, et le calcul reste affiché.
- On garde de quoi refaire le calcul (`conversation_messages.calculations`), jamais une ligne du fichier.

## Conséquences

- Un ou deux appels de plus par question quand un tableau est joint. Le coût annoncé les comprend.
- Un modèle qui ne sait pas remplir une fiche ne calcule pas : la réponse le dit et ne donne pas de total.

## Écarté

- Laisser le modèle écrire du code ou du SQL : exécution non maîtrisée.
- Détecter un calcul par mots-clés : trop de questions manquées.
