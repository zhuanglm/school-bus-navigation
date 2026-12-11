"""Authenticated field encryption for student data (ARCHITECTURE 8.2.1).

AES-256-GCM from the `cryptography` package; no home-made primitives. Each
blob is  b'SN1' | key_version (u32) | 96-bit random nonce | ciphertext+tag.
The associated data binds a blob to its table, column, row id and version id,
so a ciphertext copied to another row or version fails to decrypt. Copying a
frozen version to a new draft therefore decrypts and re-encrypts with the new
row's context (never copies ciphertext as-is).

Keys come from files named `field-key-v<N>` (32 random bytes, base64) in the
systemd credentials directory ($CREDENTIALS_DIRECTORY) or SCHOOL_NAV_KEY_DIR
for development. Missing keys or failed authentication raise; there is no
plaintext fallback.
"""
import base64
import json
import os
from pathlib import Path
import re
import struct

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b'SN1'
KEY_FILE = re.compile(r'(?:^|_)field-key-v(\d+)$')


class CryptoError(Exception):
    pass


def generate_key_file(directory, version):
    path = Path(directory) / f'field-key-v{int(version)}'
    if path.exists():
        raise CryptoError('key_exists')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(base64.b64encode(AESGCM.generate_key(bit_length=256)).decode() + '\n')
    return path


def key_directory():
    value = os.environ.get('CREDENTIALS_DIRECTORY') or os.environ.get('SCHOOL_NAV_KEY_DIR')
    if not value:
        raise CryptoError('key_directory_not_configured')
    return Path(value)


class FieldCipher:
    def __init__(self, keys, current=None):
        if not keys:
            raise CryptoError('no_keys')
        self._keys = {int(v): AESGCM(k) for v, k in keys.items()}
        self.current = int(current or max(self._keys))
        if self.current not in self._keys:
            raise CryptoError('current_key_missing')

    @classmethod
    def from_directory(cls, directory=None, current=None):
        directory = Path(directory) if directory else key_directory()
        keys = {}
        for path in directory.iterdir():
            match = KEY_FILE.search(path.name)
            if not match:
                continue
            raw = base64.b64decode(path.read_text().strip(), validate=True)
            if len(raw) != 32:
                raise CryptoError('bad_key_length')
            keys[int(match.group(1))] = raw
        return cls(keys, current)

    @property
    def versions(self):
        return sorted(self._keys)

    @staticmethod
    def context(table, column, row_id, scope_id):
        """Binding: table, column, row id and owning version (or other scope) id."""
        if not (table and column and row_id and scope_id):
            raise CryptoError('incomplete_context')
        return json.dumps([table, column, row_id, scope_id], separators=(',', ':')).encode()

    def encrypt(self, plaintext, aad, key_version=None):
        if isinstance(plaintext, str):
            plaintext = plaintext.encode()
        version = int(key_version or self.current)
        nonce = os.urandom(12)
        blob = self._key(version).encrypt(nonce, plaintext, aad)
        return MAGIC + struct.pack('>I', version) + nonce + blob, version

    def decrypt(self, blob, aad):
        version = self.blob_version(blob)
        try:
            return self._key(version).decrypt(blob[7:19], blob[19:], aad)
        except Exception as exc:  # InvalidTag: wrong row, tampering or key
            raise CryptoError('authentication_failed') from exc

    def encrypt_json(self, value, aad, key_version=None):
        return self.encrypt(json.dumps(value, ensure_ascii=False, separators=(',', ':')), aad, key_version)

    def decrypt_json(self, blob, aad):
        return json.loads(self.decrypt(blob, aad))

    def reencrypt(self, blob, old_aad, new_aad, key_version=None):
        """Decrypt with the old binding, encrypt with a new one (copy or rotation)."""
        plaintext = self.decrypt(blob, old_aad)
        new_blob, version = self.encrypt(plaintext, new_aad, key_version)
        if self.decrypt(new_blob, new_aad) != plaintext:
            raise CryptoError('reencrypt_verify_failed')
        return new_blob, version

    @staticmethod
    def blob_version(blob):
        if not isinstance(blob, (bytes, bytearray)) or len(blob) < 19 + 16 or blob[:3] != MAGIC:
            raise CryptoError('malformed_blob')
        return struct.unpack('>I', blob[3:7])[0]

    def _key(self, version):
        try:
            return self._keys[int(version)]
        except KeyError:
            raise CryptoError('key_version_unavailable') from None
