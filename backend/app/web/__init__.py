"""The web: the only door of Forge to addresses that no administrator chose (spec 037; ADR-0029).

`session.WebSession` is what the agents use; the other modules are its parts. Neither a database
nor a model here. Nothing in this package logs or raises a text with an address, a site, a search
or a page: `WebError` only carries a closed word.
"""
