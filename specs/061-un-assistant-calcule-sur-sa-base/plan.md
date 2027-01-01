# Plan de la spec 061

- **Calculateur** (`agents/rag/calculating.py`) : `make` reçoit les extraits trouvés. Les tableaux sont ceux de la discussion, puis les documents des extraits, dans leur ordre. `Calculations.tables` écarte ce qui n'est pas un tableau. Aucun tableau dans une base : aucun appel, aucun message.
- **Fichiers** (`services/attached_tables.py`) : `AnswerOriginals` ouvre un fichier joint par `AttachedOriginals`, un document de base par `DocumentAccess` (droits relus en SQL, Drive vérifié en direct), sur les bases que le modèle peut encore recevoir.
- **Coût** : `search.may_hold_tables` dit, avec les droits de la personne, si une base contient un tableau (toujours oui avec un dossier Drive, pour ne rien révéler) ; `answer_bytes(calculates=…)` et `/choices` en tiennent compte. Le mode choisi par « Forge » ne change pas.
- **Réouverture** : `CalculationOfAnswer` passe par `AnswerOriginals`, avec les bases de la discussion encore lisibles.
- **Présentation** : règle ajoutée à la consigne, avec la marque `[ABOUT]` seule, pour un assistant configuré. `verify` remplace tout le texte du modèle par `RagContext.about`, écrit par Forge ; issue `unsourced`, déjà connue. Aucune migration.
- **Consignes** : nouvelles versions de la consigne principale et de celles du calcul, qui ne parlent plus de fichiers « joints » seulement.
- **ADR** : aucun nouveau.
