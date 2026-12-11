"""Encrypted nightly database backup sets (ARCHITECTURE 8.2.2).

A backup set is three objects in the target, named by a UTC stamp:

  <stamp>.sqlite3.age   online-backup snapshot, encrypted to the age recipients
  <stamp>.manifest.age  manifest (schema revision, checksums, key versions)
  <stamp>.complete      written last, only after both objects are verified

Every set is a full, independently restorable snapshot: no incremental chain
and no original PDFs (they are never kept). Retention defaults to 7 days and
can be configured from 1 to 14; anything older, and any incomplete set older
than a day, is deleted. A failed run or failed pruning exits non-zero and is
recorded in the status file the web app reads.

The age identity (private key) is never on the server; restore verification
runs where the identity is available. Only the "dir" target is implemented;
an off-site OCI bucket is not configured yet and is reported as such.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time

FORMAT = 1
MAX_RETENTION_DAYS = 14
DEFAULT_RETENTION_DAYS = 7
SUFFIXES = ('.sqlite3.age', '.manifest.age', '.complete')


class BackupError(Exception):
    pass


def retention_days(value=None):
    days = int(value if value not in (None, '') else DEFAULT_RETENTION_DAYS)
    if not 1 <= days <= MAX_RETENTION_DAYS:
        raise BackupError('retention_out_of_range')
    return days


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def stamp(now=None):
    return time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now or time.time()))


def stamp_time(name):
    return time.mktime(time.strptime(name[:16], '%Y%m%dT%H%M%SZ')) - time.timezone


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def snapshot(db_path, dest):
    """SQLite online backup API: consistent copy without stopping the service."""
    src = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        src.close()
    try:
        check = dst.execute('PRAGMA integrity_check').fetchall()
        if check != [('ok',)]:
            raise BackupError('integrity_check_failed')
        revision = dst.execute('SELECT version_num FROM alembic_version').fetchone()[0]
        versions = set()
        for table, column in (('version_students', 'enc_payload'), ('version_student_notes', 'enc_note'),
                              ('version_run_notes', 'enc_note'),
                              ('parse_results', 'enc_payload'), ('manual_edits', 'enc_before'),
                              ('manual_edits', 'enc_after')):
            if not dst.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                continue  # a table added by a later migration than this database's
            versions.update(r[0] for r in dst.execute(
                f'SELECT DISTINCT key_version FROM {table} WHERE {column} IS NOT NULL') if r[0] is not None)
        sqlite_version = dst.execute('select sqlite_version()').fetchone()[0]
    finally:
        dst.close()
    return dict(alembic_revision=revision, required_key_versions=sorted(versions), sqlite_version=sqlite_version)


def age_encrypt(src, dest, recipients_file):
    subprocess.run(['age', '--encrypt', '-R', str(recipients_file), '-o', str(dest), str(src)],
                   check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def age_decrypt(src, dest, identity_file):
    subprocess.run(['age', '--decrypt', '-i', str(identity_file), '-o', str(dest), str(src)],
                   check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


class DirTarget:
    """Copy with temp file + fsync + rename, then re-read and verify."""
    def __init__(self, root):
        self.root = Path(root)
        if not self.root.is_dir():
            raise BackupError('target_missing')

    def put(self, src, name):
        tmp = self.root / f'.{name}.part'
        with open(src, 'rb') as f, open(tmp, 'wb') as out:
            shutil.copyfileobj(f, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, self.root / name)
        _fsync_dir(self.root)
        return sha256_file(self.root / name)

    def put_bytes(self, data, name):
        tmp = self.root / f'.{name}.part'
        with open(tmp, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, self.root / name)
        _fsync_dir(self.root)

    def get(self, name, dest):
        shutil.copyfile(self.root / name, dest)

    def names(self):
        return sorted(p.name for p in self.root.iterdir() if p.is_file())

    def delete(self, name):
        (self.root / name).unlink(missing_ok=True)


def make_target(kind, location):
    if kind == 'dir':
        return DirTarget(location)
    # OCI Object Storage is the agreed off-site target but no bucket is
    # configured yet; do not pretend a backup went off-site.
    raise BackupError('target_not_configured')


def write_status(path, **values):
    path = Path(path)
    current = {}
    if path.exists():
        try:
            current = json.loads(path.read_text())
        except ValueError:
            current = {}
    current.update(values)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(current, indent=1, sort_keys=True))
    os.replace(tmp, path)


def create_backup(db_path, work_dir, target, recipients_file, days, now=None):
    days = retention_days(days)
    set_id = stamp(now)
    work = Path(tempfile.mkdtemp(prefix='backup-', dir=work_dir))
    try:
        os.chmod(work, 0o700)
        plain = work / 'snapshot.sqlite3'
        info = snapshot(db_path, plain)
        manifest = dict(format=FORMAT, set_id=set_id, created_at=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now or time.time())),
                        db_sha256=sha256_file(plain), db_bytes=plain.stat().st_size,
                        retention_days=days, contains_original_pdfs=False, **info)
        (work / 'manifest.json').write_text(json.dumps(manifest, indent=1, sort_keys=True))
        enc_db, enc_manifest = work / 'db.age', work / 'manifest.age'
        age_encrypt(plain, enc_db, recipients_file)
        age_encrypt(work / 'manifest.json', enc_manifest, recipients_file)
        plain.unlink()
        expected = {f'{set_id}.sqlite3.age': sha256_file(enc_db), f'{set_id}.manifest.age': sha256_file(enc_manifest)}
        for name, src in ((f'{set_id}.sqlite3.age', enc_db), (f'{set_id}.manifest.age', enc_manifest)):
            if target.put(src, name) != expected[name]:
                raise BackupError('upload_verify_failed')
        # Completion marker last: holds only checksums and times, no content.
        target.put_bytes(json.dumps(dict(set_id=set_id, objects=expected, format=FORMAT)).encode(),
                        f'{set_id}.complete')
        return set_id, manifest
    finally:
        shutil.rmtree(work, ignore_errors=True)


def prune(target, days, now=None):
    """Delete sets past retention and stale incomplete sets. Returns deleted names."""
    days = retention_days(days)
    now = now or time.time()
    names = target.names()
    complete = {n[:16] for n in names if n.endswith('.complete')}
    deleted = []
    for name in names:
        if not any(name.endswith(s) for s in SUFFIXES):
            continue
        try:
            age_s = now - stamp_time(name)
        except ValueError:
            continue
        expired = age_s > days * 86400
        orphan = name[:16] not in complete and age_s > 86400
        if expired or orphan:
            target.delete(name)
            deleted.append(name)
    leftover = [n for n in target.names() if n in deleted]
    if leftover:
        raise BackupError('prune_incomplete')
    return deleted


def verify_restore(target, set_id, identity_file, work_dir, cipher=None):
    """Decrypt a set to a private temp dir, verify it, open read-only, clean up."""
    work = Path(tempfile.mkdtemp(prefix='restore-', dir=work_dir))
    try:
        os.chmod(work, 0o700)
        marker = json.loads((target.root / f'{set_id}.complete').read_text())
        for name, digest in marker['objects'].items():
            target.get(name, work / name)
            if sha256_file(work / name) != digest:
                raise BackupError('checksum_mismatch')
        age_decrypt(work / f'{set_id}.manifest.age', work / 'manifest.json', identity_file)
        age_decrypt(work / f'{set_id}.sqlite3.age', work / 'db.sqlite3', identity_file)
        manifest = json.loads((work / 'manifest.json').read_text())
        if sha256_file(work / 'db.sqlite3') != manifest['db_sha256']:
            raise BackupError('db_checksum_mismatch')
        conn = sqlite3.connect(f"file:{work / 'db.sqlite3'}?mode=ro", uri=True)
        try:
            if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise BackupError('integrity_check_failed')
            if conn.execute('SELECT version_num FROM alembic_version').fetchone()[0] != manifest['alembic_revision']:
                raise BackupError('revision_mismatch')
            result = dict(set_id=set_id, alembic_revision=manifest['alembic_revision'],
                          tables=conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0],
                          required_key_versions=manifest['required_key_versions'])
            if cipher is not None:
                missing = sorted(set(manifest['required_key_versions']) - set(cipher.versions))
                if missing:
                    raise BackupError('key_versions_unavailable')
                row = conn.execute('SELECT id, version_id, enc_payload FROM version_students LIMIT 1').fetchone()
                if row:
                    cipher.decrypt(row[2], cipher.context('version_students', 'enc_payload', row[0], row[1]))
                    result['student_decrypt_checked'] = True
        finally:
            conn.close()
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)
