import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from rag_acl.identity import DelegationVerifier

GROUPS = {"/nebulosa/soporte": "soporte"}


def keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    public = key.public_key().public_bytes(serialization.Encoding.PEM,
                                           serialization.PublicFormat.SubjectPublicKeyInfo)
    return private, public.decode()


PRIVATE, PUBLIC = keypair()
VERIFIER = DelegationVerifier("w", PUBLIC, "rag-mcp-server", GROUPS)


def token(key=PRIVATE, **changes):
    now = int(time.time())
    claims = {"iss": "w", "aud": "rag-mcp-server", "sub": "CLI-1", "iat": now, "exp": now + 60,
              "act": {"sub": "politica"}, "groups": ["/nebulosa/soporte"]}
    claims.update(changes)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")


def test_roles_come_from_groups():
    principal = VERIFIER.verify(token())
    assert principal.subject == "CLI-1" and principal.roles == ("soporte",)


def test_unknown_groups_give_nothing():
    assert VERIFIER.verify(token(groups=["/otro"])).roles == ()


@pytest.mark.parametrize("changes", [{"act": None}, {"act": "x"}, {"aud": "rag-acl"}, {"iss": "x"},
                                     {"exp": 1}, {"sub": None}])
def test_rejected(changes):
    assert VERIFIER.verify(token(**changes)) is None


def test_foreign_signature_is_rejected():
    assert VERIFIER.verify(token(keypair()[0])) is None
