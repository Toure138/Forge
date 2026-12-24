"""The reusable parts of the Analyst (spec 012, FR-25; ADR-0013, ADR-0014): search, read, write and
limit. The fifth one, the approval, is `app/services/analyses.py`. They know neither the analyses
nor the workflows (spec 018): the caller gives them what is its own.

Each part applies its own checks, whoever calls it. It takes two mandatory objects: the access of
the person to the documents (`services/document_access.py`) and the meter (`limits.py`), without
which it can neither read nor call the model.
"""
