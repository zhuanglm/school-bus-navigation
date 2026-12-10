"""Dedicated key-rotation path (the only writer of frozen ciphertext)."""
import json

from sqlalchemy import select

from . import key_rotation, new_id, utcnow, write_tx
from .schema import (audit_log, manual_edits, parse_results, version_run_notes, version_student_notes,
                     version_students)

# (table, ciphertext column, scope column used in the encryption context)
CIPHER_COLUMNS = ((version_students, 'enc_payload', 'version_id'),
                  (version_student_notes, 'enc_note', 'version_id'),
                  (version_run_notes, 'enc_note', 'version_id'),
                  (parse_results, 'enc_payload', 'source_file_id'),
                  (manual_edits, 'enc_before', 'version_id'),
                  (manual_edits, 'enc_after', 'version_id'))


def required_key_versions(conn):
    versions = set()
    for table, column, _scope in CIPHER_COLUMNS:
        rows = conn.execute(select(table.c.key_version).where(table.c[column].is_not(None)).distinct())
        versions.update(r[0] for r in rows if r[0] is not None)
    return sorted(versions)


def rotate_keys(engine, cipher, target_version, actor_id=None, batch=200):
    """Re-encrypt every blob below target_version; plaintext verified unchanged."""
    total = 0
    for table, column, scope in CIPHER_COLUMNS:
        while True:
            with key_rotation(), write_tx(engine) as conn:
                rows = conn.execute(select(table.c.id, table.c[column], table.c.key_version, table.c[scope])
                                    .where(table.c[column].is_not(None), table.c.key_version < target_version)
                                    .limit(batch)).all()
                if not rows:
                    break
                for row in rows:
                    aad = cipher.context(table.name, column, row.id, row[3])
                    blob, version = cipher.reencrypt(row[1], aad, aad, target_version)
                    other = {}
                    if table is manual_edits:  # one key_version covers both blobs of a row
                        twin = 'enc_after' if column == 'enc_before' else 'enc_before'
                        current = conn.execute(select(table.c[twin]).where(table.c.id == row.id)).scalar()
                        if current is not None and cipher.blob_version(current) < target_version:
                            tw_aad = cipher.context(table.name, twin, row.id, row[3])
                            other[twin], _ = cipher.reencrypt(current, tw_aad, tw_aad, target_version)
                    conn.execute(table.update().where(table.c.id == row.id)
                                 .values({column: blob, 'key_version': version, **other}))
                total += len(rows)
    with write_tx(engine) as conn:
        conn.execute(audit_log.insert().values(
            id=new_id(), at=utcnow(), actor_id=actor_id, action='KEY_ROTATION',
            detail_json=json.dumps(dict(target_version=target_version, rows=total))))
    return total
