"""Kennwortschutz für Stammbaum-Dateien (nur Standardbibliothek).

Verschlüsselung: PBKDF2-HMAC-SHA256 (100.000 Iterationen) leitet einen
Schlüssel aus dem Kennwort ab; die Nutzdaten werden mit einem
HMAC-SHA256-basierten Schlüsselstrom (Zählermodus) XOR-verschlüsselt.
Integrität/Schlüsselprüfung über HMAC-SHA256-Tag (encrypt-then-MAC).

Dateiformat: b"GEDOMENC1" + salt(16) + nonce(16) + ciphertext + tag(32).
Falsches Kennwort oder Manipulation wird als ValueError erkannt.
"""

from __future__ import annotations

import hashlib
import hmac
import os

MAGIC = b"GEDOMENC1"
SALT_LEN = 16
NONCE_LEN = 16
TAG_LEN = 32
ITERATIONS = 100_000


def _derive_key(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS, dklen=32)


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        counter += 1
    return bytes(out[:length])


def encrypt_bytes(data: bytes, password: str) -> bytes:
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = _derive_key(password, salt)
    ct = bytes(a ^ b for a, b in zip(data, _keystream(key, nonce, len(data))))
    tag = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    return MAGIC + salt + nonce + ct + tag


def decrypt_bytes(blob: bytes, password: str) -> bytes:
    if not blob.startswith(MAGIC):
        raise ValueError("Keine verschlüsselte Gideon's-Stammbaum-Datei (Magic fehlt).")
    body = blob[len(MAGIC):]
    if len(body) < SALT_LEN + NONCE_LEN + TAG_LEN:
        raise ValueError("Datei beschädigt oder Kennwort falsch.")
    salt = body[:SALT_LEN]
    nonce = body[SALT_LEN:SALT_LEN + NONCE_LEN]
    tag = body[-TAG_LEN:]
    ct = body[SALT_LEN + NONCE_LEN:-TAG_LEN]
    key = _derive_key(password, salt)
    expected = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, tag):
        raise ValueError("Kennwort falsch oder Datei manipuliert.")
    return bytes(a ^ b for a, b in zip(ct, _keystream(key, nonce, len(ct))))


def is_encrypted_file(path: str) -> bool:
    with open(path, "rb") as fh:
        return fh.read(len(MAGIC)) == MAGIC
