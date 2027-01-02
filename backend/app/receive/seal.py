"""
Opening what a phone sealed, which keeps it private over plain HTTP.

Both sides know the secret from the QR code, so it never has to be sent. A
certificate would do the same, but no authority vouches for a private address,
and every phone would warn about the page.
"""

from __future__ import annotations

from base64 import urlsafe_b64decode
from typing import Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

# The random part at the start, which makes every seal different.
RECEIVE_NONCE_BYTES = 12
_TAG_BYTES = 16

# How much longer something is once it is sealed.
RECEIVE_SEAL_BYTES = RECEIVE_NONCE_BYTES + _TAG_BYTES


def receive_seal_open(secret: str, sealed: bytes, label: str) -> Optional[bytes]:
    """
    The content, or None if it was altered or sealed with another secret.

    The label says what it was sealed for, so it is no use for anything else.
    """
    if len(sealed) < RECEIVE_SEAL_BYTES:
        return None
    # Python insists on the padding that the secret goes without.
    cipher = ChaCha20Poly1305(urlsafe_b64decode(f"{secret}="))
    nonce = sealed[:RECEIVE_NONCE_BYTES]
    try:
        return cipher.decrypt(nonce, sealed[len(nonce) :], label.encode("utf-8"))
    except InvalidTag:
        return None
