"""PR 3: server-side point decisions, rechecks and conflicts, on synthetic data and a synthetic road."""
import io
import json
import math
import os
import tempfile
import time
import unittest
from pathlib import Path

from sqlalchemy import func, select

from backend.app import create_app
from backend.db import write_tx
from backend.db.schema import conflicts, point_decisions, processing_jobs, version_points, version_segments
from backend.demo_pdf import demo_pdf
from backend.map_builder import RoadMap
from backend.recheck import run_once
from storage_helpers import StorageCase, make_cipher

FIELDS = {'authority': 'OSTA', 'operator': 'VOYAGO', 'vehicle_body_group': 'BIG_YELLOW', 'wheelchair_accessible': 'false'}
ORIGIN = (-75.7, 45.4)
NE_100M = (0.000636 / math.cos(math.radians(45.4)), 0.000636)


def along(metres):
    """A point on the synthetic EXAMPLE ROAD, `metres` north-east of its start."""
    k = metres / 100
    return [ORIGIN[0] + NE_100M[0] * k, ORIGIN[1] + NE_100M[1] * k]


class ReviewFixture(StorageCase):
    """A saved synthetic Run on a synthetic road, with helpers to decide points."""

    def setUp(self):
        self.make_db()
        self.maps = tempfile.TemporaryDirectory()
        nodes = [dict(type='node', id=i + 1, lon=p[0], lat=p[1]) for i, p in enumerate(along(m) for m in (0, 100, 200, 300))]
        ways = [dict(type='way', id=10, nodes=[1, 2, 3, 4], tags=dict(name='Example Road', highway='residential'))]
        Path(self.maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + ways)))
        self.app = self.new_app()
        self.client = self.app.test_client()
        self.version, self.points = self.saved_version()
        # Checks hash the road snapshot named by MAP_DATA_DIR; set after parsing so the upload stays unlocated.
        os.environ['MAP_DATA_DIR'] = self.maps.name
        self.addCleanup(os.environ.pop, 'MAP_DATA_DIR', None)

    def new_app(self, login='tester'):
        return create_app({'TESTING': True, 'DATABASE_URL': self.url, 'STATE_DIR': self.tmp.name,
                           'FIELD_CIPHER': make_cipher(), 'UPLOAD_USER': login})

    def tearDown(self):
        self.app.extensions['parse_executor'].shutdown(wait=True)
        self.maps.cleanup()
        self.drop_db()

    def roads(self):
        return RoadMap(self.maps.name)

    def saved_version(self):
        response = self.client.post('/api/uploads', data=dict(FIELDS, file=(io.BytesIO(self.pdf()), 'x.pdf')))
        job = response.get_json()
        for _ in range(200):
            data = self.client.get('/api/jobs/' + job['job_id'], headers={'X-Job-Token': job['job_token']}).get_json()
            if data.get('result'):
                break
            time.sleep(.05)
        receipt = self.client.post(f"/api/jobs/{job['job_id']}/runs/0/save", json={'body_group': 'BIG_YELLOW'},
                                   headers={'X-Job-Token': job['job_token'], 'Idempotency-Key': 'save'}).get_json()
        view = self.view(receipt['version_id'])
        return receipt['version_id'], [s['point_id'] for s in view['run']['stops']]

    def pdf(self):
        return demo_pdf()

    def view(self, version=None):
        return self.client.get(f'/api/versions/{version or self.version}').get_json()

    def revision(self):
        return self.view()['version']['draft_revision']

    def decide(self, point, body, key, revision=None, client=None):
        return (client or self.client).patch(
            f'/api/versions/{self.version}/points/{point}', json=body,
            headers={'If-Match': f'"{self.revision() if revision is None else revision}"', 'Idempotency-Key': key})

    def place(self, point, metres, key, action='CONFIRM'):
        return self.decide(point, dict(action=action, manual_position=dict(longitude=along(metres)[0],
                                                                           latitude=along(metres)[1]),
                                       basis=dict(text='Checked against the route book step and the curb side')), key)

    def drain(self, factory=None):
        while run_once(self.engine, factory or self.roads):
            pass

    def segment(self):
        with self.engine.connect() as conn:
            return conn.execute(select(version_segments).where(version_segments.c.version_id == self.version)).one()

    def open_conflicts(self, kind=None):
        with self.engine.connect() as conn:
            q = select(conflicts).where(conflicts.c.version_id == self.version, conflicts.c.state == 'OPEN')
            return [c for c in conn.execute(q) if kind is None or c.kind == kind]


class PointReviewTest(ReviewFixture, unittest.TestCase):
    def test_confirm_writes_decision_revision_and_durable_recheck_job(self):
        before = self.revision()
        response = self.place(self.points[0], 0, 'p0')
        self.assertEqual(response.status_code, 200, response.get_json())
        receipt = response.get_json()
        self.assertEqual(receipt['draft_revision'], before + 1)
        self.assertEqual(receipt['location_state'], 'CONFIRMED')
        self.assertTrue(receipt['recheck_job_id'])
        self.assertEqual(self.segment().check_state, 'STALE')
        # Lost response: same key, same request returns the same decision, not a second one.
        retry = lambda metres: self.decide(self.points[0], dict(
            action='CONFIRM', manual_position=dict(longitude=along(metres)[0], latitude=along(metres)[1]),
            basis=dict(text='Checked against the route book step and the curb side')), 'p0', revision=before)
        self.assertEqual(retry(0).get_json(), receipt)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(select(func.count()).select_from(point_decisions)).scalar(), 1)
        self.assertEqual(retry(10).status_code, 422)  # same key, new content
        self.assertEqual([c.kind for c in self.open_conflicts() if c.object_id == self.points[0]], [])
        # The decision survives a new process and is shown when the Run is reopened.
        reopened = self.new_app().test_client().get(f'/api/versions/{self.version}').get_json()
        stop = reopened['run']['stops'][0]
        self.assertEqual((stop['location_state'], stop['decision']['id']), ('CONFIRMED', receipt['decision_id']))
        self.assertEqual(stop['map']['coordinates'], along(0))

    def test_stale_revision_is_refused_with_latest_revision(self):
        old = self.revision()
        self.place(self.points[0], 0, 'a')
        response = self.decide(
            self.points[1], dict(action='SAVE_SELECTION', manual_position=dict(longitude=1, latitude=1),
                                 basis=dict(text='x')), 'b', revision=old)
        self.assertEqual(response.status_code, 412)
        self.assertEqual(response.get_json()['draft_revision'], old + 1)

    def test_validation_errors_write_nothing(self):
        point = self.points[0]
        cases = [dict(action='CONFIRM'),  # no position
                 dict(action='CONFIRM', manual_position=dict(longitude=200, latitude=1), basis=dict(text='x')),
                 dict(action='CONFIRM', manual_position=dict(longitude=1, latitude=1), basis=dict(text='x'),
                      role='PARKING_LOT')]
        for i, body in enumerate(cases):
            self.assertEqual(self.decide(point, body, f'bad-{i}').status_code, 422, body)
        other = self.view()['run']['stops'][1]['candidates']
        if other:
            self.assertEqual(self.decide(point, dict(action='CONFIRM', candidate_id=other[0]['id']), 'x').status_code,
                             422)
        self.assertEqual(self.decide('missing', dict(action='REOPEN', basis=dict(text='x')), 'm').status_code, 404)
        self.assertEqual(self.client.patch(f'/api/versions/{self.version}/points/{point}', json=cases[1],
                                           headers={'Idempotency-Key': 'k'}).status_code, 428)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(select(func.count()).select_from(point_decisions)).scalar(), 0)

    def test_recheck_passes_on_route_book_road_and_never_moves_confirmed_points(self):
        self.place(self.points[0], 0, 'a')
        self.place(self.points[1], 100, 'b')
        self.drain()
        segment = self.segment()
        self.assertEqual(segment.check_state, 'PASSED')
        self.assertEqual(segment.input_revision, self.revision())
        edges = json.loads(segment.edges_json)
        self.assertFalse(edges['turns_verified'])
        self.assertAlmostEqual(edges['distance_m'], 100, delta=2)
        # Unverified items are listed as an explicit open problem, not passed silently.
        self.assertEqual(len(self.open_conflicts('CHECK_NOT_IMPLEMENTED')), 1)
        with self.engine.connect() as conn:
            positions = [list(r) for r in conn.execute(select(version_points.c.selected_lon,
                                                              version_points.c.selected_lat)
                                                       .where(version_points.c.version_id == self.version)
                                                       .order_by(version_points.c.step_seq))]
        self.assertEqual(positions, [along(0), along(100)])
        checks = self.client.get(f'/api/versions/{self.version}/checks').get_json()
        self.assertEqual([s['current'] for s in checks['segments']], [True])

    def test_distance_difference_is_reported_and_confirmed_in_one_click(self):
        self.place(self.points[0], 0, 'a')
        self.place(self.points[1], 300, 'b', action='SAVE_SELECTION')  # chosen but not confirmed
        self.drain()
        self.assertEqual(self.segment().check_state, 'CONFLICT')
        [mismatch] = self.open_conflicts('DISTANCE_MISMATCH')
        url = f'/api/versions/{self.version}/conflicts/{mismatch.id}/accept'
        headers = lambda key: {'If-Match': f'"{self.revision()}"', 'Idempotency-Key': key}
        ok = self.client.post(url, json={}, headers=headers('y'))  # confirming a length needs no note
        self.assertEqual(ok.status_code, 200, ok.get_json())
        self.assertEqual(self.open_conflicts('DISTANCE_MISMATCH'), [])
        # Re-confirming a point does not close or reopen the accepted difference by itself.
        self.assertEqual(self.client.post(url, json=dict(basis=dict(text='again')), headers=headers('z')).status_code,
                         409)

    def test_road_gaps_cannot_be_accepted(self):
        self.place(self.points[0], 0, 'a')  # second point still unlocated
        # One check only: it reports the gap, and offers the second point a route-book candidate that the
        # following check would route through.
        run_once(self.engine, self.roads)
        [gap] = self.open_conflicts('UNLOCATED') and [c for c in self.open_conflicts('UNLOCATED')
                                                       if c.object_type == 'SEGMENT']
        response = self.client.post(f'/api/versions/{self.version}/conflicts/{gap.id}/accept',
                                    json=dict(basis=dict(text='looks fine')),
                                    headers={'If-Match': f'"{self.revision()}"', 'Idempotency-Key': 'g'})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.get_json()['error'], 'conflict_needs_fix')

    def test_point_off_the_route_book_road_is_a_missing_road_conflict(self):
        self.place(self.points[0], 0, 'a')
        off = along(100)
        self.decide(self.points[1], dict(action='CONFIRM', manual_position=dict(longitude=off[0] + .01,
                                                                                latitude=off[1]),
                                         basis=dict(text='x')), 'b')
        self.drain()
        self.assertEqual([c.kind for c in self.open_conflicts() if c.object_type == 'SEGMENT'], ['MISSING_ROAD'])

    def test_result_of_an_outdated_job_is_discarded(self):
        self.place(self.points[0], 0, 'a')
        self.place(self.points[1], 100, 'b')

        def factory_with_concurrent_edit():
            # The user saves again while the check is computing.
            self.place(self.points[1], 300, 'c', action='SAVE_SELECTION')
            return self.roads()

        self.assertIsNotNone(run_once(self.engine, factory_with_concurrent_edit))
        self.assertNotEqual(self.segment().check_state, 'PASSED')
        with self.engine.connect() as conn:
            jobs = conn.execute(select(processing_jobs).where(processing_jobs.c.kind == 'ROUTE_RECHECK')).all()
        self.assertIn('SUPERSEDED', [j.state for j in jobs])
        # A job for the current revision is still queued.
        self.assertEqual([j.input_revision for j in jobs if j.state == 'QUEUED'], [self.revision()])
        self.drain()
        self.assertEqual(self.segment().input_revision, self.revision())
        self.assertEqual(self.segment().check_state, 'CONFLICT')  # 300 m against a 100 m route-book step

    def test_checks_report_the_queue_position_for_a_progress_bar(self):
        from backend.db import new_id, utcnow
        from backend.db.schema import processing_jobs
        with write_tx(self.engine) as conn:   # an earlier check the worker is busy with
            conn.execute(processing_jobs.insert().values(
                id=new_id(), kind='ROUTE_RECHECK', state='RUNNING', owner_id=conn.execute(
                    select(processing_jobs.c.owner_id)).scalar(), version_id=self.version, input_revision=0,
                created_at='2000-01-01T00:00:00+00:00', started_at=utcnow()))
        self.place(self.points[0], 0, 'a')
        checks = self.client.get(f'/api/versions/{self.version}/checks').get_json()
        [queued] = [j for j in checks['jobs'] if j['state'] == 'QUEUED']
        self.assertEqual(queued['queue_ahead'], 1)
        running = [j for j in checks['jobs'] if j['state'] == 'RUNNING']
        self.assertTrue(running[0]['started_at'])

    def test_missing_map_fails_visibly(self):
        self.place(self.points[0], 0, 'a')
        self.place(self.points[1], 100, 'b')
        self.drain(factory=lambda: (_ for _ in ()).throw(FileNotFoundError('no map')))
        self.assertEqual(self.segment().check_state, 'FAILED')
        checks = self.client.get(f'/api/versions/{self.version}/checks').get_json()
        self.assertEqual(checks['jobs'][0]['error_code'], 'map_unavailable')
        retry = self.client.post(f'/api/versions/{self.version}/recheck',
                                 headers={'If-Match': f'"{self.revision()}"', 'Idempotency-Key': 'r'}).get_json()
        self.assertTrue(retry['queued'])
        again = self.client.post(f'/api/versions/{self.version}/recheck',
                                 headers={'If-Match': f'"{self.revision()}"', 'Idempotency-Key': 'r2'}).get_json()
        self.assertEqual((again['queued'], again['recheck_job_id']), (False, retry['recheck_job_id']))
        self.drain()
        self.assertEqual(self.segment().check_state, 'PASSED')

    def test_crashed_running_job_is_retried(self):
        self.place(self.points[0], 0, 'a')
        with write_tx(self.engine) as conn:
            conn.execute(processing_jobs.update().where(processing_jobs.c.state == 'QUEUED').values(
                state='RUNNING', started_at='2000-01-01T00:00:00+00:00'))
        self.assertIsNotNone(run_once(self.engine, self.roads))

    def test_reopen_keeps_history_and_position(self):
        self.place(self.points[0], 0, 'a')
        response = self.decide(self.points[0], dict(action='REOPEN', basis=dict(text='Driver reports new curb')), 'r')
        self.assertEqual(response.get_json()['location_state'], 'PENDING_REVIEW')
        self.assertIsNone(response.get_json()['recheck_job_id'])
        with self.engine.connect() as conn:
            self.assertEqual([r.action for r in conn.execute(select(point_decisions.c.action)
                                                              .order_by(point_decisions.c.revision_after))],
                             ['CONFIRM', 'REOPEN'])
        self.assertEqual(self.view()['run']['stops'][0]['map']['coordinates'], along(0))

    def test_role_is_recorded_and_changing_it_needs_no_note(self):
        school = self.points[1]
        body = dict(action='SAVE_SELECTION', manual_position=dict(longitude=along(100)[0], latitude=along(100)[1]),
                    role='SCHOOL_STOP')
        self.assertEqual(self.decide(school, body, 'r1').get_json()['role'], 'SCHOOL_STOP')
        self.assertEqual(self.view()['run']['stops'][1]['role'], 'SCHOOL_STOP')

    def test_moving_an_anchor_rederives_dependents_without_moving_them(self):
        from backend.db import new_id, utcnow
        from backend.db.schema import point_candidates
        stop2 = self.points[1]
        with write_tx(self.engine) as conn:  # a candidate inferred from stop 1 by route-book distance
            conn.execute(point_candidates.insert().values(
                id=new_id(), version_id=self.version, point_id=stop2, lon=along(250)[0], lat=along(250)[1],
                source_type='ROUTE_BOOK_DISTANCE', evidence_json=json.dumps(dict(anchor_stop=1)), input_revision=1,
                created_at=utcnow()))
        self.place(stop2, 300, 'b')
        self.drain()
        receipt = self.place(self.points[0], 0, 'a').get_json()
        self.assertIn(stop2, receipt['affected_points'])
        self.drain()
        stop = self.view()['run']['stops'][1]
        rederived = [c for c in stop['candidates'] if c['rederived']]
        self.assertEqual(len(rederived), 1)
        self.assertAlmostEqual(rederived[0]['coordinates'][0], along(100)[0], places=5)
        self.assertEqual((stop['location_state'], stop['map']['coordinates']), ('CONFIRMED', along(300)))
        # Stop 1 had no position when saved; a check offered it the route-book position back from stop 2,
        # so placing it 200 m from there is flagged on stop 1 as well.
        self.assertEqual(sorted(c.object_id for c in self.open_conflicts('BASELINE_CHANGED')),
                         sorted([stop2, self.points[0]]))
        self.place(stop2, 100, 'b2')
        self.assertNotIn(stop2, [c.object_id for c in self.open_conflicts('BASELINE_CHANGED')])

    def test_other_users_and_frozen_versions_cannot_decide(self):
        from backend.db.seed import seed
        from storage_helpers import ORG
        seed(self.engine, ORG, 'someone-else')
        other = self.new_app('someone-else')
        response = self.decide(self.points[0], dict(action='REOPEN', basis=dict(text='x')), 'o',
                               revision=1, client=other.test_client())
        self.assertEqual(response.status_code, 404)
        other.extensions['parse_executor'].shutdown(wait=True)
        self.freeze(self.version)
        response = self.decide(self.points[0], dict(action='REOPEN', basis=dict(text='x')), 'f')
        self.assertEqual(response.status_code, 409)


if __name__ == '__main__':
    unittest.main()
