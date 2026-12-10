import unittest
from unittest import mock

from alembic import command
from sqlalchemy import insert, select, update, delete
from sqlalchemy.exc import IntegrityError, DatabaseError

from backend import db as dbmod
from backend.db import key_rotation, new_id, utcnow, write_tx
from backend.db.maintenance import rotate_keys
from backend.db.schema import (areas, audit_log, conflicts, idempotency_records, metadata, point_decisions,
                               trip_grants, trip_versions, trips, upload_runs, version_points, version_steps,
                               version_stops, version_students)
from backend.manage import alembic_config, schema_state
from storage_helpers import StorageCase, make_cipher


class SchemaTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()

    def tearDown(self):
        self.drop_db()

    def raises(self, message, fn):
        with self.assertRaises((IntegrityError, DatabaseError)) as ctx:
            fn()
        self.assertIn(message, str(ctx.exception))

    def exec(self, stmt):
        with write_tx(self.engine) as conn:
            return conn.execute(stmt)

    def test_migration_builds_35_tables_and_round_trips(self):
        with self.engine.connect() as conn:
            names = {r[0] for r in conn.exec_driver_sql("select name from sqlite_master where type='table'")}
        self.assertEqual(names - {'alembic_version'}, set(metadata.tables))
        self.assertEqual(len(metadata.tables), 35)
        self.assertTrue(schema_state(self.engine, self.url)['at_head'])
        command.downgrade(alembic_config(self.url), 'base')
        command.upgrade(alembic_config(self.url), 'head')
        self.assertTrue(schema_state(self.engine, self.url)['at_head'])

    def columns(self, table):
        with self.engine.connect() as conn:
            return {r[1] for r in conn.exec_driver_sql(f'pragma table_info({table})')}

    def test_0005_adds_archive_columns_to_a_deployed_0004(self):
        # Production is on 0004 as deployed: 0004 itself must not add the archive columns.
        command.downgrade(alembic_config(self.url), '0004')
        self.assertNotIn('archived_at', self.columns('trip_versions'))
        command.upgrade(alembic_config(self.url), 'head')
        self.assertTrue({'archived_at', 'replaced_by_version_id'} <= self.columns('trip_versions'))

    def test_0005_creates_run_notes_when_an_earlier_0004_lacked_them(self):
        command.downgrade(alembic_config(self.url), '0004')
        with self.engine.begin() as conn:
            conn.exec_driver_sql('drop table version_run_notes')
        command.upgrade(alembic_config(self.url), 'head')
        self.assertEqual(self.columns('version_run_notes'), {'id', 'version_id', 'enc_note', 'key_version'})

    def test_runtime_is_rollback_journal_with_foreign_keys(self):
        report = dbmod.check_runtime(self.engine)
        self.assertEqual(report['journal_mode'], 'delete')
        self.assertTrue(report['foreign_keys'])

    def test_wal_is_refused_without_the_reset_fix(self):
        self.assertFalse(dbmod.wal_fix_present('3.45.1'))
        self.assertFalse(dbmod.wal_fix_present('3.51.2'))
        for fixed in ('3.51.3', '3.50.7', '3.44.6', '3.53.0'):
            self.assertTrue(dbmod.wal_fix_present(fixed))
        report = dict(sqlite_version='3.45.1', journal_mode='wal', foreign_keys=True, wal_fix_present=False)
        with mock.patch.object(dbmod, 'runtime_report', return_value=report):
            with self.assertRaises(dbmod.RuntimeCheckError):
                dbmod.check_runtime(self.engine)

    def test_trip_identity_is_non_null_normalised_and_unique(self):
        base = dict(authority_operator_id=self.ao, school_year_id=self.sy, area_id=self.area, main_route='ISA',
                    full_run='ISA.001', shift='AM', created_by=self.user, created_at=utcnow())
        self.raises('NOT NULL', lambda: self.exec(insert(trips).values(id=new_id(), **dict(base, area_id=None))))
        self.raises('identity_normalised', lambda: self.exec(insert(trips).values(id=new_id(), **dict(base, full_run='isa.001 '))))
        self.raises('nonblank', lambda: self.exec(insert(trips).values(id=new_id(), **dict(base, main_route=' '))))
        self.exec(insert(trips).values(id=new_id(), **base))
        self.raises('UNIQUE', lambda: self.exec(insert(trips).values(id=new_id(), **base)))

    def test_each_authority_has_one_unassigned_area(self):
        with self.engine.connect() as conn:
            authority = conn.execute(select(areas.c.authority_id)).scalar()
        self.raises('UNIQUE', lambda: self.exec(insert(areas).values(
            id=new_id(), authority_id=authority, code='OTHER', name='x', is_unassigned=True)))

    def test_foreign_keys_are_enforced(self):
        self.raises('FOREIGN KEY', lambda: self.make_version(new_id()))

    def test_versions_are_born_as_drafts(self):
        trip = self.make_trip()
        self.raises('version_must_start_as_draft', lambda: self.make_version(
            trip, content_state='FROZEN', lifecycle_state='ACTIVE', final_content_hash='f' * 64,
            approved_by=self.user, approved_at=utcnow(), vehicle_profile_snapshot_json='{}'))

    def test_only_one_current_version_per_trip(self):
        trip = self.make_trip()
        first, second = self.make_version(trip, 1), self.make_version(trip, 2)
        self.freeze(first)
        self.raises('UNIQUE', lambda: self.freeze(second))
        self.exec(update(trip_versions).where(trip_versions.c.id == first).values(lifecycle_state='SUPERSEDED'))
        self.freeze(second)

    def add_step(self, version, seq, kind='STOP'):
        step = new_id()
        self.exec(insert(version_steps).values(id=step, version_id=version, step_seq=seq, kind=kind))
        return step

    def test_frozen_content_is_immutable_but_lifecycle_moves(self):
        trip = self.make_trip()
        version = self.make_version(trip)
        step = self.add_step(version, 1)
        self.freeze(version)
        self.raises('version_frozen', lambda: self.exec(update(trip_versions).where(trip_versions.c.id == version)
                                                        .values(header_json='{"x":1}')))
        self.raises('version_frozen', lambda: self.add_step(version, 2))
        self.raises('version_frozen', lambda: self.exec(update(version_steps).where(version_steps.c.id == step)
                                                        .values(raw_text='changed')))
        self.raises('version_frozen', lambda: self.exec(delete(version_steps).where(version_steps.c.id == step)))
        self.raises('version_frozen', lambda: self.exec(delete(trip_versions).where(trip_versions.c.id == version)))
        self.exec(update(trip_versions).where(trip_versions.c.id == version).values(lifecycle_state='SUPERSEDED'))

    def test_invalid_lifecycle_transition_is_rejected(self):
        version = self.make_version(self.make_trip())
        self.freeze(version)
        self.raises('invalid_lifecycle_transition', lambda: self.exec(
            update(trip_versions).where(trip_versions.c.id == version).values(lifecycle_state='PENDING_EFFECTIVE')))

    def test_future_version_cannot_become_current(self):
        version = self.make_version(self.make_trip())
        self.raises('not_yet_effective', lambda: self.freeze(version, 'ACTIVE', '2999-01-01'))
        self.freeze(version, 'PENDING_EFFECTIVE', '2999-01-01')
        self.raises('not_yet_effective', lambda: self.exec(
            update(trip_versions).where(trip_versions.c.id == version).values(lifecycle_state='ACTIVE')))

    def test_steps_are_contiguous_and_never_renumbered(self):
        version = self.make_version(self.make_trip())
        step = self.add_step(version, 1)
        self.raises('step_seq_gap', lambda: self.add_step(version, 3))
        self.add_step(version, 2)
        self.raises('step_seq_immutable', lambda: self.exec(
            update(version_steps).where(version_steps.c.id == step).values(step_seq=9)))

    def test_references_must_stay_inside_one_version(self):
        trip = self.make_trip()
        a, b = self.make_version(trip, 1), self.make_version(trip, 2)
        foreign_step = self.add_step(b, 1)
        self.raises('cross_version_reference', lambda: self.exec(insert(version_stops).values(
            id=new_id(), version_id=a, step_id=foreign_step, stop_seq=1, name_raw='Stop')))

    def test_confirmed_point_needs_position_and_decision(self):
        version = self.make_version(self.make_trip())
        step = self.add_step(version, 1)
        stop = new_id()
        self.exec(insert(version_stops).values(id=stop, version_id=version, step_id=step, stop_seq=1, name_raw='S'))
        self.raises('confirmed_has_position', lambda: self.exec(insert(version_points).values(
            id=new_id(), version_id=version, point_role='STOP', stop_id=stop, step_seq=1,
            location_state='CONFIRMED', updated_at=utcnow())))
        self.raises('selected_coords', lambda: self.exec(insert(version_points).values(
            id=new_id(), version_id=version, point_role='STOP', stop_id=stop, step_seq=1, selected_lon=-75.7,
            updated_at=utcnow())))

    def test_decisions_and_audit_are_append_only(self):
        version = self.make_version(self.make_trip())
        step = self.add_step(version, 1)
        stop, point, decision = new_id(), new_id(), new_id()
        self.exec(insert(version_stops).values(id=stop, version_id=version, step_id=step, stop_seq=1, name_raw='S'))
        self.exec(insert(version_points).values(id=point, version_id=version, point_role='STOP', stop_id=stop,
                                                step_seq=1, updated_at=utcnow()))
        self.exec(insert(point_decisions).values(
            id=decision, version_id=version, point_id=point, action='CONFIRM', lon=-75.7, lat=45.4,
            role_snapshot='STOP', basis_json='{}', actor_id=self.user, decided_at=utcnow(),
            revision_before=1, revision_after=2, operation_id='op-1'))
        self.raises('append_only', lambda: self.exec(update(point_decisions).values(lon=-75.8)))
        self.raises('UNIQUE', lambda: self.exec(insert(point_decisions).values(
            id=new_id(), version_id=version, point_id=point, action='CONFIRM', lon=-75.7, lat=45.4,
            role_snapshot='STOP', basis_json='{}', actor_id=self.user, decided_at=utcnow(),
            revision_before=2, revision_after=3, operation_id='op-1')))
        self.exec(insert(audit_log).values(id=new_id(), at=utcnow(), action='TEST'))
        self.raises('append_only', lambda: self.exec(update(audit_log).values(action='X')))
        self.raises('append_only', lambda: self.exec(delete(audit_log)))

    def test_idempotency_key_is_unique_per_actor_scope_resource(self):
        row = dict(actor_id=self.user, scope='save_run', resource_id='run-1', idem_key='k1', request_hash='a',
                   status_code=200, response_json='{}', created_at=utcnow())
        self.exec(insert(idempotency_records).values(id=new_id(), **row))
        self.raises('UNIQUE', lambda: self.exec(insert(idempotency_records).values(id=new_id(), **row)))
        self.raises('append_only', lambda: self.exec(update(idempotency_records).values(status_code=500)))

    def test_conflict_cannot_close_without_basis(self):
        version = self.make_version(self.make_trip())
        cid = new_id()
        self.exec(insert(conflicts).values(id=cid, version_id=version, object_type='VERSION', kind='UNLOCATED',
                                           blocking=True, created_at=utcnow()))
        self.raises('resolution_has_basis', lambda: self.exec(update(conflicts).where(conflicts.c.id == cid)
                                                              .values(state='RESOLVED', resolved_by=self.user)))

    def test_upload_grant_needs_its_source_run(self):
        trip = self.make_trip()
        self.raises('upload_source', lambda: self.exec(insert(trip_grants).values(
            id=new_id(), user_id=self.user, trip_id=trip, school_year_id=self.sy, source_type='UPLOAD',
            basis_json='{}', valid_from=utcnow(), created_at=utcnow())))

    def student(self, cipher, version, stop, key_version=1):
        sid = new_id()
        blob, kv = cipher.encrypt_json({'name': 'Fictional Pupil'},
                                       cipher.context('version_students', 'enc_payload', sid, version), key_version)
        self.exec(insert(version_students).values(id=sid, version_id=version, stop_id=stop, seq=1,
                                                  enc_payload=blob, key_version=kv))
        return sid

    def test_frozen_ciphertext_changes_only_through_key_rotation(self):
        cipher = make_cipher((1, 2))
        version = self.make_version(self.make_trip())
        step = self.add_step(version, 1)
        stop = new_id()
        self.exec(insert(version_stops).values(id=stop, version_id=version, step_id=step, stop_seq=1, name_raw='S'))
        sid = self.student(cipher, version, stop)
        self.freeze(version)
        aad = cipher.context('version_students', 'enc_payload', sid, version)
        with self.engine.connect() as conn:
            old = conn.execute(select(version_students.c.enc_payload)).scalar()
        new_blob, _ = cipher.reencrypt(old, aad, aad, 2)
        # A bigger key_version alone does not unlock frozen content.
        self.raises('version_frozen', lambda: self.exec(update(version_students).values(enc_payload=new_blob, key_version=2)))
        self.raises('version_frozen', lambda: self.exec(update(version_students).values(grade='5')))
        with key_rotation():
            self.raises('version_frozen', lambda: self.exec(update(version_students).values(enc_payload=new_blob, key_version=1)))
        self.assertEqual(rotate_keys(self.engine, make_cipher((1, 2)), 2, self.user), 1)
        with self.engine.connect() as conn:
            row = conn.execute(select(version_students)).first()
            self.assertEqual(row.key_version, 2)
            self.assertEqual(cipher.decrypt_json(row.enc_payload, aad), {'name': 'Fictional Pupil'})
            self.assertEqual(conn.execute(select(audit_log.c.action)).scalar(), 'KEY_ROTATION')


if __name__ == '__main__':
    unittest.main()
