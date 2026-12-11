"""PR 4: whole-Run approval gate, freezing, future dates, activation and revision drafts."""
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from backend.approval import activate, approve
from backend.db import write_tx
from backend.db.schema import (conflicts, nav_ready_segments, trip_versions, version_points, version_stops,
                               version_students)
from test_point_review import ReviewFixture, along


class ApprovalTest(ReviewFixture, unittest.TestCase):
    def ready(self):
        """Confirm both points on the road and run the checks; 'not verified yet' is listed, not accepted."""
        self.place(self.points[0], 0, 'a')
        self.place(self.points[1], 100, 'b')
        self.drain()
        for c in self.open_conflicts():
            if not c.blocking:
                assert c.kind == 'CHECK_NOT_IMPLEMENTED', c.kind
                continue
            assert c.kind in ('CHECK_NOT_IMPLEMENTED', 'SOURCE_MISMATCH'), c.kind
            ok = self.client.post(f'/api/versions/{self.version}/conflicts/{c.id}/accept',
                                  json=dict(basis=dict(text='Reviewed: turn restrictions checked on site')),
                                  headers={'If-Match': f'"{self.revision()}"', 'Idempotency-Key': 'acc-' + c.id})
            assert ok.status_code == 200, ok.get_json()

    def approve(self, version=None, key='ap', revision=None, **body):
        version = version or self.version
        rev = revision if revision is not None else self.client.get(
            f'/api/versions/{version}/approval').get_json()['draft_revision']
        return self.client.post(f'/api/versions/{version}/approve', json=body,
                                headers={'If-Match': f'"{rev}"', 'Idempotency-Key': key})

    def state(self, version=None):
        with self.engine.connect() as conn:
            return conn.execute(select(trip_versions).where(trip_versions.c.id == (version or self.version))).one()

    def test_gate_blocks_until_points_checks_and_issues_are_done(self):
        response = self.approve()
        self.assertEqual(response.status_code, 409)
        items = {i['code']: i for i in response.get_json()['items']}
        self.assertFalse(items['points_resolved']['ok'])
        self.assertFalse(items['segments_checked']['ok'])
        self.place(self.points[0], 0, 'a')
        self.place(self.points[1], 100, 'b')
        self.assertEqual(self.approve(key='k2').status_code, 409)  # checks still queued
        self.drain()
        blocked = {i['code']: i for i in self.client.get(f'/api/versions/{self.version}/approval').get_json()['items']}
        self.assertEqual((blocked['points_resolved']['ok'], blocked['segments_checked']['ok']), (True, True))
        # Checks the system does not do yet are listed, not turned into text the user must write.
        self.assertNotIn('CHECK_NOT_IMPLEMENTED', blocked['no_blocking_issues']['kinds'])
        self.assertEqual(blocked['not_yet_verified']['checks'], ['turn_restriction_relations', 'vehicle_dimensions'])
        self.assertEqual(self.state().content_state, 'DRAFT')  # a refused approval leaves the draft intact

    def test_approval_freezes_compiles_and_retry_is_idempotent(self):
        self.ready()
        rev = self.revision()
        first = self.approve(revision=rev)
        self.assertEqual(first.status_code, 200, first.get_json())
        receipt = first.get_json()
        self.assertEqual(receipt['lifecycle_state'], 'ACTIVE')
        self.assertEqual(self.approve(revision=rev).get_json(), receipt)  # lost response
        row = self.state()
        self.assertEqual((row.content_state, row.lifecycle_state), ('FROZEN', 'ACTIVE'))
        self.assertEqual(len(row.final_content_hash), 64)
        with self.engine.connect() as conn:
            nav = conn.execute(select(nav_ready_segments)).all()
        self.assertEqual(len(nav), 1)
        self.assertEqual([nav[0].from_lon, nav[0].to_lon], [along(0)[0], along(100)[0]])
        # Frozen content cannot be changed through any write path.
        self.assertEqual(self.decide(self.points[0], dict(action='REOPEN', basis=dict(text='x')), 'z').status_code,
                         409)
        with self.assertRaises(Exception):
            with write_tx(self.engine) as conn:
                conn.execute(version_points.update().where(version_points.c.id == self.points[0])
                             .values(selected_lon=1.0))

    def test_stale_revision_and_changed_baseline_are_refused(self):
        self.ready()
        self.assertEqual(self.approve(revision=self.revision() - 1).status_code, 412)
        response = self.approve(expected_active_version_id='someone-elses-version')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()['error'], 'baseline_changed')

    def test_future_version_is_pending_and_cannot_start_early(self):
        self.ready()
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat()
        receipt = self.approve(effective_from=tomorrow).get_json()
        self.assertEqual(receipt['lifecycle_state'], 'PENDING_EFFECTIVE')
        early = self.client.post(f'/api/versions/{self.version}/activate', json={},
                                 headers={'Idempotency-Key': 'act'})
        self.assertEqual(early.status_code, 409)
        self.assertEqual(early.get_json()['error'], 'not_yet_effective')
        self.assertEqual(self.state().lifecycle_state, 'PENDING_EFFECTIVE')
        # The database refuses it too, whatever the caller.
        with self.assertRaises(Exception):
            with write_tx(self.engine) as conn:
                conn.execute(trip_versions.update().where(trip_versions.c.id == self.version)
                             .values(lifecycle_state='ACTIVE'))

    def test_pending_version_activates_only_explicitly_on_or_after_its_date(self):
        self.ready()
        from backend.approval import authority_today
        with self.engine.connect() as conn:  # the authority's own date, not the UTC date
            today = authority_today(conn, self.state().trip_id)[0].isoformat()
        yesterday = datetime.now(timezone.utc) - timedelta(days=2)
        receipt = approve(self.engine, 'tester', self.version, self.revision(), 'ap',
                          dict(effective_from=today), now=yesterday)
        self.assertEqual(receipt['lifecycle_state'], 'PENDING_EFFECTIVE')  # not switched automatically
        done = activate(self.engine, 'tester', self.version, 'act', {})
        self.assertEqual(done['lifecycle_state'], 'ACTIVE')

    def test_edit_creates_revision_draft_and_original_stays_active(self):
        self.ready()
        self.approve()
        response = self.client.post(f'/api/versions/{self.version}/revisions', headers={'Idempotency-Key': 'r1'})
        self.assertEqual(response.status_code, 200, response.get_json())
        draft = response.get_json()
        self.assertEqual(draft['outcome'], 'CREATED')
        again = self.client.post(f'/api/versions/{self.version}/revisions', headers={'Idempotency-Key': 'r2'})
        self.assertEqual((again.get_json()['outcome'], again.get_json()['version_id']),
                         ('RESTORED', draft['version_id']))  # no duplicate draft
        self.assertEqual(self.state().lifecycle_state, 'ACTIVE')
        view = self.view(draft['version_id'])
        stops = view['run']['stops']
        self.assertTrue(all(s['location_state'] == 'HAS_CANDIDATES' for s in stops))  # never copied as confirmed
        self.assertTrue(any(c['source_type'] == 'INHERITED' for c in stops[0]['candidates']))
        # Students were re-encrypted for the new version and still decrypt there.
        from backend.store import stop_students  # server side only: names never reach the browser (PRD 11)
        students = stop_students(self.engine, self.app.config['FIELD_CIPHER'], 'tester', draft['version_id'], stops[0]['stop_id'])
        self.assertEqual(students[0]['name'], 'Example, Fictional')
        with self.engine.connect() as conn:
            blobs = conn.execute(select(version_students.c.enc_payload, version_students.c.version_id)).all()
        self.assertEqual(len({b.enc_payload for b in blobs}), len(blobs))
        # Approving the revision supersedes the original; the base must still be the active version.
        self.version, self.points = draft['version_id'], [s['point_id'] for s in stops]
        for point, metres in zip(self.points, (0, 100)):
            inherited = next(c for c in self.view()['run']['stops'][self.points.index(point)]['candidates']
                             if c['source_type'] == 'INHERITED')
            self.decide(point, dict(action='CONFIRM', candidate_id=inherited['id'],
                                    basis=dict(text='Unchanged since the approved version')), f'c{metres}')
        self.drain()
        for c in self.open_conflicts():
            self.client.post(f'/api/versions/{self.version}/conflicts/{c.id}/accept',
                             json=dict(basis=dict(text='Reviewed again')),
                             headers={'If-Match': f'"{self.revision()}"', 'Idempotency-Key': 'x' + c.id})
        stale = self.approve(key='v2', expected_active_version_id=None)
        self.assertEqual(stale.get_json()['error'], 'baseline_changed')
        old = draft['base_version_id']
        ok = self.approve(key='v2b', expected_active_version_id=old)
        self.assertEqual(ok.status_code, 200, ok.get_json())
        self.assertEqual(ok.get_json()['superseded_version_id'], old)
        self.assertEqual(self.state(old).lifecycle_state, 'SUPERSEDED')
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(select(func.count()).select_from(trip_versions).where(
                trip_versions.c.lifecycle_state == 'ACTIVE')).scalar(), 1)

    def test_library_shows_active_with_pending_revision_separately(self):
        self.ready()
        self.approve()
        self.client.post(f'/api/versions/{self.version}/revisions', headers={'Idempotency-Key': 'r1'})
        [card] = self.client.get('/api/library').get_json()['runs']
        self.assertEqual(card['active']['version_id'], self.version)
        self.assertEqual(len(card['drafts']), 1)


if __name__ == '__main__':
    unittest.main()
