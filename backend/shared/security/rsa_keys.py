"""Typed RSA keys for signed internal principals; never use them as HMAC secrets."""

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_pem_public_key
from jwt.exceptions import PyJWTError


def signing_key(value: str) -> RSAPrivateKey:
    try:
        key = load_pem_private_key(value.replace("\\n", "\n").encode(), password=None)
        if isinstance(key, RSAPrivateKey) and key.key_size >= 2048:
            return key
    except (AttributeError, TypeError, ValueError):
        pass
    raise PyJWTError("Invalid RSA signing key.")


def verification_key(value: str) -> RSAPublicKey:
    try:
        key = load_pem_public_key(value.replace("\\n", "\n").encode())
        if isinstance(key, RSAPublicKey) and key.key_size >= 2048:
            return key
    except (AttributeError, TypeError, ValueError):
        pass
    raise PyJWTError("Invalid RSA verification key.")
