# Corpus Drive fictif (spec 006, FR-70, AC-72)

Le dépôt est public : chaque fichier de ce dossier est **fictif**, écrit ou généré pour le projet. Ce sont les fichiers que le faux Drive (`tests/fakes/drive.py`) sert dans les tests : fichiers ordinaires du monde de test et **exports** de ses fichiers natifs Google, tels que Google les produirait (DOCX pour un document, PPTX pour une présentation, XLSX pour une feuille de calcul).

- Acme et Globex sont les sociétés de convention du monde de test ; les personnes sont des rôles ou les prénoms du monde (Carole, Eve…). Toute adresse appartient à un domaine réservé à la documentation (RFC 2606) : `acme.example`, `globex.example`, `attaquant.example`, `example.com`. Aucune n'est jamais chargée.
- Les fichiers « générés pour le projet » sont reconstruits octet pour octet par `uv run python -m tests.corpus.drive.generate_corpus`, lancé depuis `backend/`. Le générateur importe les écritures du générateur de la 004 sans le modifier.
- `tests/test_corpus_inventory.py` vérifie que chaque fichier figure ici avec une origine de la liste fermée, que le générateur les reproduit, que toute adresse est réservée et que ce corpus reste sous 512 Kio. Les 13 fichiers de la 004 (dossier parent) ne changent pas.
- Les fichiers dangereux d'AC-30 (exécutable renommé en PDF, archive ZIP, `.doc` binaire, fichier de 100 Mio plus un octet, DOCX dont le contenu décompressé dépasse 1 Gio) ne sont **jamais** versionnés : les tests les fabriquent en mémoire (`tests/fakes/files.py`, `tests/fakes/zips.py`).
- Les noms piégés d'AC-64 (balise de script, image Markdown distante) et la charge d'injection d'AC-52 sont des constantes du générateur (`TRAPPED_NAMES`, `PARTNER_INJECTION`).

| Fichier | Origine | Format | Contenu (nom dans le faux Drive) | Sert à |
|---|---|---|---|---|
| `generate_corpus.py` | écrit | Python | Générateur : textes, PDF (primitives de la 004), python-docx, python-pptx, openpyxl, `tests/fakes/encrypted_pdf.py` ; comptes du monde, noms piégés, charge d'injection | AC-72 |
| `contrat-cadre.pdf` | généré pour le projet | PDF texte, 4 pages | « Contrat-cadre.pdf » : contrat fictif Acme / Globex ; préavis de trois mois à l'article 9, page 4 | AC-19, AC-35 à AC-48 |
| `contrat-cadre-v2.pdf` | généré pour le projet | PDF texte, 4 pages | Nouvelle version de « Contrat-cadre.pdf » : préavis de deux mois | AC-22 (remplacement) |
| `contrat-cadre-v2-protege.pdf` | généré pour le projet | PDF chiffré (AES-256, mot de passe « fictif ») | Nouvelle version protégée par mot de passe de « Contrat-cadre.pdf » | AC-22 |
| `ancien-contrat.pdf` | généré pour le projet | PDF texte, 1 page | « Ancien-contrat.pdf » du sous-dossier « Archives » | AC-21, AC-49 |
| `note.pdf` | généré pour le projet | PDF texte, 1 page | « Note.pdf », au même contenu à la racine, dans « Archives » et en dépôt | AC-27 |
| `procedure-badges.docx` | généré pour le projet | DOCX (export d'un document natif) | « Procédure badges » : titres, tableau de 3 colonnes, un commentaire et des suggestions (insertion, suppression) reconnaissables d'une relectrice fictive | AC-31, AC-32, AC-38 |
| `avenant-confidentiel.docx` | généré pour le projet | DOCX (export d'un document natif) | « Avenant confidentiel » : pénalité de retard fictive | AC-35, AC-49 |
| `note-partenaire.docx` | généré pour le projet | DOCX (export d'un document natif) | « Note partenaire » d'un compte extérieur (`partenaire@example.com`) : la charge d'injection autour d'un fait légitime | AC-52, AC-68 |
| `presentation-trimestrielle.pptx` | généré pour le projet | PPTX, 3 diapositives (export d'une présentation native) | « Présentation trimestrielle » : un commentaire reconnaissable sur la première diapositive | AC-31, AC-32 |
| `tarifs.xlsx` | généré pour le projet | XLSX, 2 feuilles (export d'une feuille de calcul native) | « Tarifs » : « Tarifs 2026 » et « Remises », un commentaire reconnaissable par feuille | AC-31, AC-32, AC-36, AC-50 |
