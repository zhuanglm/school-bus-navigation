"""PR 2: per-Run save, restore, library, saved version view and per-stop students."""
import io
import json
import time
import unittest

from sqlalchemy import func, insert, select

from backend.app import create_app
from backend.db import new_id, utcnow, write_tx
from backend.db.schema import (idempotency_records, parse_results, source_files, trip_grants, trip_versions,
                               users, version_points, version_students)
from backend.demo_pdf import demo_pdf
from storage_helpers import StorageCase, make_cipher

FIELDS = {'authority': 'OSTA', 'operator': 'VOYAGO', 'vehicle_body_group': 'MINIBUS', 'wheelchair_accessible': 'true'}


class RunPersistenceTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()
        self.cipher = make_cipher()
        self.app = self.new_app()
        self.client = self.app.test_client()

    def new_app(self, login='tester'):
        return create_app({'TESTING': True, 'DATABASE_URL': self.url, 'STATE_DIR': self.tmp.name,
                           'FIELD_CIPHER': self.cipher, 'UPLOAD_USER': login})

    def tearDown(self):
        self.app.extensions['parse_executor'].shutdown(wait=True)
        self.drop_db()

    def upload(self):
        response = self.client.post('/api/uploads', data=dict(FIELDS, file=(io.BytesIO(demo_pdf()), 'x.pdf')))
        job = response.get_json()
        for _ in range(200):
            data = self.client.get('/api/jobs/' + job['job_id'], headers={'X-Job-Token': job['job_token']}).get_json()
            if data.get('result'):
                return job, data['result']
            time.sleep(.05)
        self.fail('parse did not finish')

    def save(self, job, index, key, client=None, body=None):
        return (client or self.client).post(
            f"/api/jobs/{job['job_id']}/runs/{index}/save", json=body or {'body_group': 'MINIBUS',
                                                                          'wheelchair_accessible': True},
            headers={'X-Job-Token': job['job_token'], 'Idempotency-Key': key})

    def count(self, table, *where):
        with self.engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(table).where(*where)).scalar()

    def compare(self, job, index=0, token=None):
        return self.client.post(f"/api/jobs/{job['job_id']}/runs/{index}/compare",
                                json={'body_group': 'MINIBUS', 'wheelchair_accessible': True},
                                headers={'X-Job-Token': token or job['job_token'],
                                         'Idempotency-Key': 'compare-' + str(index)})

    def test_compare_new_runs_does_not_save_content_and_save_still_works(self):
        job, _ = self.upload()
        for index in (0, 1):
            result = self.compare(job, index)
            self.assertEqual(result.status_code, 200, result.get_json())
            self.assertEqual(result.get_json()['outcome'], 'NEW')
        self.assertEqual(self.count(trip_versions), 0)
        self.assertEqual(self.count(version_points), 0)
        self.assertEqual(self.count(version_students), 0)
        self.assertEqual(self.save(job, 0, 'save-after-compare').get_json()['outcome'], 'CREATED')
        self.assertEqual(self.count(trip_versions), 1)

    def test_compare_identical_upload_returns_existing_version_without_creating_one(self):
        first, _ = self.upload()
        saved = self.save(first, 0, 'first-save').get_json()
        second, _ = self.upload()
        result = self.compare(second).get_json()
        self.assertEqual(result['version_id'], saved['version_id'])
        self.assertEqual(result['outcome'], 'RESTORED')
        self.assertEqual(self.count(trip_versions), 1)

    def test_compare_invalid_token_does_not_register_or_save_a_run(self):
        job, _ = self.upload()
        self.assertEqual(self.compare(job, token='wrong').status_code, 410)
        self.assertEqual(self.count(source_files), 0)
        self.assertEqual(self.count(trip_versions), 0)

    def test_each_run_saves_separately_and_retry_returns_the_same_receipt(self):
        job, result = self.upload()
        self.assertEqual(len(result['runs']), 2)  # not four: any number of Runs
        first = self.save(job, 0, 'k-0')
        self.assertEqual(first.status_code, 200, first.get_json())
        receipt = first.get_json()
        self.assertEqual(receipt['outcome'], 'CREATED')
        self.assertEqual(self.save(job, 0, 'k-0').get_json(), receipt)  # lost-response retry
        self.assertEqual(self.save(job, 0, 'k-other').get_json()['version_id'], receipt['version_id'])
        second = self.save(job, 1, 'k-1', body={'body_group': 'BIG_YELLOW', 'wheelchair_accessible': None}).get_json()
        self.assertNotEqual(second['version_id'], receipt['version_id'])
        self.assertEqual(self.count(trip_versions), 2)
        self.assertEqual(self.count(source_files), 1)
        self.assertEqual(self.count(parse_results), 1)
        # Same key, different request: refused, never a second decision.
        self.assertEqual(self.save(job, 0, 'k-0', body={'body_group': 'MINIVAN', 'wheelchair_accessible': None})
                         .status_code, 422)
        with self.engine.connect() as conn:
            v0 = conn.execute(select(trip_versions).where(trip_versions.c.id == receipt['version_id'])).first()
            v1 = conn.execute(select(trip_versions).where(trip_versions.c.id == second['version_id'])).first()
            raw = b''.join(r.enc_payload for r in conn.execute(select(version_students)))
        self.assertEqual((v0.body_group_confirmed, v0.wheelchair_confirmed), ('MINIBUS', True))
        self.assertEqual((v1.body_group_confirmed, v1.wheelchair_confirmed), ('BIG_YELLOW', None))
        self.assertNotIn(b'Fictional', raw)  # students stored only encrypted
        # The upload record keeps no Run content: only header/context, never the whole parse.
        with self.engine.connect() as conn:
            row = conn.execute(select(parse_results)).one()
        stored = self.cipher.decrypt_json(row.enc_payload, self.cipher.context(
            'parse_results', 'enc_payload', row.id, row.source_file_id))
        self.assertNotIn('runs', stored)
        self.assertNotIn('Example, Fictional', json.dumps(stored))  # no student names

    def test_saved_runs_survive_restart_and_memory_expiry(self):
        job, _ = self.upload()
        receipt = self.save(job, 0, 'k').get_json()
        restarted = self.new_app().test_client()  # new process: empty in-memory jobs
        cards = restarted.get('/api/library').get_json()['runs']
        self.assertEqual([c['run'] for c in cards], ['SYN.001'])
        self.assertEqual(cards[0]['drafts'][0]['version_id'], receipt['version_id'])
        self.assertNotIn('Fictional', json.dumps(cards))
        # Unsaved Runs were never stored: after expiry they need a new upload.
        later = self.save(job, 1, 'k2', client=restarted)
        self.assertEqual((later.status_code, later.get_json()['error']), (410, 'expired'))
        # The saved Run reopens from its own rows, not from a stored parse result.
        self.assertEqual(restarted.get(f"/api/versions/{receipt['version_id']}").status_code, 200)
        # A job never saved before expiry cannot be rebuilt from the client.
        self.assertEqual(restarted.post('/api/jobs/unknown/runs/0/save', json={'body_group': 'MINIBUS',
                                        'wheelchair_accessible': None}, headers={'Idempotency-Key': 'x'}).status_code, 410)

    def test_no_student_name_reaches_the_browser_only_counts(self):
        job, preview = self.upload()
        preview_text = json.dumps(preview)
        self.assertNotIn('Example, Fictional', preview_text)        # upload preview: counts only
        self.assertNotIn('SYNTHETIC SAMPLE ONLY', preview_text)
        counted = [s['student_summary'] for r in preview['runs'] for s in r['stops'] if s['student_summary']['total']]
        self.assertTrue(counted)
        self.assertTrue(all(c == dict(total=1, met_at_bus=dict(JK=1, SK=0, OTHER=0)) for c in counted))
        version = self.save(job, 0, 'k').get_json()['version_id']
        view = self.client.get(f'/api/versions/{version}').get_json()
        text = json.dumps(view)
        self.assertNotIn('Fictional', text)
        self.assertNotIn('SYNTHETIC SAMPLE ONLY', text)
        stops = view['run']['stops']
        self.assertEqual([s['seq'] for s in stops], [1, 2])
        self.assertTrue(all(s['location_state'] != 'CONFIRMED' for s in stops))
        self.assertEqual([s['step_seq'] for s in view['run']['steps']], list(range(1, len(view['run']['steps']) + 1)))
        with_students = next(s for s in stops if s['student_count'])
        self.assertEqual(with_students['student_summary'], dict(total=1, met_at_bus=dict(JK=1, SK=0, OTHER=0)))
        body = self.client.get(f"/api/versions/{version}/stops/{with_students['stop_id']}/students")
        self.assertEqual(body.headers['Cache-Control'], 'no-store')
        self.assertEqual(body.get_json(), dict(summary=dict(total=1, met_at_bus=dict(JK=1, SK=0, OTHER=0))))
        self.assertNotIn('Fictional', body.get_data(as_text=True))
        # Stored in full and encrypted, for when display is authorised; the met-at-bus mark is kept.
        with self.engine.connect() as conn:
            row = conn.execute(select(version_students.c.grade, version_students.c.curbside)).first()
        self.assertEqual((row.grade, row.curbside), ('JK', True))

    def test_other_users_cannot_read_or_change_a_draft(self):
        job, _ = self.upload()
        version = self.save(job, 0, 'k').get_json()['version_id']
        with write_tx(self.engine) as conn:
            conn.execute(insert(users).values(id=new_id(), login='someone', created_at=utcnow()))
        other = self.new_app('someone').test_client()
        stop = self.client.get(f'/api/versions/{version}').get_json()['run']['stops'][0]['stop_id']
        self.assertEqual(other.get(f'/api/versions/{version}').status_code, 404)
        self.assertEqual(other.get(f'/api/versions/{version}/stops/{stop}/students').status_code, 404)
        self.assertEqual(other.get('/api/library').get_json()['runs'], [])
        self.assertEqual(other.put(f'/api/versions/{version}/vehicle', json={'body_group': 'MINIVAN'},
                                   headers={'If-Match': '1', 'Idempotency-Key': 'z'}).status_code, 404)
        # Another user's job id cannot be saved by them either.
        self.assertIn(self.save(job, 1, 'k', client=other).status_code, (404, 410))
        # Stop ids from another version are refused.
        second = self.save(job, 1, 'k1').get_json()['version_id']
        self.assertEqual(self.client.get(f'/api/versions/{second}/stops/{stop}/students').status_code, 404)

    def test_vehicle_change_needs_current_revision_and_is_idempotent(self):
        job, _ = self.upload()
        version = self.save(job, 0, 'k').get_json()['version_id']
        put = lambda rev, key, group='MINIVAN': self.client.put(
            f'/api/versions/{version}/vehicle', json={'body_group': group, 'wheelchair_accessible': False},
            headers={'If-Match': str(rev), 'Idempotency-Key': key})
        ok = put(1, 'v1')
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()['draft_revision'], 2)
        self.assertTrue(ok.get_json()['recheck_job_id'])
        self.assertEqual(put(1, 'v1').get_json(), ok.get_json())  # retry after a lost response
        stale = put(1, 'v2', 'BIG_YELLOW')  # old page
        self.assertEqual(stale.status_code, 412)
        self.assertEqual(stale.get_json()['draft_revision'], 2)
        view = self.client.get(f'/api/versions/{version}').get_json()
        self.assertEqual(view['run']['vehicle']['body_group'], 'MINIVAN')
        self.assertTrue(all(s['check_state'] == 'STALE' for s in view['run']['map']['segments']))

    def test_storage_disabled_without_database(self):
        app = create_app({'TESTING': True})
        try:
            self.assertEqual(app.test_client().get('/api/library').status_code, 503)
        finally:
            app.extensions['parse_executor'].shutdown(wait=True)


if __name__ == '__main__':
    unittest.main()


class CandidateImportTest(StorageCase, unittest.TestCase):
    """Map candidates become unconfirmed candidates; references stay reference-only."""
    def setUp(self):
        self.make_db()

    def tearDown(self):
        self.drop_db()

    def test_candidates_and_conflicts_from_preview_map(self):
        from backend.store import save_run, version_view
        from backend.db.schema import conflicts, point_candidates
        stops = [dict(seq=1, raw='1 A ST', name='1 A ST', time='7:00 AM', load=0, students=[],
                      map=dict(status='intersection_candidate', coordinates=[-75.70, 45.40], basis='OSM node')),
                 dict(seq=2, raw='B ST & C ST', name='B ST & C ST', time='7:05 AM', load=0, students=[],
                      map=dict(status='ambiguous', reason='multiple_intersections',
                               candidates=[[-75.71, 45.41], [-75.72, 45.42]])),
                 dict(seq=3, raw='9 D ST', name='9 D ST', time='7:09 AM', load=0, students=[],
                      map=dict(status='map_reference_only', reference_coordinates=[-75.73, 45.43]))]
        steps = [dict(kind='stop', seq=1, step_seq=1), dict(kind='move', action='Turn Left', road='B ST', dir='N',
                 dist='0.2 km', dist_m=200.0, step_seq=2, between_stops=[1, 2]), dict(kind='stop', seq=2, step_seq=3),
                 dict(kind='move', action='Continue', road='D ST', dir='N', dist='0.3 km', dist_m=300.0, step_seq=4,
                      between_stops=[2, 3]), dict(kind='stop', seq=3, step_seq=5)]
        run = dict(run='TST.001', description='AM TEST', stops=stops, steps=steps, checks=dict(ok=True, issues=[]),
                   map=dict(segments=[dict(from_stop=1, to_stop=2, status='road_order_candidate',
                                           coordinates=[[-75.70, 45.40], [-75.71, 45.41]], turns_verified=False)]))
        job = dict(owner='tester', sha256='a' * 64, size=10, result=dict(
            schema_version='preview-0.1', header=dict(route='TST', operator='Voyago'), generated=[], runs=[run],
            upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
            upload_preferences=dict(vehicle_body_group='UNKNOWN', wheelchair_accessible=None)))
        receipt = save_run(self.engine, make_cipher(), 'tester', 'job-x', 0, 'k',
                           dict(body_group='UNKNOWN', wheelchair_accessible=None), job)
        view = version_view(self.engine, 'tester', receipt['version_id'])
        s1, s2, s3 = view['run']['stops']
        self.assertEqual((s1['location_state'], s1['map']['coordinates']), ('HAS_CANDIDATES', [-75.70, 45.40]))
        self.assertEqual(s2['map']['status'], 'ambiguous')
        self.assertEqual([c['label'] for c in s2['candidates']], ['2a', '2b'])
        self.assertEqual(s3['location_state'], 'UNLOCATED')
        self.assertNotIn('coordinates', s3['map'])  # reference never becomes the plan position
        self.assertEqual(s3['map']['reference_coordinates'], [-75.73, 45.43])
        self.assertTrue(all(c['reference_only'] for c in s3['candidates']))
        kinds = sorted(i['kind'] for i in view['issues'])
        self.assertEqual(kinds, ['MULTI_CANDIDATE', 'UNLOCATED'])
        self.assertEqual(view['run']['map']['segments'][0]['check_state'], 'NOT_CHECKED')
        self.assertFalse(view['run']['map']['segments'][0]['turns_verified'])
