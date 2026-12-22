"""Google Drive connector (spec 006, ADR-0007).

With `app/auth/google.py` (the sign-in to Forge), this package is the ONLY code that talks to
Google: the Drive OAuth authorization (`oauth.py`), the encryption of the refresh tokens and the
in-memory access tokens (`tokens.py`), the Drive v3 client and the classification of its answers
(`client.py`), the `httpx` transport limited to Google's hosts (`transport.py`) and the technical
log `forge.drive` (`log.py`). No other module may name a Google host (AST guard of
`tests/test_single_model_path.py`, spec 006 T021).

Everything that comes from Drive is untrusted data: identifiers are validated against `DriveId`
before entering a URL or a query, names are truncated and shown as plain text, and nothing of a
file (name, path, content) nor any token reaches a log.
"""
