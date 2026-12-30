# ADR-0036 — Le copilote agit sur la page : le serveur propose, l'extension décide de ce qui est permis

**Statut** : accepté le 30 décembre 2026 (recommandation de l'agent, acceptée d'avance par l'utilisateur)  
**Spec** : [043](../../specs/043-copilote-agit-sur-la-page/spec.md)  
**Complète** : [ADR-0027](0027-lien-du-copilote-navigateur.md), dont tout reste vrai. Son manifeste gagne un droit **facultatif**, décrit au point 5.

## Contexte

Avec la 042, l'extension lit une page sur un geste et ne change rien. Agir est plus grave : le site ne sait pas que ce n'est pas la personne, une page peut contenir des ordres cachés, et le modèle lit cette page. Aucune détection d'un texte piégé n'est sûre.

## Décision

1. **Le modèle ne fait que proposer, dans des champs fermés** : un numéro d'élément, un genre, une valeur, une origine. Le serveur rejette toute la proposition au premier défaut. Il n'envoie jamais de code, de sélecteur ni d'adresse.
2. **L'extension est la seule juge de ce qui peut se faire.** Les gestes interdits, les valeurs interdites et « ce clic engage-t-il ? » sont des règles écrites dans l'extension. Elle les applique à toute proposition, comme si le serveur était hostile. Le modèle et le serveur ne peuvent pas les lever.
3. **Le doute engage.** Un clic n'est sans effet que s'il a la forme connue d'un onglet, d'un dépliant ou d'un tri, hors d'un formulaire d'envoi, et sans mot qui engage. Tout le reste demande sa propre confirmation, au moment de le faire.
4. **Le même élément, ou rien.** L'extension garde, dans son monde isolé de la page, la référence des éléments montrés. Juste avant chaque geste elle compare la page, le nom, la valeur de départ et la visibilité réelle à l'écran. Un écart arrête tout.
5. **Un droit par site, facultatif, donné au premier usage** : `optional_host_permissions`, demandé par Chrome pour le seul site de la page. Rien n'est demandé à l'installation. La personne le retire quand elle veut.
6. **Les nouvelles valeurs n'entrent pas dans la page avant l'accord.** Les éléments y sont entourés et numérotés ; les valeurs, l'ancienne et la nouvelle, sont dans le panneau. Écrire une valeur dans la page, même en décoration, la ferait déjà sortir.
7. **Un lien qui peut agir se confirme à part.** Un lien d'avant la 043 ne le peut pas.

## Options écartées

| Option | Raison |
|---|---|
| Le modèle dit si un clic est sans risque | Une page piégée lui ferait dire oui |
| Une boucle « regarder, agir, regarder » menée par le modèle | La personne n'approuverait jamais une liste ; chaque lecture ouvre une nouvelle injection |
| Piloter Chrome par son protocole de débogage | Droit immense, bandeau permanent, tous les sites |
| `host_permissions` sur tous les sites | Demandé à l'installation, pour des sites jamais utilisés |
| Montrer la nouvelle valeur dans la page avant l'accord | La page la lirait (point 6) |
| Détecter les pages piégées | Aucune détection n'est sûre ; l'accord reste la protection |

## Conséquences

- **Plus facile** : une faute du modèle ou du serveur ne peut ni payer, ni écrire un mot de passe.
- **Plus difficile** : des boutons sans danger demandent une confirmation, et des champs aux composants très personnalisés ne se remplissent pas.
- **Limite connue** : une page peut déguiser un bouton d'envoi en onglet. Elle ne le peut que sur un site que l'organisation a mis dans sa liste.
