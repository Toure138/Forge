# ADR-0011 : Un modèle juge pour la fidélité des réponses, et la mémoire du niveau 3

- **Statut** : accepté par l'utilisateur le 2026-12-22, avant la campagne commune 007-T023 et 008-T021, abandonnée le même jour par décision de l'utilisateur ; la décision vaut pour toute campagne future
- **Date** : 2026-12-22
- **Spec liée** : specs/008-agent-rag-robuste (FR-15, FR-16, Q5)
- **Précise** : ADR-0006, qui demandait un ADR dédié pour un LLM-juge. **Amende** sa décision 7 (mémoire de la phase B).

## Contexte

La spec 008 demande de mesurer la **fidélité** : pour chaque affirmation citée, le passage cité la soutient-il ? Comparer des mots ne suffit pas, car une réponse reformule, traduit ou résume. Relire toutes les affirmations à la main à chaque campagne n'est pas tenable.

Un juge est lui-même un modèle : il se trompe, il coûte, et il peut favoriser ses propres réponses. L'ADR-0006 l'avait écarté pour la spec 005 et renvoyé à une décision séparée.

Les étapes de la 008 posent aussi un problème de mémoire. Une question réécrite par le modèle n'est connue que pendant la phase B : son vecteur ne peut pas être préparé en phase A, alors que l'ADR-0006 terminait bge-m3 avant cette phase.

## Décision

1. **Un juge, dans l'outil d'évaluation seulement.** Aucun code de `app/` ne l'utilise ; aucune réponse n'est jugée en service.
2. **Une affirmation à la fois.** Le juge reçoit l'affirmation et les passages qu'elle cite, échappés comme des données. Il n'a aucun outil et répond `SUPPORTED` ou `NOT_SUPPORTED`. Toute autre réponse compte comme « non jugée », à part, et n'est jamais devinée.
3. **Le juge est Claude Opus 5.5**, construit par `get_chat_model`, y compris pour ses propres réponses. Le changer rend les taux incomparables : il faut le dire dans le rapport.
4. **Relecture humaine obligatoire.** L'utilisateur relit 20 affirmations tirées de façon déterministe, avec en priorité celles jugées non soutenues. Le taux de fidélité se publie toujours avec l'accord entre le juge et la relecture. Sans relecture, il reste provisoire.
5. **Un indicateur, pas une porte.** Le taux ne bloque pas `check.ps1` et ne remplace ni la vérification des citations, ni les contrôles de fuite.
6. **Coût compris dans l'accord.** L'annonce affiche le juge sur sa propre ligne, au plus haut (120 affirmations), et le plafond de la campagne le couvre. Seul le jeu fictif est envoyé au juge.
7. **Mémoire au niveau 3** (amende la décision 7 de l'ADR-0006, accepté par l'utilisateur le 2026-12-22). Le service d'embeddings reste allumé en phase B pour un modèle **distant**, puis s'arrête avant le modèle local. Le modèle local répond aux questions isolées, étapes désactivées ; sa mesure avec les étapes est reportée. bge-m3 et le modèle local ne sont toujours jamais chargés ensemble.

## Alternatives considérées

| Option | Pour | Contre |
|---|---|---|
| Relecture humaine seule | fiable, gratuite | trop longue à chaque campagne |
| Comparaison de mots ou de vecteurs | gratuite, déterministe | juge fausse une bonne traduction, et juste une négation oubliée |
| Juge d'un autre fournisseur | moins de complaisance envers Claude | second fournisseur payant à configurer ; à reconsidérer si la relecture montre un biais |
| Modèle local comme juge | gratuit | `qwen3:1.7b` trop faible ; sa propre fidélité est ce qu'on mesure |
| Bibliothèque d'évaluation (Ragas…) | métriques prêtes | dépendance nouvelle, prompts moins maîtrisés (constitution VII) |
| Charger bge-m3 et le modèle local ensemble | mesure complète | dépasse la mémoire du poste |

## Conséquences

- **Positives** : la fidélité devient comparable d'une campagne à l'autre, et l'erreur du juge est chiffrée à côté du taux.
- **Négatives** : le juge n'est pas déterministe ; il ajoute environ 1 $ au plus haut par campagne ; un biais envers Claude reste possible.
- **À surveiller** : un faible accord avec la relecture, ou beaucoup de « non jugées », interdit de conclure sur le taux. L'effet des étapes de la 008 sur le modèle local reste inconnu.
