import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import time
import unittest

from sqlalchemy import insert

from backend.app import create_app
from backend.crypto import CryptoError, FieldCipher, generate_key_file
from backend.db import new_id, write_tx
from backend.db.schema import version_steps, version_stops, version_students
from backend.ops import backup
from storage_helpers import StorageCase, make_cipher


class CipherTest(unittest.TestCase):
    def test_round_trip_and_row_binding(self):
        c = make_cipher()
        aad = c.context('version_students', 'enc_payload', 'row-1', 'version-1')
        blob, version = c.encrypt_json({'name': 'Fictional'}, aad)
        self.assertEqual(version, 1)
        self.assertNotIn(b'Fictional', blob)
        self.assertEqual(c.decrypt_json(blob, aad), {'name': 'Fictional'})
        # Copying ciphertext to another row or version must fail, not decrypt.
        for other in (c.context('version_students', 'enc_payload', 'row-2', 'version-1'),
                      c.context('version_students', 'enc_payload', 'row-1', 'version-2')):
            with self.assertRaises(CryptoError):
                c.decrypt(blob, other)
        tampered = blob[:-1] + bytes([blob[-1] ^ 1])
        with self.assertRaises(CryptoError):
            c.decrypt(tampered, aad)

    def test_nonce_is_fresh_and_copy_reencrypts(self):
        c = make_cipher()
        aad = c.context('t', 'c', 'r', 'v')
        a, _ = c.encrypt('same', aad)
        b, _ = c.encrypt('same', aad)
        self.assertNotEqual(a, b)
        new_aad = c.context('t', 'c', 'r2', 'v2')
        copy, _ = c.reencrypt(a, aad, new_aad)
        self.assertEqual(c.decrypt(copy, new_aad), b'same')

    def test_missing_key_never_falls_back(self):
        blob, _ = make_cipher((1, 2)).encrypt('x', b'a', 2)
        with self.assertRaises(CryptoError):
            make_cipher((1,)).decrypt(blob, b'a')
        with self.assertRaises(CryptoError):
            FieldCipher({})

    def test_key_files_systemd_names_and_permissions(self):
        with tempfile.TemporaryDirectory() as d:
            path = generate_key_file(d, 1)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            with self.assertRaises(CryptoError):
                generate_key_file(d, 1)
            # LoadCredential=school-nav-keys:/dir exposes files as <id>_<name>.
            shutil.copy(path, Path(d) / 'school-nav-keys_field-key-v2')
            self.assertEqual(FieldCipher.from_directory(d).versions, [1, 2])


@unittest.skipUnless(shutil.which('age') and shutil.which('age-keygen'), 'age not installed')
class BackupTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()
        self.root = Path(self.tmp.name)
        for name in ('work', 'target'):
            (self.root / name).mkdir()
        self.identity = self.root / 'identity.txt'
        subprocess.run(['age-keygen', '-o', str(self.identity)], check=True, capture_output=True)
        public = subprocess.run(['age-keygen', '-y', str(self.identity)], check=True, capture_output=True, text=True)
        self.recipients = self.root / 'recipients.txt'
        self.recipients.write_text(public.stdout)
        self.target = backup.DirTarget(self.root / 'target')
        self.cipher = make_cipher()
        version = self.make_version(self.make_trip())
        step, stop, sid = new_id(), new_id(), new_id()
        blob, kv = self.cipher.encrypt_json({'name': 'Fictional'},
                                            self.cipher.context('version_students', 'enc_payload', sid, version))
        with write_tx(self.engine) as conn:
            conn.execute(insert(version_steps).values(id=step, version_id=version, step_seq=1, kind='STOP'))
            conn.execute(insert(version_stops).values(id=stop, version_id=version, step_id=step, stop_seq=1, name_raw='S'))
            conn.execute(insert(version_students).values(id=sid, version_id=version, stop_id=stop, seq=1,
                                                         enc_payload=blob, key_version=kv))

    def tearDown(self):
        self.drop_db()

    def test_backup_set_is_encrypted_verified_and_restorable(self):
        set_id, manifest = backup.create_backup(self.path, self.root / 'work', self.target, self.recipients, 7)
        names = self.target.names()
        self.assertEqual(sorted(names), sorted(f'{set_id}{s}' for s in backup.SUFFIXES))
        self.assertFalse(manifest['contains_original_pdfs'])
        self.assertEqual(manifest['required_key_versions'], [1])
        raw = (self.root / 'target' / f'{set_id}.sqlite3.age').read_bytes()
        self.assertNotIn(b'SQLite format 3', raw)
        self.assertEqual(list((self.root / 'work').iterdir()), [])  # no plaintext left behind
        result = backup.verify_restore(self.target, set_id, self.identity, self.root / 'work', self.cipher)
        self.assertEqual(result["tables"], 39)  # 38 tables + alembic_version
        self.assertTrue(result['student_decrypt_checked'])
        with self.assertRaises(backup.BackupError):
            backup.verify_restore(self.target, set_id, self.identity, self.root / 'work', FieldCipher({9: b'\x09' * 32}))

    def test_tampered_object_fails_verification(self):
        set_id, _ = backup.create_backup(self.path, self.root / 'work', self.target, self.recipients, 7)
        path = self.root / 'target' / f'{set_id}.sqlite3.age'
        data = bytearray(path.read_bytes())
        data[-1] ^= 1
        path.write_bytes(bytes(data))
        with self.assertRaises(backup.BackupError):
            backup.verify_restore(self.target, set_id, self.identity, self.root / 'work')

    def test_retention_is_bounded_and_pruned(self):
        for bad in (0, 15, 30):
            with self.assertRaises(backup.BackupError):
                backup.retention_days(bad)
        self.assertEqual(backup.retention_days(None), 7)
        now = time.time()
        old, _ = backup.create_backup(self.path, self.root / 'work', self.target, self.recipients, 7, now - 9 * 86400)
        fresh, _ = backup.create_backup(self.path, self.root / 'work', self.target, self.recipients, 7, now)
        orphan = backup.stamp(now - 2 * 86400)
        self.target.put_bytes(b'partial', f'{orphan}.sqlite3.age')  # never completed
        deleted = backup.prune(self.target, 7, now)
        self.assertEqual({n[:16] for n in deleted}, {old, orphan})
        self.assertTrue(all(n.startswith(fresh) for n in self.target.names()))

    def test_offsite_target_is_not_faked(self):
        with self.assertRaises(backup.BackupError):
            backup.make_target('oci', 'bucket')


class AppStorageTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()

    def tearDown(self):
        self.drop_db()

    def test_app_starts_on_migrated_db_and_reports_backup_state(self):
        state = Path(self.tmp.name)
        (state / 'backup-status.json').write_text(json.dumps({'last_success_at': '2000-01-01T00:00:00Z'}))
        app = create_app({'TESTING': True, 'DATABASE_URL': self.url, 'STATE_DIR': str(state),
                          'FIELD_CIPHER': make_cipher()})
        body = app.test_client().get('/api/health').get_json()
        self.assertEqual(body['storage']['enabled'], True)
        self.assertTrue(body['storage']['backup_stale'])
        self.assertFalse(body['storage']['backup_offsite'])
        self.assertNotIn(str(state), json.dumps(body))

    def test_app_refuses_outdated_schema_or_missing_keys(self):
        from alembic import command
        from backend.manage import alembic_config
        os.environ.pop('CREDENTIALS_DIRECTORY', None)
        os.environ.pop('SCHOOL_NAV_KEY_DIR', None)
        with self.assertRaises(CryptoError):
            create_app({'TESTING': True, 'DATABASE_URL': self.url})
        command.downgrade(alembic_config(self.url), 'base')
        with self.assertRaises(RuntimeError):
            create_app({'TESTING': True, 'DATABASE_URL': self.url, 'FIELD_CIPHER': make_cipher()})


if __name__ == '__main__':
    unittest.main()
