"""MCP server secrets are encrypted and bound to their row (spec 024 P5)."""

from uuid import uuid4

import pytest
from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from app.core.config import Settings

KEY = Fernet.generate_key().decode()


def test_ciphertext_bound_to_server_and_organization() -> None:
    from app.tool_servers.secrets import SecretCipher, UndecryptableSecret

    settings = Settings(_env_file=None, drive_token_encryption_key=SecretStr(KEY))
    cipher = SecretCipher.from_settings(settings)
    assert cipher is not None
    org, server = uuid4(), uuid4()
    secret = SecretStr("secret-marker")
    sealed = cipher.encrypt(org, server, secret)
    assert b"secret-marker" not in sealed
    assert cipher.decrypt(org, server, sealed) == secret
    assert cipher.decrypt(org, server, memoryview(sealed)) == secret
    for wrong_org, wrong_server, data in [
        (uuid4(), server, sealed),
        (org, uuid4(), sealed),
        (org, server, sealed[:-10]),
    ]:
        with pytest.raises(UndecryptableSecret) as error:
            cipher.decrypt(wrong_org, wrong_server, data)
        assert "secret-marker" not in str(error.value)
    with pytest.raises(InvalidToken):
        Fernet(KEY).decrypt(sealed)
    assert KEY not in repr(cipher) and "secret-marker" not in repr(cipher)
    assert "secret-marker" not in repr(cipher.decrypt(org, server, sealed))


@pytest.mark.parametrize("key", [None, "", "invalid"])
def test_key_absent_or_invalid(key: str | None) -> None:
    from app.tool_servers.secrets import SecretCipher

    settings = Settings(_env_file=None, drive_token_encryption_key=SecretStr(key) if key else None)
    assert SecretCipher.from_settings(settings) is None
