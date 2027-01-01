# Plan de la spec 062

- `app/registry/discovery.py` : un `POST /search` à une adresse écrite dans le code, avec les protections de l'ADR-0020 et de l'ADR-0043 (IP publique épinglée, aucune redirection, aucun cookie, taille et délai bornés). Lecture : `metadata.mcpUrl` seulement, hôte en `.hf.space`.
- `services/registry.py` : `found_online` calcule l'état de chaque outil, comme pour le registre.
- Route `POST /tool-servers/discovery` (corps, pour que les mots ne soient dans aucune adresse) → `DiscoveredServers`. Aucune table, aucune migration : rien n'est gardé.
- Interface : `DiscoveryCatalogue.tsx`, ouvert par « Chercher sur Hugging Face » à côté du registre.
- [ADR-0047](../../docs/adr/0047-chercher-un-outil-en-direct-sur-hugging-face.md).
