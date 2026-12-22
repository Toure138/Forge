# Connecteur Drive

Détail des conventions du frontend. Les règles essentielles sont dans `frontend/CLAUDE.md`.

## Connecteur Drive (spec 006, ADR-0007)
- **Un seul lien** construit depuis une donnée de Drive : « Ouvrir dans Drive » (`OpenInDrive`). Le serveur vérifie l'accès et rend un identifiant ; `driveOpenUrl` le valide et le pose sur l'adresse fixe de Drive ; `target="_blank"`, `rel="noopener noreferrer"`, `referrerPolicy="no-referrer"`. Un identifiant mal formé ne donne aucun lien.
- **Texte brut** : noms, chemins et adresses venus de Google sont du texte React.
- **Aucun oracle** : ne jamais dire ni laisser deviner qu'un fichier est exclu, même devant une liste vide. Le seul avertissement est `DriveNoticeBanner`, une raison fermée indépendante de la question.
- **Mon Drive** appartient à la personne, pas à l'organisation : l'onglet demande `drive:connect`, ou une connexion restante à couper. La connexion à Google se fait par un `POST`, puis la navigation vers l'adresse fixe `/api/drive/authorize`, jamais vers une adresse reçue.
- **Fichiers d'un branchement** : demandés seulement au clic (une page coûte jusqu'à 20 vérifications chez Google).
- **Journal** : les champs `drive_*` d'une entrée d'usage ne sont jamais affichés (`OPERATOR_ONLY_DETAILS`).
