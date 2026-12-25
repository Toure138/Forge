# ADR-0017 — Liens ouverts après confirmation, et bibliothèques d'affichage des réponses

**Statut** : accepté le 25 décembre 2026  
**Date** : 25 décembre 2026  
**Spec** : [025](../../specs/025-rendu-des-reponses/spec.md)  
**Complète** : [ADR-0002](0002-architecture-rag-multi-organisations.md), D13 et septième amendement

## Contexte

Une réponse de modèle s'affiche en texte brut dans la Discussion, et avec quatre formes chez l'Analyste et dans les workflows. L'utilisateur veut un affichage complet : liens, code, tableaux, formules.

Une réponse reste un **texte non fiable** : un document piégé peut en dicter une partie. Deux dangers :

- exécuter quelque chose dans la page de Forge ;
- faire sortir une information par une adresse, chargée toute seule (image) ou ouverte par la personne (lien).

Jusqu'ici, aucun lien n'était cliquable. Et `RichText`, écrit à la main, ne peut pas grandir jusqu'à lire tout le Markdown.

## Décision

1. **Un lien s'ouvre seulement après une confirmation**, demandée à chaque fois, qui montre l'adresse entière et des avertissements. Seules les adresses complètes en `https://` ou `http://`, sans nom d'utilisateur ni caractère invisible, sont proposées. Rien n'est chargé avant « Ouvrir ». Dans la réponse, le lien est un bouton, jamais un `<a>`.
2. **Les images distantes restent interdites**, sans exception (constitution XII).
3. **Aucun HTML n'est produit ni interprété.** Le texte devient un arbre, et l'arbre des éléments React. Une bibliothèque qui rend une chaîne HTML n'est pas acceptée.
4. **Bibliothèques** : `mdast-util-from-markdown` et quatre extensions GFM pour lire ; `katex` pour les formules, sans commande qui charge ou modifie quelque chose ; `lowlight`, avec les grammaires de `highlight.js`, pour la couleur du code.
5. **Un numéro de source vient toujours du texte vérifié par le serveur**, jamais d'une mise en forme. Serveur et interface lisent les codes et les formules avec la même règle, prouvée par les mêmes cas. Au moindre désaccord, le numéro reste du texte.

## Règles remplacées

| Règle | Avant | Maintenant |
|---|---|---|
| Spec 004, FR-59 et AC-74 | liens jamais cliquables, adresse en texte | lien après confirmation ; la partie sur les images reste entière |
| Spec 012, FR-10 et AC-7 | aucun lien cliquable dans un résultat de l'Analyste | idem |
| Spec 018, FR-20 | pas de lien actif dans un résultat de workflow | idem |
| `docs/frontend/securite.md`, « Texte brut » | mise en forme par `RichText`, quatre formes, deux agents ; aucune forme qui porte une adresse ; `saveBlob` seul lien créé | mise en forme par `Answer`, pour toutes les réponses ; un `<a>` de plus, dans la fenêtre de confirmation |

Restent en **texte brut** : questions, passages cités, noms de documents et de bases, titres, textes saisis.

## Alternatives considérées

| Option | Pour | Contre |
|---|---|---|
| Garder les adresses en texte | Risque le plus faible | La personne copie l'adresse sans aucun avertissement ; refusé par l'utilisateur |
| Liens directs | Le plus simple | Un clic suffit à envoyer une information à un site choisi par un document piégé |
| Liste de sites de confiance | Moins de confirmations | Un site connu peut aussi recevoir une information dans l'adresse |
| Étendre `RichText` | Aucune dépendance | Un lecteur Markdown maison à entretenir |
| `react-markdown` | Sûr, répandu | Deux conversions et 11 dépendances de plus, pour des composants tous remplacés. C'est le repli |
| MathJax ; Temml | Très complet ; plus léger | Bien plus gros ; moins répandu, défauts signalés dans Chromium |
| Shiki ; Prism | Couleurs plus fidèles ; petit | Bien plus lourd ; API tournée vers le HTML |

## Conséquences

**Plus facile** : une réponse se lit de la même façon partout. Les specs 026 et 027 ajoutent un genre de bloc sans toucher aux autres.

**Plus difficile** : douze paquets à suivre dans l'interface, et une règle de lecture écrite deux fois, en Python et en TypeScript. Toute modification de l'une impose l'autre et le fichier de cas commun.

**Risques assumés**

- Une information peut se cacher dans le chemin ou le nom du site, pas seulement après `?`. Aucun avertissement ne le voit ; la personne décide avec l'adresse entière sous les yeux.
- Une personne pressée peut confirmer sans lire.
- `lowlight` n'a rien publié depuis décembre 2024, et son moteur `highlight.js` 11.11 n'est plus le dernier. Les grammaires, où se trouvent les défauts de lenteur corrigés récemment, viennent donc de la version 11.13.

**À surveiller**

- Les alertes de sécurité de `katex` et `highlight.js`. En cas de faille dans le moteur de `lowlight` : forcer la version corrigée, ou retirer la couleur du code. L'affichage reste complet sans elle.
- Le journal des versions de `highlight.js` : ses corrections de lenteur n'ont pas toujours d'alerte publiée.
